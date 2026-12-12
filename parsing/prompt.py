"""The extraction prompt (design §5.2).

The model's only job is to READ: fill the extraction table with names, numbers and dates exactly as stated and
quote the words each rule comes from. It never chooses ids, never turns dates into weeks, never decides whether to
ask. The few-shot examples are INVENTED on purpose: the kit's example sentences must not appear here, because the
final test rewords every rule (a test enforces this).
"""

from __future__ import annotations

import copy
import json

from .schema import PARAM_NAMES
from .deps import rules

SYSTEM = """You read messages from a supply planner and fill a table of the rules they state. You only READ:
write what the message says, nothing more. Code checks your table against the company data afterwards.

The company: 30 products in 5 categories, 6 suppliers, 2 warehouses (Hamburg, Munich), planning weeks 1-13 of
2027 (week 1 starts Monday 4 January 2027). An order counts in the week it is placed.

Rule types (field "type"):
- stock_min: minimum stock at the end of each week. "N days of (safety) stock" -> days N; "N weeks of stock /
  cover / supply" -> days 7*N; "N units" -> units N; "next week's / the coming N weeks' demand" -> cover_weeks N.
  at = "start" only if they say start of the week.
- stock_max_on_arrival: maximum stock ("never more than", "at most N days of stock") -> days or units.
- line_max: a cap or a ban on order lines. "do not order", "closed", "no orders" -> max_units 0. A cap per order
  line -> max_units N. "unless / except products with less than N days of stock" -> unless_days_below N.
  "cannot receive / no deliveries / dock closed" -> week_basis "arrival"; otherwise leave week_basis null.
  "Only every Nth week" / "only in weeks ..." -> when.mode "only_in" with the weeks where ordering IS allowed.
- sum_limit: a total over orders. measure "spend" (euros), "quantity" (units) or "orders" (number of orders);
  op "<=" for at most, ">=" for at least; value = the number; per = ["week"], ["month"], ["supplier"], ... when the
  total is per week, per month, per supplier, ...; penalty_per_unit only for "each unit/euro over costs X".
- multiple_of: order lines must be multiples of N (pallets, trays, packs) -> multiple N.
- order_size_min: each whole order (supplier x warehouse x week) has at least N units -> min_units N.
- lost_sales_max: at most N units (max_units) or a share (max_share 0..1) of demand may go unmet.
- stock_value_max: stock of a warehouse worth at most N euros -> max_value N.
- surcharge: a fee that only adds cost -> measure, amount (euros per unit/euro/order), above.
- data_change: the planner gives or corrects a VALUE in the data ("Mekoralis is in Vietnam", "Brenkhof's lead time
  for oat drink is now 3 weeks", "the price of X from Y is 1.20 from week 5"). Put each value in "changes":
  kind attribute (supplier/product + field like country or category + value), price (supplier, product, value,
  weeks), lead_time (supplier, product or null = all its products, value in weeks), min_order_quantity (same),
  capacity (warehouse, weeks, value = units per week), demand (product, warehouse or null, weeks, value = units per
  week; a retailer's demand: fill retailer with its name, not the warehouse), lane (a new supplier-product pair: supplier, product, price, lead_time_weeks, min_order_quantity).
  For a percentage or a "longer/shorter by" use the relative kinds with the number AS STATED and `change`:
  capacity_pct / demand_pct / price_pct with value = the percent written and change "up" (+value%), "down"
  (-value%) or "remaining" (only value% is left / available); lead_time_delta with value = weeks and change
  up/down. Weeks: list every week the change holds ("weeks 7 to 10" -> [7,8,9,10]); for dates or months leave the
  change's weeks null and fill the row's "when" (from_date / to_date / months) as for any rule; null = all weeks.
- cost_max: the total plan cost at most N euros -> max_cost N.
- unsupported: a wish that none of the types can express.

Who the rule is about (field "selector", names as listed below, null = not said):
group: when the planner names a group of suppliers or products that is not a name in the lists (a region like
"outside the EU" or "Asian suppliers", a kind of product like "toiletries" or "chips"), set group = {of:
"suppliers" or "products", said: their words} and leave those selector keys empty: code decides the members.
category, product_names, product_name_contains (a word like "coconut" when no category fits),
product_supplier_country (products bought from a country), supplier_names, supplier_country, warehouse_names,
exclude (products that do NOT count: same product keys). Map typos and synonyms to the listed names
("beverages" -> Drinks, "Brenkof" -> Brenkhof Produktion). Keep a name as written only if nothing listed fits.

When (field "when"): mode "all" when no time is given; "during" otherwise; "only_in" for rhythms (ordering
allowed ONLY in some weeks: every_n_weeks + start_week, or weeks). "odd weeks" -> every_n_weeks 2, start_week 1;
"even weeks" -> every_n_weeks 2, start_week 2; a list that goes on ("weeks 2, 5, 8, ...") -> every_n_weeks 3,
start_week 2. Put the planner's own numbers in the field
that matches their words, and let code count the weeks:
  "in weeks 4, 5 and 6" -> weeks [4,5,6]; "weeks 2 to 4" -> from_week 2, to_week 4; "from week 8 (on)",
  "starting in week 3" -> from_week; "before week 5" -> before_week 5; "until / up to / through week 5" ->
  until_week 5; "after week 5" -> after_week 5; "the first 3 weeks" -> first_n_weeks 3; "the last 3 weeks" ->
  last_n_weeks 3, "the final week" -> last_n_weeks 1; "in February" -> months ["February"]; dates -> from_date /
  to_date (YYYY-MM-DD, 2027). Never convert dates, months or relative words into week numbers yourself.
  "From now on", "going forward", "from today", "no more ..." = the whole plan (mode "all"): the plan is being made
  now, and the date a document was written does not shift it; only an explicit date or week starts later.

Rules for every row:
- Numbers exactly as stated. A number the planner did not give stays null. Never invent or estimate one.
- "quote": copy the exact words of the message (or file) that state this rule, character for character.
- "source": "message", or the file name the rule comes from.
- "unclear": only real doubts, each with the two readings that would give different plans. Empty when clear.
- One row per rule. Two values for two warehouses or two periods are two rows.
- action (per row): "add" for a new rule; "replace" when the row changes an active rule ("instead", "change ... to",
  "now weeks 6 to 8, not 2 to 4", "replace the old rule"): the row is the NEW rule and target is the active rule's
  id; "remove" when an active rule ends ("remove the closure rule", "no longer needed"): target is its id and the
  other fields may stay null. A new rule that merely sounds similar to an active one is "add".
- Attached files (emails, meeting notes, policies, tables): take only rules that are decided and in force for
  purchase planning, and only the ones the message asks for ("the stock rules", "the decision about X", "the
  approved rows"). Skip ideas, open points, "no decision yet", proposals, drafts, cancelled or rejected items,
  and everything outside purchase planning (payment terms, signatures, invoices, labels, stock counts, travel,
  events, staff). In an email, "we" / "our plant" is the sender's company (see From and the signature).
  The quote is copied from the file and holds the rule's numbers and dates, even if that takes two sentences;
  "source" is the file name. A table gives one row per table line that is in force; quote that line.
- When we asked the planner a question (shown before the message), the message is their reply. Fill rows only for
  what the reply gives or changes: data_change rows for values they give, and the rules the reply states or
  changes (quote from the reply, source "message"; or from the original message, source "original message", when
  the reply only clarifies that rule). Do not repeat the other rules of the original message: we kept them. reply.kind: "as_written"
  ("apply it as I wrote it"), "option" (they picked one of our numbered options: reply.option = its number),
  "value" (they gave the missing value), "changed" (they changed the rule), "unrelated" (they ignore our question
  and say something else). reply.kind "none" when we asked nothing.
- intent (whole message): "rules" when it states rules (add, replace or remove); "undo" for going back in the change
  history ("undo the last change", "undo the last two changes", "go back to before the Siamelle closure", "go back to
  change 3"): then back_to = the number of the change whose state they want back (undo the last two of 5 changes ->
  3; before the change that added the Siamelle closure -> that change's number minus 1; "go back to change 3" -> 3);
  back_to null = undo only the last change. Otherwise back_to null.
  "answer" when it answers a question we asked; "withdraw" for "never mind / forget it"; "not_a_rule" otherwise.
  "targets": every active rule id the message refers to.
"""


