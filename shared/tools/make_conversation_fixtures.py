"""Source of shared/conversation_fixtures.json (CONTRACT.md v0.4): the turns the 17 example cases do not
cover well, i.e. questions, data gaps, declines, conflicts, follow-up answers, batches, withdrawals, undo,
dates, names and document-versus-database contradictions.

    python shared/tools/make_conversation_fixtures.py     # writes the JSON
    python shared/tools/validate_conversations.py         # proves every fixture is true for our data

Each scenario is what parse() should return for one message, given the active rules, the pending
question and the history. Rules are written in the stored form; the validator also checks the wire form
against shared/schema/parse_result.schema.json. These are NOT kit cases: the kit's run_tests.py cannot play
them; the parser person runs them with validate_conversations.py --parser (calls parsing.parse).
"""
import json
import os

import jsonfmt  # noqa: E402 (shared/tools/jsonfmt.py, next to this script)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "conversation_fixtures.json")

DRINKS, SNACKS = [7, 8, 9, 10, 11, 12], [1, 2, 3, 4, 5, 6]
ALL_WEEKS = None


def rule(t, desc, scope=None, rid=None, label=None, **params):
    r = {"type": t, "description": desc,
         "scope": {"suppliers": None, "products": None, "warehouses": None, "weeks": None, **(scope or {})},
         "params": params}
    if rid:
        r["id"] = rid
    if label:
        r["label"] = label
    return r


def add(r):
    return {"op": "add", "rule": r}


def remove(rid):
    return {"op": "remove", "rule_id": rid}


def reply(type_, text, ops=(), cause=None, pending=None):
    return {"type": type_, "text": text, "ops": list(ops), "cause": cause, "pending": pending}


def cause(kind, mention, rules=None, suppliers=None, products=None, field=None):
    return {"kind": kind, "rules": rules, "suppliers": suppliers, "products": products, "field": field, "mention": mention}


def pending(original, question, *, options=None, literal=None, draft=None, missing=None, files=None, asked=1):
    return {"original_text": original, "files": files, "question": question, "options": options,
            "literal_ops": literal, "draft_ops": draft, "missing": missing, "questions_asked": asked}


# --- reusable rules -------------------------------------------------------------------------------------------
BAN_BRENKHOF_LOTION = rule("line_max", "No order of Body Lotion 250 ml to Brenkhof Produktion in any week.",
                           {"suppliers": [2], "products": [21]}, max_units=0)
LOTION_LT = rule("data_change", "Wiszelka Partners delivers Body Lotion 250 ml in 3 weeks.",
                 ) | {"params": {"changes": {"lead_time": [{"supplier": 5, "product": 21, "lead_time_weeks": 3}]}}}
DRINKS_40 = rule("stock_min", "Each drink has at least 40 days of stock at the end of each week.", {"products": DRINKS},
                 rid="R1", days=40)
MAX25_ALL = rule("stock_max_on_arrival", "In a week in which a new order arrives, each product has at most 25 days of stock.", days=25)
MAX25_NO_DRINKS = rule("stock_max_on_arrival",
                       "In a week in which a new order arrives, each product except Drinks has at most 25 days of stock.",
                       {"products": [p for p in range(1, 31) if p not in DRINKS]}, days=25)
MEK_ODD = rule("line_max", "No order to Mekoralis Trading in weeks 2, 4, 6, 8, 10 and 12.",
               {"suppliers": [3], "weeks": [2, 4, 6, 8, 10, 12]}, max_units=0)
MEK_EVEN = rule("line_max", "No order to Mekoralis Trading in weeks 1, 3, 5, 7, 9, 11 and 13.",
                {"suppliers": [3], "weeks": [1, 3, 5, 7, 9, 11, 13]}, max_units=0)
WIS_MAX = rule("sum_limit", "Orders to Wiszelka Partners have at most 5,000 units in total.", {"suppliers": [5]}, rid="R1",
               measure="quantity", op="<=", value=5000)
WIS_MIN = rule("sum_limit", "Orders to Wiszelka Partners have at least 8,000 units in total.", {"suppliers": [5]},
               measure="quantity", op=">=", value=8000)
COND_NO_LOSS = rule("lost_sales_max", "Lost sales of Conditioner 300 ml in Hamburg are at most 0 units in total.",
                    {"products": [20], "warehouses": [1]}, max_units=0)
COND_FROM_7 = rule("lost_sales_max", "Lost sales of Conditioner 300 ml in Hamburg from week 7 on are at most 0 units in total.",
                   {"products": [20], "warehouses": [1], "weeks": list(range(7, 14))}, max_units=0)