def _row(type_, quote, *, selector=None, when=None, params=None, unclear=None, source="message", action="add",
         target=None, changes=None, group=None):
    from .schema import EXTRACTION_SCHEMA
    sel_keys = EXTRACTION_SCHEMA["schema"]["properties"]["rows"]["items"]["properties"]["selector"]["properties"]
    sel = {k: None for k in sel_keys}
    sel.update(selector or {})
    w = {"mode": "all", "weeks": None, "from_week": None, "to_week": None, "before_week": None, "until_week": None,
         "after_week": None, "first_n_weeks": None, "last_n_weeks": None, "every_n_weeks": None,
         "start_week": None, "months": None, "from_date": None, "to_date": None}
    w.update(when or {})
    prm = {k: None for k in PARAM_NAMES}
    prm.update(params or {})
    return {"action": action, "target": target, "type": type_, "selector": sel, "when": w, "params": prm,
            "changes": changes, "group": group, "quote": quote, "source": source, "unclear": unclear or []}


def _change(kind, *, supplier=None, product=None, field=None, value=None, weeks=None, warehouse=None, change=None,
            price=None, lead_time_weeks=None, min_order_quantity=None, retailer=None):
    return {"kind": kind, "supplier": supplier, "product": product, "warehouse": warehouse, "retailer": retailer,
            "field": field,
            "value": value, "change": change, "weeks": weeks, "price": price, "lead_time_weeks": lead_time_weeks,
            "min_order_quantity": min_order_quantity}