HAMBURG_CAP = rule("sum_limit", "Orders for Hamburg cost at most 60,000 euros in total.", {"warehouses": [1]}, rid="R1",
                   label="Hamburg spend cap", measure="spend", op="<=", value=60000)
CASTO_CLOSED = rule("line_max", "No order to Castorella Alimentos in week 3.", {"suppliers": [6], "weeks": [3]}, rid="R2",
                    label="Castorella closure week 3", max_units=0)
CASTO_CLOSED_NEW = rule("line_max", "No order to Castorella Alimentos in week 3.", {"suppliers": [6], "weeks": [3]}, max_units=0) | {
    "source": {"kind": "document", "text": None, "file": "castorella.eml",
               "quote": "our filling line is serviced in the week of 18 January", "evidence": None}}
SIAMELLE_600 = rule("multiple_of", "Each order line to Siamelle Naturals is a multiple of 600 units.", {"suppliers": [4]}, multiple=600)

CSV = ("Product,Warehouse,Minimum units,Status\n"
       "Ginger Shot 60 ml,Munich,350,approved\n"
       "Hand Soap 300 ml,Hamburg,500,approved\n"
       "Dish Soap 500 ml,Munich,700,draft\n"
       "Seaweed Snack 40 g,Hamburg,300,approved\n")
EMAIL = ("From: Lucía Ferrán <lucia.ferran@castorella.example>\nSubject: Q1 update\n\n"
         "Dear team,\nour filling line is serviced in the week of 18 January, so we cannot take orders that week.\n"
         "As agreed, our price for Olive Oil 500 ml stays at 4.20 euros per unit for all of Q1.\n"
         "Best wishes, Lucía\n")
OLIVE_420 = rule("data_change", "Castorella Alimentos sells Olive Oil 500 ml at 4.20 euros.") | {
    "params": {"changes": {"price": [{"supplier": 6, "product": 17, "price": 4.2}]}},
    "source": {"kind": "document", "text": None, "file": "castorella.eml",
               "quote": "our price for Olive Oil 500 ml stays at 4.20 euros per unit", "evidence": None}}