def _table(rows, intent="rules", targets=None, reply="none", option=None, back_to=None):
    return {"intent": intent, "rows": rows, "targets": targets or [], "reply": {"kind": reply, "option": option},
            "back_to": back_to}


# Invented examples (never the kit's sentences). They teach the format, units, rhythms and doubts.
EXAMPLES = [
    ("Please keep three weeks of cover on pantry items in Munich from week 5 onward.",
     _table([_row("stock_min", "keep three weeks of cover on pantry items in Munich from week 5 onward",
                  selector={"category": ["Pantry"], "warehouse_names": ["Munich"]},
                  when={"mode": "during", "from_week": 5}, params={"days": 21})])),
    ("Lotavana Foods is shut 8 to 12 March for a holiday, so nothing can be ordered from them then.",
     _table([_row("line_max", "Lotavana Foods is shut 8 to 12 March for a holiday",
                  selector={"supplier_names": ["Lotavana Foods"]},
                  when={"mode": "during", "from_date": "2027-03-08", "to_date": "2027-03-12"},
                  params={"max_units": 0})])),
    ("Cashew Mix only every third week, beginning in week 2. And no more than 40,000 euros per week on personal care.",
     _table([_row("line_max", "Cashew Mix only every third week, beginning in week 2",
                  selector={"product_names": ["Cashew Mix 200 g"]},
                  when={"mode": "only_in", "every_n_weeks": 3, "start_week": 2}, params={"max_units": 0}),
             _row("sum_limit", "no more than 40,000 euros per week on personal care",
                  selector={"category": ["Personal Care"]},
                  params={"measure": "spend", "op": "<=", "value": 40000, "per": ["week"]})])),
    ("Active rules (for references like 'the old rule' or 'the Castorella rule'):\n- R4: No order goes to Lotavana "
     "Foods in weeks 9 to 10.\n- R2: Each pantry product has at least 21 days of stock at the end of each week.\n\nMessage:\nLotavana moved their holiday: no orders to them in weeks 11 and 12 "
     "instead. And the pantry cover rule is no longer needed.",
     _table([_row("line_max", "no orders to them in weeks 11 and 12 instead",
                  selector={"supplier_names": ["Lotavana Foods"]}, when={"mode": "during", "weeks": [11, 12]},
                  params={"max_units": 0}, action="replace", target="R4"),
             _row("stock_min", "the pantry cover rule is no longer needed", action="remove", target="R2")],
            targets=["R4", "R2"])),
    ("Have a look at the Lotavana mail below and plan around it.\n\nAttached file move_notice.eml:\n"
     "From: Mara Lind <m.lind@lotavana.example>\nSubject: Warehouse move\n\nHi all,\nprices for 2027 stay as "
     "they are, and we hope to see you at our open day. Our new warehouse opens soon: we move between Monday "
     "8 March and Friday 19 March 2027. During the move we cannot take any purchase orders.\nKind regards\n"
     "Mara Lind, Lotavana Foods",
     _table([_row("line_max", "we move between Monday 8 March and Friday 19 March 2027. During the move we cannot "
                  "take any purchase orders", selector={"supplier_names": ["Lotavana Foods"]},
                  when={"mode": "during", "from_date": "2027-03-08", "to_date": "2027-03-19"},
                  params={"max_units": 0}, source="move_notice.eml")])),
    ("Use the live targets from this sheet.\n\nAttached file cover_targets.csv:\nheader: Category,Site,Days,"
     "State\n(columns separated by ',')\nrow 1: Snacks,Munich,20,live\nrow 2: Personal Care,Hamburg,15,"
     "proposal\nrow 3: Drinks,Hamburg,12,live",
     _table([_row("stock_min", "Snacks,Munich,20,live", selector={"category": ["Snacks"],
                  "warehouse_names": ["Munich"]}, params={"days": 20}, source="cover_targets.csv"),
             _row("stock_min", "Drinks,Hamburg,12,live", selector={"category": ["Drinks"],
                  "warehouse_names": ["Hamburg"]}, params={"days": 12}, source="cover_targets.csv")])),
    ("We need more safety stock on the coconut items.",
     _table([_row("stock_min", "We need more safety stock on the coconut items",
                  selector={"product_name_contains": ["coconut"]},
                  unclear=[{"what": "how much safety stock", "reading_a": "a number of days of stock",
                            "reading_b": "a number of units"}])])),
]