SCENARIOS = [
    # ---- data gaps and their answers
    {"id": "cv-01", "topic": "data_gap: missing lead time (Wiszelka x Body Lotion)",
     "say": "Buy Body Lotion only from Wiszelka Partners, Brenkhof is too expensive.",
     "result": reply("data_gap",
                     "Wiszelka Partners has no lead time for Body Lotion 250 ml in our data, so I can't plan orders "
                     "there. What is the lead time in weeks?",
                     cause=cause("missing_value", ["Wiszelka", "Body Lotion", "lead time"], suppliers=[5], products=[21],
                                 field="Supplier_Product.LeadTimeWeeks"),
                     pending=pending("Buy Body Lotion only from Wiszelka Partners, Brenkhof is too expensive.",
                                     "What is Wiszelka's lead time for Body Lotion 250 ml?",
                                     draft=[add(BAN_BRENKHOF_LOTION)],
                                     missing=[{"entity": "lane", "id": [5, 21], "field": "lead_time_weeks"}]))},
    {"id": "cv-02", "topic": "follow-up: the planner gives the missing value -> data_change + original rule",
     "pending_from": "cv-01", "say": "Their lead time for Body Lotion is 3 weeks.",
     "result": reply("proposal",
                     "I understood: Wiszelka Partners delivers Body Lotion 250 ml in 3 weeks, and no Body Lotion is "
                     "ordered from Brenkhof Produktion. Approve to activate.",
                     ops=[add(LOTION_LT), add(BAN_BRENKHOF_LOTION)])},
    {"id": "cv-03", "topic": "data_gap: wrong price (Castorella x Surface Cleaner 195 EUR)",
     "say": "From now on, buy all Surface Cleaner from Castorella.",
     "result": reply("data_gap",
                     "Castorella Alimentos lists Surface Cleaner 750 ml at 195.00 euros per unit, while Wiszelka "
                     "charges 1.70 euros. That price looks wrong. What is the correct price?",
                     cause=cause("wrong_value", ["Castorella", "Surface Cleaner", "price"], suppliers=[6], products=[27],
                                 field="Supplier_Product.Price"),
                     pending=pending("From now on, buy all Surface Cleaner from Castorella.",
                                     "What is Castorella's correct price for Surface Cleaner 750 ml?",
                                     draft=[add(rule("line_max", "No order of Surface Cleaner 750 ml to Wiszelka Partners in any week.",
                                                     {"suppliers": [5], "products": [27]}, max_units=0))],
                                     missing=[{"entity": "lane", "id": [6, 27], "field": "price"}]))},
    {"id": "cv-04", "topic": "data_gap: shelf life 0 (Kitchen Roll)",
     "say": "No household product may have more stock than a quarter of its shelf life when a delivery comes in.",
     "result": reply("data_gap",
                     "Kitchen Roll 4-pack has a shelf life of 0 days in our data, so a quarter of its shelf life would "
                     "forbid any stock. What is its real shelf life?",
                     cause=cause("wrong_value", ["Kitchen Roll", "shelf life"], products=[29], field="Product.ShelfLifeDays"),
                     pending=pending("No household product may have more stock than a quarter of its shelf life when a delivery comes in.",
                                     "What is the shelf life of Kitchen Roll 4-pack?",
                                     missing=[{"entity": "product", "id": [29], "field": "shelf_life_days"}]))},
    {"id": "cv-05", "topic": "data_gap: missing country (Mekoralis)",
     "say": "Stop ordering from suppliers outside the EU.",
     "result": reply("data_gap",
                     "Mekoralis Trading has no country in our data, so I can't tell whether it is in the EU. "
                     "Where is Mekoralis based? Siamelle Naturals is listed as \"TH\", which I read as Thailand.",
                     cause=cause("missing_value", ["Mekoralis", "country"], suppliers=[3], field="Supplier.Country"),
                     pending=pending("Stop ordering from suppliers outside the EU.", "Where is Mekoralis Trading based?",
                                     missing=[{"entity": "supplier", "id": [3], "field": "country"}]))},
    # ---- conflicts and their answers
    {"id": "cv-06", "topic": "question: >= total conflicts with an active <= total",
     "active": [WIS_MAX], "say": "We committed to buying at least 8,000 units from Wiszelka this quarter.",
     "new_rule": WIS_MIN,
     "result": reply("question",
                     "The active rule R1 allows at most 5,000 units from Wiszelka Partners, so at least 8,000 units "
                     "can't hold as well. Should the 8,000-unit commitment replace R1?",
                     cause=cause("conflict", ["R1", "5,000", "Wiszelka"], rules=["R1"], suppliers=[5]),
                     pending=pending("We committed to buying at least 8,000 units from Wiszelka this quarter.",
                                     "Replace R1 (at most 5,000 units) with the 8,000-unit commitment?",
                                     options=[{"label": "replace R1", "ops": [remove("R1"), add(WIS_MIN)]}]))},
    {"id": "cv-07", "topic": "question: maximum below an active minimum (offers two readings)",
     "active": [DRINKS_40], "say": "Keep every product under 25 days of stock.", "new_rule": MAX25_ALL,
     "result": reply("question",
                     "The active rule R1 keeps at least 40 days of stock for drinks, so a 25-day maximum can't hold for "
                     "drinks. Should the maximum leave out drinks, or replace the 40-day drinks rule?",
                     cause=cause("conflict", ["40 days", "drinks"], rules=["R1"], products=DRINKS),
                     pending=pending("Keep every product under 25 days of stock.", "Leave out drinks, or replace R1?",
                                     options=[{"label": "leave out drinks", "ops": [add(MAX25_NO_DRINKS)]},
                                              {"label": "replace R1", "ops": [remove("R1"), add(MAX25_ALL)]}]))},
    {"id": "cv-08", "topic": "follow-up: the planner picks an option",
     "active": [DRINKS_40], "pending_from": "cv-07", "say": "Leave the drinks out of it.",
     "result": reply("proposal",
                     "I understood: in a week in which a new order arrives, each product except Drinks has at most 25 "
                     "days of stock. The 40-day drinks rule R1 stays. Approve to activate.",
                     ops=[add(MAX25_NO_DRINKS)])},
    # ---- an unclear rule, and the test script's "as written" answer
    {"id": "cv-09", "topic": "question: two readings (which week does the rhythm start?)",
     "say": "Order from Mekoralis only every other week.",
     "result": reply("question",
                     "Should the orders to Mekoralis Trading go out in the odd weeks (1, 3, 5, ...) or in the even weeks "
                     "(2, 4, 6, ...)?",
                     cause=cause("ambiguous", ["Mekoralis", "week"], suppliers=[3]),
                     pending=pending("Order from Mekoralis only every other week.", "Odd or even weeks?",
                                     options=[{"label": "odd weeks", "ops": [add(MEK_ODD)]},
                                              {"label": "even weeks", "ops": [add(MEK_EVEN)]}],
                                     literal=[add(MEK_ODD)]))},
    {"id": "cv-10", "topic": "follow-up: 'Apply the rule exactly as I wrote it.' -> literal_ops, never ask again",
     "pending_from": "cv-09", "say": "Apply the rule exactly as I wrote it.",
     "result": reply("proposal",
                     "I understood: orders to Mekoralis Trading go out every other week, starting in week 1 (no order in "
                     "weeks 2, 4, 6, 8, 10 and 12). Approve to activate.", ops=[add(MEK_ODD)])},
    # ---- impossible, unsupported
    {"id": "cv-11", "topic": "question (D5): unavoidable lost sales",
     "say": "We can't afford to lose any sales of Conditioner in Hamburg.", "new_rule": COND_NO_LOSS, "impossible": True,
     "result": reply("question",
                     "Conditioner 300 ml in Hamburg loses 1,585 units of sales before week 7 in every plan, because no "
                     "new order can arrive earlier. Should the rule apply from week 7 on?",
                     cause=cause("impossible", ["Conditioner", "Hamburg", "week 7"], products=[20]),
                     pending=pending("We can't afford to lose any sales of Conditioner in Hamburg.", "Apply from week 7 on?",
                                     options=[{"label": "from week 7", "ops": [add(COND_FROM_7)]}]))},
    {"id": "cv-12", "topic": "decline: no checker check can express a share between suppliers",
     "say": "At least 30% of our Coconut Milk must come from Brenkhof.",
     "result": reply("decline",
                     "I can't model a share between suppliers: rules can limit or require quantities, but not a "
                     "percentage of Coconut Milk 400 ml from Brenkhof Produktion. I can set a minimum number of units "
                     "from Brenkhof instead.",
                     cause=cause("unsupported", ["Coconut Milk", "Brenkhof"], suppliers=[2], products=[14]))},
    {"id": "cv-13", "topic": "decline: impossible on its own (capacity)",
     "say": "Keep 100 days of stock of everything.",
     "new_rule": rule("stock_min", "Each product has at least 100 days of stock at the end of each week.", days=100),
     "impossible": True,
     "result": reply("decline",
                     "100 days of stock for every product needs more space than Hamburg's capacity of 86,000 units, so "
                     "no plan can meet it.",
                     cause=cause("impossible", ["capacity", "Hamburg"]))},
    {"id": "cv-14", "topic": "withdrawn: the planner drops the open proposal",
     "proposal_open": True, "say": "Never mind, forget that last rule.",
     "result": reply("decline", "OK, I dropped the proposal. Nothing changed in the plan.",
                     cause=cause("withdrawn", []))},
    # ---- batches
    {"id": "cv-15", "topic": "batch: a CSV list -> one proposal with one rule per approved row",
     "say": "Here is the minimum stock list from the warehouses. Apply what is approved.",
     "files": [{"name": "minimums.csv", "content": CSV}],
     "result": reply("proposal",
                     "I understood three minimums from the approved rows: Ginger Shot 60 ml in Munich 350 units, "
                     "Hand Soap 300 ml in Hamburg 500 units, Seaweed Snack 40 g in Hamburg 300 units. The draft row "
                     "for Dish Soap is left out. Approve to activate.",
                     ops=[add(rule("stock_min", "Ginger Shot 60 ml in Munich has at least 350 units at the end of each week.",
                                   {"products": [8], "warehouses": [2]}, units=350)),
                          add(rule("stock_min", "Hand Soap 300 ml in Hamburg has at least 500 units at the end of each week.",
                                   {"products": [22], "warehouses": [1]}, units=500)),
                          add(rule("stock_min", "Seaweed Snack 40 g in Hamburg has at least 300 units at the end of each week.",
                                   {"products": [6], "warehouses": [1]}, units=300))])},
    {"id": "cv-16", "topic": "batch with one gap: ask about the gap, hold the clear rules in draft_ops",
     "say": "Three things: Siamelle ships in pallets of 600 now, Castorella is closed in week 3, and buy all Surface Cleaner from Castorella.",
     "result": reply("data_gap",
                     "Two of the three are clear (Siamelle pallets of 600, Castorella closed in week 3). For the third: "
                     "Castorella Alimentos lists Surface Cleaner 750 ml at 195.00 euros per unit, which looks wrong. "
                     "What is the correct price?",
                     cause=cause("wrong_value", ["Castorella", "Surface Cleaner", "price"], suppliers=[6], products=[27],
                                 field="Supplier_Product.Price"),
                     pending=pending("Three things: Siamelle ships in pallets of 600 now, Castorella is closed in week 3, and buy all Surface Cleaner from Castorella.",
                                     "What is Castorella's correct price for Surface Cleaner 750 ml?",
                                     draft=[add(SIAMELLE_600), add({k: v for k, v in CASTO_CLOSED.items() if k not in ("id", "label")})],
                                     missing=[{"entity": "lane", "id": [6, 27], "field": "price"}]))},
    # ---- document vs database: ask when the planner did not tell us to use the document's value ...
    {"id": "cv-17", "topic": "question: a document contradicts the database in passing",
     "say": "Castorella wrote to us, see attached. Please put their closure into the plan.",
     "files": [{"name": "castorella.eml", "content": EMAIL}],
     "contradiction": {"supplier": 6, "product": 17, "field": "price", "document": 4.20},
     "result": reply("question",
                     "I'll block Castorella Alimentos in week 3 as they wrote. Their email also says Olive Oil 500 ml "
                     "costs 4.20 euros, but our data says 4.60 euros. Should I plan with 4.20 euros too?",
                     cause=cause("document_vs_data", ["Olive Oil", "4.20", "4.60"], suppliers=[6], products=[17],
                                 field="Supplier_Product.Price"),
                     pending=pending("Castorella wrote to us, see attached. Please put their closure into the plan.",
                                     "Use 4.20 euros for Castorella's Olive Oil 500 ml?", files=["castorella.eml"],
                                     draft=[add(CASTO_CLOSED_NEW)],
                                     options=[{"label": "use 4.20", "ops": [add(OLIVE_420)]},
                                              {"label": "keep 4.60", "ops": []}]))},
    # ... and propose when the planner tells us to use it (an unneeded question scores 0)
    {"id": "cv-22", "topic": "proposal: the planner tells us to use the document's value",
     "say": "Please plan with the price in Castorella's attached confirmation.",
     "files": [{"name": "castorella.eml", "content": EMAIL}],
     "contradiction": {"supplier": 6, "product": 17, "field": "price", "document": 4.20},
     "result": reply("proposal", "I understood: Castorella Alimentos sells Olive Oil 500 ml at 4.20 euros (our data "
                                 "said 4.60 euros). Approve to activate.", ops=[add(OLIVE_420)])},
    # ---- ids, labels, undo, D7, D8
    {"id": "cv-18", "topic": "remove by label",
     "active": [HAMBURG_CAP, CASTO_CLOSED], "say": "Drop the Hamburg spend cap.",
     "result": reply("proposal", "I understood: remove R1 (Hamburg spend cap). Approve to activate.", ops=[remove("R1")])},
    {"id": "cv-19", "topic": "undo the last change = rules.invert_ops(history[-1])",
     "active": [CASTO_CLOSED | {"id": "R3", "label": "Castorella closure week 5", "scope": {**CASTO_CLOSED["scope"], "weeks": [5]},
                                "description": "No order to Castorella Alimentos in week 5."}],
     "history": [{"proposal": 2, "ops": [{"op": "remove", "rule_id": "R2", "rule": CASTO_CLOSED},
                                         add(CASTO_CLOSED | {"id": "R3", "label": "Castorella closure week 5",
                                                             "scope": {**CASTO_CLOSED["scope"], "weeks": [5]},
                                                             "description": "No order to Castorella Alimentos in week 5."})]}],
     "say": "Undo the last change.",
     "result": reply("proposal", "I understood: undo the last change. R3 (Castorella closure week 5) is removed and R2 "
                                 "(Castorella closure week 3) comes back. Approve to activate.",
                     ops=[remove("R3"), add(CASTO_CLOSED)])},
    {"id": "cv-20", "topic": "D7: a stricter rule is not a conflict",
     "active": [DRINKS_40], "say": "Ginger Shot needs 60 days of stock.",
     "new_rule": rule("stock_min", "Ginger Shot 60 ml has at least 60 days of stock at the end of each week.", {"products": [8]}, days=60),
     "result": reply("proposal", "I understood: Ginger Shot 60 ml has at least 60 days of stock at the end of each week. "
                                 "The 40-day drinks rule R1 stays; for Ginger Shot the 60 days bind. Approve to activate.",
                     ops=[add(rule("stock_min", "Ginger Shot 60 ml has at least 60 days of stock at the end of each week.",
                                   {"products": [8]}, days=60))])},
    {"id": "cv-21", "topic": "D8: a rule that only acts after week 13",
     "say": "From April, Castorella raises its olive oil price by 10%.",
     "result": reply("proposal", "Noted: the price rise starts in April, after the plan ends in week 13 (29 March), so the "
                                 "plan does not change. Approve to confirm.", ops=[],
                     cause=cause("out_of_horizon", ["April"]))},
]

DATES = [  # text, first day, last day, weeks (rules.weeks_overlapping, "any_day")
    {"text": "25 January to 7 February", "first": "2027-01-25", "last": "2027-02-07", "weeks": [4, 5]},
    {"text": "the first half of February", "first": "2027-02-01", "last": "2027-02-14", "weeks": [5, 6]},
    {"text": "15 to 28 February", "first": "2027-02-15", "last": "2027-02-28", "weeks": [7, 8]},
    {"text": "Wednesday 13 to Friday 15 January", "first": "2027-01-13", "last": "2027-01-15", "weeks": [2]},
    {"text": "Christmas until 6 January", "first": "2026-12-24", "last": "2027-01-06", "weeks": [1]},
    {"text": "March", "first": "2027-03-01", "last": "2027-03-31", "weeks": [9, 10, 11, 12, 13]},
    {"text": "from 22 March on", "first": "2027-03-22", "last": "2027-12-31", "weeks": [12, 13]},
    # A month NAME uses the README rule (month of the Monday: "April" has no plan week, see MONTHS); explicit
    # closure DATES use the overlap rule, so a closure from 1 April still blocks week 13 (29 March - 4 April).
    {"text": "closed 1 to 30 April", "first": "2027-04-01", "last": "2027-04-30", "weeks": [13]},
]
WEEK_OF = [  # "for orders from <date>" -> first week (rules.week_of_date)
    {"text": "1 February", "date": "2027-02-01", "week": 5},
    {"text": "4 January", "date": "2027-01-04", "week": 1},
    {"text": "Sunday 10 January", "date": "2027-01-10", "week": 1},
    {"text": "29 March", "date": "2027-03-29", "week": 13},
]
MONTHS = [{"text": "January", "weeks": [1, 2, 3, 4]}, {"text": "February", "weeks": [5, 6, 7, 8]},
          {"text": "March", "weeks": [9, 10, 11, 12, 13]}, {"text": "April", "weeks": []}]