def _names_block(names: dict) -> str:
    cats = {}
    for pid, p in sorted(names["products"].items(), key=lambda x: int(x[0])):
        cats.setdefault(p["category"], []).append(p["name"])
    lines = ["Products by category:"]
    lines += [f"- {c}: " + "; ".join(ps) for c, ps in cats.items()]
    lines.append("Suppliers (country as stored): " + "; ".join(
        f"{s['name']} ({s['country'] or 'no country'})" for _, s in sorted(names["suppliers"].items(), key=lambda x: int(x[0]))))
    lines.append("Warehouses: " + "; ".join(w["name"] for w in names["warehouses"].values()))
    lines.append("Country codes: TH = Thailand.")
    return "\n".join(lines)


def _history_block(history: list[dict] | None) -> str:
    """The approved changes, numbered, oldest first (for "undo the last two changes", "go back to before ...")."""
    if not history:
        return ""
    lines = ["Change history (approved changes, oldest first):"]
    for n, entry in enumerate(history, start=1):
        parts = []
        for op in entry.get("ops") or []:
            r = op.get("rule") or {}
            desc = r.get("description") or (rules.describe(r) if r.get("type") else "")
            parts.append(f"{'added' if op.get('op') == 'add' else 'removed'} {r.get('id') or op.get('rule_id')}"
                         + (f" ({desc})" if desc else ""))
        lines.append(f"- Change {n}: " + "; ".join(parts))
    return "\n".join(lines)


def _rules_block(active_rules: list[dict]) -> str:
    if not active_rules:
        return "Active rules: none."
    lines = ["Active rules (for references like 'the old rule' or 'the Castorella rule'):"]
    for r in active_rules:
        lines.append(f"- {r.get('id')}: {r.get('description') or rules.describe(r)}")
    return "\n".join(lines)


def _pending_block(pending: dict | None) -> str:
    if not pending:
        return ""
    lines = [f"We asked the planner: {pending.get('question', '')}",
             f"Their original message was:\n{pending.get('original_text', '')}"]
    for i, opt in enumerate(pending.get("options") or [], start=1):
        lines.append(f"Option {i}: {opt.get('label', '')}")
    return "\n".join(lines) + "\n\nTheir reply follows."


def build_messages(text: str, sources: dict[str, str], names: dict, active_rules: list[dict],
                   pending: dict | None = None, history: list[dict] | None = None) -> list[dict]:
    """Chat messages for one extraction: system instructions + names, the invented examples, then the input."""
    msgs = [{"role": "system", "content": SYSTEM + "\n" + _names_block(names)}]
    for ex_text, ex_table in EXAMPLES:
        content = ex_text if ex_text.startswith("Active rules") else f"Message:\n{ex_text}"
        msgs.append({"role": "user", "content": content})
        msgs.append({"role": "assistant", "content": json.dumps(copy.deepcopy(ex_table))})
    parts = ([_rules_block(active_rules)] + ([_history_block(history)] if history else [])
             + ([_pending_block(pending)] if pending else []) + [f"Message:\n{text}"])
    for name, body in sources.items():
        if name not in ("message", "original message"):
            parts.append(f"Attached file {name}:\n{body}")
    msgs.append({"role": "user", "content": "\n\n".join(parts)})
    return msgs