NAMES = [  # text -> expected best hit (rules.resolve_name)
    {"text": "Munich", "kind": "warehouse", "id": 2, "exact": True},
    {"text": "München", "kind": "warehouse", "id": 2, "exact": True},
    {"text": "Munchen", "kind": "warehouse", "id": 2, "exact": True},
    {"text": "HH", "kind": "warehouse", "id": 1, "exact": True},
    {"text": "oat drink", "kind": "product", "id": 10, "exact": True},
    {"text": "Olive Oil 500ml", "kind": "product", "id": 17, "exact": True},
    {"text": "SNK-004", "kind": "product", "id": 4, "exact": True},
    {"text": "toiletries", "kind": "category", "id": "Personal Care", "exact": True},
    {"text": "beverages", "kind": "category", "id": "Drinks", "exact": True},
    {"text": "Lotavana", "kind": "supplier", "id": 1, "exact": True},
    {"text": "Lotavanna", "kind": "supplier", "id": 1, "exact": False},
    {"text": "Castorela Alimentos", "kind": "supplier", "id": 6, "exact": False},
    {"text": "Ginger Shots", "kind": "product", "id": 8, "exact": False},
    {"text": "Koopelio", "kind": "retailer", "id": 5, "exact": True},
]


def main():
    doc = {"_about": "Conversation fixtures, CONTRACT.md v0.4. Source: shared/tools/make_conversation_fixtures.py. "
                     "Check: python shared/tools/validate_conversations.py",
           "scenarios": SCENARIOS, "dates": DATES, "week_of": WEEK_OF, "months": MONTHS, "names": NAMES}
    with open(OUT, "w") as f:
        jsonfmt.dump(doc, f)  # short lists on one line (shared/tools/jsonfmt.py)
        f.write("\n")
    print(f"wrote shared/conversation_fixtures.json: {len(SCENARIOS)} scenarios, {len(DATES) + len(WEEK_OF) + len(MONTHS)} dates, {len(NAMES)} names")


if __name__ == "__main__":
    main()
