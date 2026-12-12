"""Parser: planner message + attached files -> one answer (section 3 of CONTRACT.md, design
docs/superpowers/specs/2026-12-12-parser-design.md).

Fixed pipeline, the LLM only reads; code decides:
  1. EXTRACT  the model fills the extraction table (names, numbers, quotes, doubts)        extract.py
  2. GROUND   every quote is found in the input, every number in its quote                 ground.py
  3. RESOLVE  names -> ids via the data, weeks/dates/months -> weeks by code                resolve.py
  4. VALIDATE rules.validate_rule; grounding or validation problems -> ONE repair round
  5. DECIDE   proposal, or question/decline naming the cause                               reply.py

Slice 1 covers clear rules in the message itself. Files, data gaps, ambiguity, conflicts, follow-ups to our own
questions and remove/replace come in later slices. Never raises: the service needs a valid answer every time.
"""

from __future__ import annotations

import json
import os
import re
import time
import traceback

from . import reply
from .conflicts import binding_notes, conflict_answer
from .gaps import gap_answer, gaps_for, known_gaps, new_supplier_gap
from .impossible import impossible_answer, lost_sales_answer
from .readings import ambiguity_answer, same_plan, two_readings
from .deps import llm, rules
from .extract import extract, repair
from .files import read_files
from .rowcheck import is_table, judge_tables
from .timeagent import disagreement, judge_weeks
from .translator import apply_derived, suppliers_fit, translate
from .groups import gap_items as group_gap_items, judge_group
from .relation import relation
from .docvalues import asks_to_use, differences
from .numagent import stated_numbers
from .prompt import build_messages
from .ground import change_problems, find_quote, number_problems, ungrounded_scope
from .resolve import change_to_rule, row_to_rule

ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")

PARSE_BUDGET_S = 100.0   # the service cuts parse() at 110 s
MODEL_CAP_S = 90.0       # service/llm.py's own hard deadline per call
REPAIR_MIN_S = 20.0      # no repair round with less time left than this

_DATA_CACHE: dict = {}


def _data(db_path: str, active_rules: list[dict]) -> dict:
    """The data with the active data changes applied. The file is read once per (path, mtime) (DECISIONS 01:20)."""
    key = (db_path, os.path.getmtime(db_path))
    if key not in _DATA_CACHE:
        _DATA_CACHE.clear()
        _DATA_CACHE[key] = rules.load_data(db_path)
    changes = [r for r in active_rules if r.get("type") == "data_change"]
    return rules.apply_rule_changes(_DATA_CACHE[key], changes) if changes else _DATA_CACHE[key]


def _row_line(match: dict, sources: dict[str, str]) -> str | None:
    """The table line ("row N: ...") a quote sits in, when it comes from a CSV/TSV file; else None."""
    name = match["source"]
    if not re.search(r"\.(csv|tsv)$", name, re.I):
        return None
    src = sources[name]
    start = src.rfind("\n", 0, match["start"]) + 1
    end = src.find("\n", match["end"])
    return src[start:end if end >= 0 else len(src)]


_INCLUDE = r"(apply|include|including|use|add|take|also|too|as well|even|all)"


def _where(i: int, row: dict) -> str:
    """How a repair message points at one cell of the table: the row number, its action and type, its quote."""
    return f"row {i + 1} ({row.get('action', 'add')} {row.get('type')}, quote '{row.get('quote') or ''}')"


def _sentence_of(quote: str, text: str) -> str:
    """The sentence of the message the quote is in (up to the previous . ! ? or line break), or the quote."""
    low, q = text.lower(), (quote or "").lower()[:40]
    at = low.find(q) if q else -1
    if at < 0:
        return quote or ""
    start = max(low.rfind(c, 0, at) for c in ".!?\n") + 1
    ends = [i for i in (low.find(c, at + len(q)) for c in ".!?\n") if i >= 0]
    return text[start:min(ends) if ends else len(text)]


_PRODUCT_KEYS = set(rules.SELECTOR_PRODUCT_KEYS)
_SUPPLIER_KEYS = {"supplier_names", "supplier_country"}
_WAREHOUSE_KEYS = {"warehouse_names"}


def _inherit_scope(row: dict, old: dict | None, data: dict) -> dict:
    """Fix B: "Replace the rice and curry paste rule with 30 days in Hamburg only" names no products: the new rule
    is about the old rule's products. For each part of the scope the replacing row leaves unsaid (products,
    suppliers, warehouses), take the old rule's. Runs after grounding (inherited names aren't in the message)."""
    if not old:
        return row
    sel = {k: v for k, v in (row.get("selector") or {}).items() if v not in (None, [], {})}
    old_scope = old.get("scope") or {}
    old_sel = old_scope.get("selector") or {}
    tables = {"products": "products", "suppliers": "suppliers", "warehouses": "warehouses"}
    names_key = {"products": "product_names", "suppliers": "supplier_names", "warehouses": "warehouse_names"}
    for part, keys in (("products", _PRODUCT_KEYS), ("suppliers", _SUPPLIER_KEYS), ("warehouses", _WAREHOUSE_KEYS)):
        if any(k in sel for k in keys):
            continue
        from_sel = {k: v for k, v in old_sel.items() if k in keys}
        if from_sel:
            sel.update(from_sel)
        elif old_scope.get(part):
            sel[names_key[part]] = [data[tables[part]][i]["name"] for i in old_scope[part]]
    if old_sel.get("exclude") and "exclude" not in sel:
        sel["exclude"] = old_sel["exclude"]
    return {**row, "selector": sel}


def _translated(text, quotes, sources, data, active_rules, deadline, verdicts, name_text, left, call,
                pending=None) -> dict:
    """Run the translator on the quotes that fit no rule type. Returns {"ops", "problems", "issues",
    "understood", "notes"} for usable rows, {"gaps": [...]} when a needed data fact is 0 or missing,
    {"cannot": reason} when the agent says the blocks can't express it, or {} when the call failed."""
    try:
        system = build_messages(text, {}, rules.load_names(), active_rules)[0]["content"]
        out = translate(system, quotes, data, min(MODEL_CAP_S, left() - 10), call=call)
    except Exception:
        return {}
    if out["result"] == "cannot":
        return {"cannot": out.get("how") or "no rule type can express it"}
    if not (out.get("how") or "").strip():
        return {}
    rows = [{**r, "_translated": True, "action": "add", "target": None} for r in out["rows"]]
    rows, problems, gaps = apply_derived(rows, out.get("derived") or [], data)
    if gaps:
        return {"gaps": gaps}
    if problems:
        return {}
    t_ops, t_problems, t_issues, t_understood, _ = _evaluate(
        {"intent": "rules", "rows": rows, "targets": []}, sources, text, data, active_rules, deadline, verdicts,
        name_text)
    if t_problems or not t_ops:
        return {}
    how = out.get("how") or ""
    return {"ops": t_ops, "problems": [], "issues": t_issues, "understood": t_understood,
            "notes": [f"I expressed '{q}' with the rule types we have: {how}" for q in quotes[:1]] if how else []}


def _fill_from_gap(tbl: dict, pending: dict, data: dict) -> dict:
    """Fix 2 (exam x-401): "That price is a typo. Castorella charges 1.95" names no product; the product is in our
    question. When we asked about exactly one supplier/product, a value without them takes theirs."""
    missing = pending.get("missing") or []
    if len(missing) != 1:
        return tbl
    m = missing[0]
    sup = prod = None
    if m.get("entity") == "lane" and isinstance(m.get("id"), list):
        sup, prod = m["id"]
    elif m.get("entity") == "supplier":
        sup = m.get("id")
    elif m.get("entity") == "product":
        prod = m.get("id")
    names = {"supplier": data["suppliers"].get(sup, {}).get("name") if sup else None,
             "product": data["products"].get(prod, {}).get("name") if prod else None}
    kinds = {"lane": ("price", "lead_time", "min_order_quantity", "price_pct", "lead_time_delta"),
             "supplier": ("attribute",), "product": ("attribute",)}.get(m.get("entity"), ())
    rows = []
    for row in tbl.get("rows") or []:
        if row.get("type") == "data_change":   # only a value that names nothing, of the kind we asked about
            row = {**row, "changes": [{**ch, **{k: v for k, v in names.items() if v}}
                                      if ch.get("kind") in kinds and not ch.get("supplier") and not ch.get("product")
                                      else ch for ch in row.get("changes") or []]}
        rows.append(row)
    return {**tbl, "rows": rows}


def _document_values(text, ops, data, pending, files, left, call, notes) -> dict | None:
    """Values an attached document states (data_change rules from a file), compared with our data (docvalues.py).
    None when there are none. Values our data already has are dropped. Different values: proposed with the old and
    the new value named when the planner asks to use the document, else a question naming both values."""
    from_files = [op for op in ops if op["op"] == "add" and op["rule"]["type"] == "data_change"
                  and (op["rule"].get("source") or {}).get("file")]
    if not from_files:
        return None
    others = [op for op in ops if op not in from_files]
    kept_ops, sentences = [], []
    for op in from_files:
        changes, said = differences(op["rule"], data)
        if changes:
            rule = {**op["rule"], "params": {**op["rule"]["params"], "changes": changes}}
            rule["description"] = rules.describe(rule)
            kept_ops.append({"op": "add", "rule": rule})
            sentences += said
    if not kept_ops:                    # the document only repeats what our data says
        return {"ops": others, "notes": notes + ["The document's values are already in our data."]}
    names = sorted({(op["rule"]["source"] or {}).get("file") for op in kept_ops})
    decision = None
    if pending and pending.get("document_values"):
        decision = {"decision": "use"}  # the planner answered our document question with these values
    elif left() > REPAIR_MIN_S:
        try:
            decision = asks_to_use(text, names, sentences, min(MODEL_CAP_S, left() - 10), call=call)
        except Exception:
            decision = None
    if decision and decision["decision"] == "use":
        return {"ops": others + kept_ops, "notes": notes + [f"From the document: {s}." for s in sentences]}
    q = (f"The attached document ({', '.join(names)}) states values that differ from our data: "
         + "; ".join(sentences) + ". Should I plan with the document's values?")
    cause = {"kind": "document_vs_data", "mention": names, "evidence": "; ".join(sentences)}
    pend = {**_pending(text, q, pending, files, others), "literal_ops": kept_ops, "document_values": True,
            "options": [{"label": "use the document's values", "ops": kept_ops},
                        {"label": "keep our data", "ops": []}]}
    return {"ask": {"type": "question", "text": q, "ops": [], "cause": cause, "pending": pend}}


def _undo(text: str, back_to, history: list[dict], active_rules: list[dict], pending) -> dict:
    """Go back in the change history like git: the state right after change `back_to` (None = undo only the last
    change). The model picks the point from the numbered history; code reverses every later change, newest first
    (rules.invert_ops per change), and proposes the difference to today's rules for approval."""
    if not history:
        return _ask(text, [{"kind": "no_rule", "detail": "nothing to undo", "names": []}], pending, active_rules)
    n = len(history)
    target = n - 1 if back_to is None else back_to
    if not isinstance(target, int) or not 0 <= target < n:
        listed = "; ".join(f"change {i + 1}" for i in range(n))
        q = f"Which change should I go back to? There are {n} approved changes ({listed}); 0 = before all of them."
        return {"type": "question", "text": q, "ops": [], "cause": {"kind": "ambiguous", "mention": [],
                                                                     "evidence": q},
                "pending": _pending(text, q, pending)}
    state = {r.get("id"): r for r in active_rules}
    for entry in reversed(history[target:]):            # newest first, down to the change after `target`
        for op in rules.invert_ops(entry):
            if op["op"] == "remove":
                state.pop(op["rule_id"], None)
            else:
                state[op["rule"].get("id")] = op["rule"]
    now = {r.get("id") for r in active_rules}
    ops = [{"op": "remove", "rule_id": rid} for rid in sorted(now - set(state))]
    ops += [{"op": "add", "rule": state[rid]} for rid in sorted(set(state) - now)]
    by_id = {r.get("id"): r for r in active_rules}
    said = [f"remove {op['rule_id']} ({by_id[op['rule_id']].get('description')})" if op["op"] == "remove"
            else f"restore {op['rule'].get('id')} ({op['rule'].get('description')})" for op in ops]
    back = "before all changes" if target == 0 else f"after change {target}"
    steps = n - target
    if not ops:
        return {"type": "decline", "text": f"Going back {steps} change(s), to how the rules were {back}, would not "
                                           "change any active rule, so there is nothing to undo.", "ops": [],
                "cause": {"kind": "unsupported", "mention": [], "evidence": "same rules before and after"}}
    return {"type": "proposal", "text": f"I will go back {steps} change(s), to how the rules were {back}: "
                                        + "; ".join(said) + ". Approve to activate.", "ops": ops}


def _invalid(rule: dict, data: dict) -> bool:
    try:
        return bool(rules.validate_rule(rule, data))
    except Exception:
        return True


def _rule_names(rule: dict, data: dict) -> str:
    """The rule's own words and the names of everything in its scope (for name checks on a replace)."""
    scope = rule.get("scope") or {}
    names = [rule.get("description") or "", rule.get("label") or ""]
    for key, table in (("products", "products"), ("suppliers", "suppliers"), ("warehouses", "warehouses")):
        names += [data[table][i]["name"] for i in scope.get(key) or [] if i in data[table]]
    for vals in (scope.get("selector") or {}).values():
        names += [str(v) for v in vals] if isinstance(vals, list) else []
    return " ".join(names)


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


def _where_quote(row: dict, sources: dict) -> str:
    """The name of the source (message or file) the row's quote is in."""
    q = _norm(row.get("quote") or "")[:60]
    for name, body in sources.items():
        if q and q in _norm(body):
            return name
    return "message"


def _time_key(row: dict) -> str:
    return _norm(row.get("quote") or "") + "|" + str(row.get("type"))


def _time_readings(tbl: dict, text: str, left, call, sources: dict | None = None) -> dict:
    """The time agent's weeks for every rule row, keyed by the row's quote (rows may move in a repair).
    Its failure is not ours: then the main reading stands alone (the old behaviour minus the word checks)."""
    sources = sources or {"message": text}
    rows = [(i, r, sources.get(_where_quote(r, sources), text)) for i, r in enumerate(tbl.get("rows") or [])
            if r.get("action") != "remove" and r.get("type") != "unsupported" and r.get("quote")]
    if not rows or left() < REPAIR_MIN_S:
        return {}
    try:
        verdicts = judge_weeks(rows, min(MODEL_CAP_S, left() - 10), call=call)
    except Exception:           # LLMError or anything else: never let the second reading break the message
        return {}
    by_index = {i: r for i, r, _ in rows}
    return {_time_key(by_index[i]): v for i, v in verdicts.items() if i in by_index}


def _same_scope(a: dict, b: dict) -> bool:
    """Same type, same products, suppliers and warehouses (weeks may differ)."""
    if a.get("type") != b.get("type"):
        return False
    sa, sb = a.get("scope") or {}, b.get("scope") or {}
    return all(sa.get(k) == sb.get(k) for k in ("products", "suppliers", "warehouses"))


_STOP = {"each", "from", "with", "stock", "days", "week", "weeks", "least", "most", "order", "orders", "units",
         "products", "product", "every", "only", "rule", "that", "this", "have", "after", "before", "until", "drop",
         "remove", "delete", "cancel", "change", "replace", "instead", "should", "please", "warehouse", "data"}


def _closest(name: str, kind: str | None, data: dict) -> list[str]:
    import difflib
    pool = {"product": [v["name"] for v in data["products"].values()],
            "supplier": [v["name"] for v in data["suppliers"].values()],
            "warehouse": [v["name"] for v in data["warehouses"].values()],
            "category": sorted({v["category"] for v in data["products"].values()})}.get(kind or "", [])
    low = {n.lower(): n for n in pool}
    return [low[m] for m in difflib.get_close_matches(name.lower(), list(low), n=3, cutoff=0.3)]


def _overlaps(a: dict, b: dict) -> bool:
    """Same rule type on overlapping products, suppliers, warehouses and weeks (None = all)."""
    if a.get("type") != b.get("type"):
        return False
    sa, sb = a.get("scope") or {}, b.get("scope") or {}
    for key in ("products", "suppliers", "warehouses", "weeks"):
        x, y = sa.get(key), sb.get(key)
        if x is not None and y is not None and not set(x) & set(y):
            return False
    return True


def _evaluate(tbl: dict, sources: dict[str, str], text: str, data: dict, active_rules: list[dict],
              deadline: float | None = None, verdicts: dict | None = None, name_text: str | None = None,
              doubts: list | None = None, first: bool = False, times: dict | None = None, group_fn=None,
              relation_fn=None, number_fn=None):
    """Check every row. Returns (ops, problems the model could fix, issues for the planner, understood names,
    notes for the proposal text).
    Each problem names its row and field (e.g. "row 2 (add stock_min, quote '...'): params.days = 45: ...")
    so the repair changes that cell, not another 45 elsewhere in the table."""
    files = [n for n in sources if n not in ("message", "original message")]
    if tbl.get("intent") == "not_a_rule" or not tbl.get("rows"):
        if first:                       # A1: one second look before asking "what should change?" (no word signals)
            return [], ["your table has no rule: read the message again; if the planner states a rule or a change "
                        "there, fill its row; if it is a question, thanks or small talk, answer intent not_a_rule "
                        "again"], [], [], []
        return [], [], [{"kind": "no_rule", "detail": "no rule found", "names": files}], [], []
    active = {r.get("id"): r for r in active_rules}
    ops, problems, issues, understood, notes = [], [], [], [], []
    used_rows: set = set()
    # Values the planner gives (data_change rows) come first: the other rows are resolved on the changed data,
    # so "Mekoralis is in Vietnam, 30 days for Vietnamese products" includes Mekoralis's products.
    rows = sorted(enumerate(tbl["rows"]), key=lambda ir: ir[1].get("type") != "data_change")
    changed = False
    for i, row in rows:
        if row.get("type") != "data_change" and not changed:
            changed = True
            new_changes = [op["rule"] for op in ops if op["op"] == "add" and op["rule"]["type"] == "data_change"]
            if new_changes:
                data = rules.apply_rule_changes(data, new_changes)
        where = _where(i, row)
        quote = row.get("quote") or ""
        action = row.get("action") or "add"
        if action in ("replace", "remove"):
            target = row.get("target")
            if target not in active:     # the main reading names the rule; without it we ask (no word guessing)
                issues.append({"kind": "which_rule", "detail": f"which active rule '{quote}' means",
                               "names": [r for r in active]})
                continue
        match = find_quote(quote, sources, deadline=deadline)
        if match is None:
            problems.append(f"{where}: quote: this text is not in the message" + (" or the files" if files else ""))
            continue
        row = {**row, "source": match["source"]}     # where the quote really is, not where the model says it is
        in_table = is_table(match["source"], sources.get(match["source"], ""))   # read numbers cell by cell
        line = _row_line(match, sources)
        if line is not None and action == "add":
            n = int(line.split(":", 1)[0].split()[1]) if line.startswith("row ") else None
            verdict = (verdicts or {}).get(match["source"], {}).get(n) if n else None
            if verdict is not None:                     # the row judge decided (rowcheck.py)
                used_rows.add((match["source"], n))
                if verdict["in_force"] == "no":
                    said = "you said" if verdict.get("from") == "message" else "the row says"
                    notes.append(f"I left out row {n} of {match['source']}: not in force ({said} "
                                 f"'{verdict['because']}').")
                    continue
                if verdict["in_force"] == "unsure":
                    issues.append({"kind": "unknown_status", "detail": f"row {n} of {match['source']}",
                                   "names": [verdict["because"]] if verdict["because"] else []})
                    continue
            elif match["source"] not in (verdicts or {}):   # the judge failed twice for this file: ask, no word list
                issues.append({"kind": "unknown_status", "detail": f"the rows of {match['source']}",
                               "names": [match["source"]]})
                continue
        if action == "remove":
            ops.append({"op": "remove", "rule_id": row["target"]})
            continue
        if row.get("type") == "unsupported":
            issues.append({"kind": "unsupported", "detail": f"'{quote}' fits no rule type", "names": [],
                           "quote": quote})
            continue
        if row.get("type") == "data_change":
            differ = disagreement(row, (times or {}).get(_time_key(row)))
            if differ:
                (problems.append(f"{where}: when: {differ['text']}.") if first else
                 issues.append({"kind": "time_disagree", "detail": differ["text"],
                                "names": [quote, differ["mine"], differ["theirs"]]}))
                continue
            found_problems = change_problems(row, quote, name_text or text, table=in_table)
            if any("this number is not in the quote" in p for p in found_problems) and number_fn is not None \
                    and not in_table:     # numbers in words are a sentence thing; table cells are read as cells
                found_problems = change_problems(row, quote, name_text or text, number_fn(quote), table=in_table)
            problems += [f"{where}: {p}" for p in found_problems]
            rule, row_issues, names = change_to_rule(row, data)
            understood += names
            for iss in row_issues:
                (problems.append(f"{where}: {iss['detail']}") if iss["kind"] == "invalid" else issues.append(iss))
            if rule is not None:
                src_file = row.get("source") if row.get("source") not in (None, "", "message", "original message") \
                    else None
                rule["source"] = {"kind": "document" if src_file else "planner", "text": text, "file": src_file,
                                  "quote": quote}
                ops.append({"op": "add", "rule": rule})
            continue
        differ = disagreement(row, (times or {}).get(_time_key(row)))
        if differ and first:
            problems.append(f"{where}: when: {differ['text']}.")
            continue
        if differ:
            # "as written" = the main reading (it is the planner's own words read as fields); never a loop
            mine_rule, _, _ = row_to_rule(row, data, text)
            issues.append({"kind": "time_disagree", "detail": differ["text"],
                           "names": [quote, differ["mine"], differ["theirs"]],
                           "rule": mine_rule})
            continue
        group = row.get("group") or {}
        if group.get("said"):           # a group the data has no name for: the group agent decides the members
            of = "suppliers" if group.get("of") == "suppliers" else "products"
            res = group_fn(group["said"], of, data) if group_fn else None
            if res is None:
                issues.append({"kind": "group_unclear", "detail": f"which {of} '{group['said']}' means",
                               "names": [group["said"]]})
                continue
            gaps, unclear = group_gap_items(of, res["cant_tell"], data, group["said"])
            if gaps:
                issues.append({"kind": "group_gap", "detail": f"'{group['said']}'", "names": [group["said"]],
                               "items": gaps, "row": tbl["rows"][i]})
                continue
            if unclear and not res["in"]:
                issues.append({"kind": "group_unclear", "detail": "; ".join(f"{u['name']} ({u['because']})"
                                                                            for u in unclear),
                               "names": [group["said"]] + [u["name"] for u in unclear]})
                continue
            if unclear:     # the data is there, only the meaning is borderline: propose the clear members, say so
                notes.append(f"I didn't count {', '.join(u['name'] for u in unclear)} as '{group['said']}'; "
                             "tell me if it should be.")
            if not res["in"]:
                issues.append({"kind": "empty_scope", "detail": f"no {of[:-1]} in the data that is '{group['said']}'",
                               "names": [group["said"]]})
                continue
            key = "supplier_names" if of == "suppliers" else "product_names"
            table = data["suppliers"] if of == "suppliers" else data["products"]
            sel = dict(row.get("selector") or {})
            sel[key] = [table[x]["name"] for x in sorted(res["in"])]
            row = {**row, "selector": sel, "_code_names": list(row.get("_code_names") or []) + [key]}
        derived = set(row.get("_derived") or [])
        missing = [(path, value) for path, value in number_problems(row, quote, table=in_table)
                   if path not in derived]
        if missing and number_fn is not None and not in_table:   # numbers in words: a second reading
            also = number_fn(quote)
            missing = [(path, value) for path, value in number_problems(row, quote, also, table=in_table)
                       if path not in derived]
        problems += [f"{where}: {path} = {value}: this number is not in the quote" for path, value in missing]
        if row.get("_translated"):      # names the translator added (the other suppliers): checked in the data
            problems += [f"{where}: {p}" for p in suppliers_fit(row, data)]
            made = {"supplier_names"} | set(row.get("_code_names") or [])
            scope_problems = [p for p in ungrounded_scope({**row, "selector": {
                k: v for k, v in (row.get("selector") or {}).items() if k not in made}}, sources)]
            problems += [f"{where}: {p}" for p in scope_problems]
        else:
            made = set(row.get("_code_names") or [])
            stated = dict(sources)
            if action == "replace" and row.get("target") in active:
                # "Replace the rice and curry paste rule ...": the planner points at the rule, so the names in it
                # count as said (live ex-16 reword 2: 'Jasmine Rice 1 kg' is in R1, not in the message).
                stated[f"active rule {row['target']}"] = _rule_names(active[row["target"]], data)
            problems += [f"{where}: {p}" for p in ungrounded_scope({**row, "selector": {
                k: v for k, v in (row.get("selector") or {}).items() if k not in made}}, stated)]
        if action == "replace":
            row = _inherit_scope(row, active.get(row.get("target")), data)
        rule, row_issues, names = row_to_rule(row, data, text)
        understood += names
        empty = [iss for iss in row_issues if iss["kind"] == "empty_scope"]
        if empty:
            provisional = empty[0].pop("rule")
            if gaps_for(provisional, data, known_gaps(data)):
                ops.append({"op": "add", "rule": provisional})     # _careful answers with the data_gap
                continue
        for iss in row_issues:
            if iss["kind"] == "invalid":
                problems.append(f"{where}: {iss['detail']}")
            elif first and iss["kind"] == "unknown_name":       # A3: the closest real names, then look again
                close = _closest(iss["names"][0], iss.get("kind_of_name"), data)
                problems.append(f"{where}: selector.{iss.get('key')} = '{iss['names'][0]}' is not in the data"
                                + (f"; the closest names are {', '.join(close)}" if close else "")
                                + ". Use the one the planner means; if the planner introduces a new one, keep "
                                  "their name.")
            elif first and iss["kind"] == "ambiguous_name":     # A4: code couldn't decide; the model looks again
                problems.append(f"{where}: selector.{iss.get('key')} = '{iss['names'][0]}' could be "
                                f"{', '.join(iss['names'][1:])}: write the one the planner means, or all of them "
                                "if the planner means all")
            elif iss["kind"] == "unknown_name" and iss.get("key") == "supplier_names":
                issues.append({**iss, "kind": "new_supplier"})  # still unknown after a second look: new supplier
            else:
                issues.append(iss)
        if rule is None:
            continue
        if row.get("unclear") and doubts is not None:
            doubts.append((row, rule))         # the model saw two readings: T3 checks whether the plans differ
        if action == "replace":
            ops += [{"op": "remove", "rule_id": row["target"]}, {"op": "add", "rule": rule}]
            continue
        # Replace or add? An active rule of the same kind on overlapping products/suppliers/warehouses (any weeks):
        # the relation agent reads the planner's message and decides (relation.py). No word patterns.
        # Replace or keep both? The relation agent reads the planner's message (relation.py). Same products,
        # suppliers and warehouses: replace -> replace, unclear -> ask. A partial overlap: replace -> ask (replacing
        # would drop the old rule elsewhere); unclear or both -> add next to it, as written, the stricter binds where
        # they meet (D7; live 18:40 ex-05 "One more thing: from week 8 on, 35 days in both warehouses").
        # Rules this same message already replaces or removes are not asked about again (live x-L01 turn 6).
        handled = {t.get("target") for t in tbl.get("rows") or [] if t.get("action") in ("replace", "remove")}
        related = [r for r in active.values() if r.get("id") not in handled
                   and (_same_scope(rule, r) or _overlaps(rule, r))]
        if related and relation_fn is not None:
            asked = []
            for r in related:
                same = _same_scope(rule, r)
                d = relation_fn(text, rule["description"], r, same)
                decision = (d or {}).get("decision", "unclear")
                # "replace" counts only with its evidence: the planner's own words, found in the message
                # (live x-410: "We promised at least 5,000" contradicts "at most 3,000" but says nothing about
                # dropping it -> ask). Checking the reason against the input, not matching words.
                if decision == "replace" and not _norm((d or {}).get("because") or "") in _norm(text):
                    decision = "unclear"
                if decision == "replace" and not _norm((d or {}).get("because") or ""):
                    decision = "unclear"
                if decision == "replace" and same:
                    asked.append(("replace", r["id"]))
                elif decision == "replace" or (decision == "unclear" and same):
                    asked.append(("ask", r["id"]))
            to_ask = [rid for what, rid in asked if what == "ask"]
            to_replace = [rid for what, rid in asked if what == "replace"]
            if to_ask or len(to_replace) > 1:
                issues.append({"kind": "change_or_add", "detail": rule["description"],
                               "names": to_ask or to_replace, "rule": rule})
                continue
            if to_replace:
                ops += [{"op": "remove", "rule_id": to_replace[0]}, {"op": "add", "rule": rule}]
                continue
        ops.append({"op": "add", "rule": rule})
    # Rows the judge says are in force but no rule came from: the extraction skipped them (repairable).
    for fname, rows in (verdicts or {}).items():
        for n, v in sorted(rows.items()):
            if v["in_force"] == "yes" and (fname, n) not in used_rows and ops is not None:
                problems.append(f"{fname} row {n} is in force ('{v['because']}') but your table has no rule from it")
    if notes and not ops and not problems and not issues:
        issues.append({"kind": "no_rule", "detail": "only rows that are not in force", "names": files})
    return ops, problems, issues, understood, notes


def _pending(text: str, question_text: str, pending: dict | None, files: list[dict] | None = None,
             draft_ops: list[dict] | None = None) -> dict:
    """The pending of a question/data_gap. In a reply to our own question the original message stays the one
    to re-read, and the questions asked add up (the test script answers at most two per turn)."""
    asked = (pending or {}).get("questions_asked", 0) + 1
    original = (pending or {}).get("original_text") or text
    return {"original_text": original, "question": question_text, "options": [],
            "literal_ops": (pending or {}).get("literal_ops") or [], "missing": [],
            "draft_ops": draft_ops or [], "questions_asked": asked,
            **{k: (pending or {})[k] for k in ("rows", "translate") if (pending or {}).get(k)},
            "files": [str((f or {}).get("name")) for f in files or [] if (f or {}).get("name")]
            or (pending or {}).get("files") or []}


def _ask(text: str, issues: list[dict], pending: dict | None, active_rules: list[dict] | None = None,
         files: list[dict] | None = None, draft_ops: list[dict] | None = None) -> dict:
    q, cause = reply.question(issues, active_rules or [])
    cause.setdefault("evidence", issues[0].get("detail"))     # T8: what the question rests on (for the logs)
    pend = _pending(text, q, pending, files, draft_ops)
    first = issues[0]
    if first.get("kind") == "time_disagree" and first.get("rule"):
        pend["literal_ops"] = [{"op": "add", "rule": first["rule"]}]
    if first.get("kind") == "change_or_add" and first.get("rule"):
        # "as written" = add the new rule next to the old one; the options are both readings (buttons in the UI)
        add = [{"op": "add", "rule": first["rule"]}]
        pend["literal_ops"] = add
        pend["options"] = [{"label": f"replace {', '.join(first['names'])}",
                            "ops": [{"op": "remove", "rule_id": rid} for rid in first["names"]] + add},
                           {"label": "keep both", "ops": add}]
    return {"type": "question", "text": q, "ops": [], "cause": cause, "pending": pend}


def _proposal(ops: list[dict], understood, active_rules, notes, data: dict | None = None) -> dict:
    if data is not None:
        ops, dropped = _valid_only(ops, data)
        notes = list(notes) + dropped
        if not ops:
            q = ("I couldn't make a valid rule from this: " + " ".join(dropped) +
                 " Could you say which products it is for?")
            return {"type": "question", "text": q, "ops": [], "cause": {"kind": "ambiguous", "mention": [],
                                                                         "evidence": q}}
    return {"type": "proposal", "text": reply.proposal(ops, understood, active_rules, notes), "ops": ops}


def _same_rule(a: dict, b: dict) -> bool:
    if a.get("op") != b.get("op"):
        return False
    if a["op"] == "remove":
        return a.get("rule_id") == b.get("rule_id")
    ra, rb = a["rule"], b["rule"]
    key = lambda r: (r.get("type"), json.dumps(r.get("params"), sort_keys=True),
                     json.dumps({k: (r.get("scope") or {}).get(k) for k in ("warehouses", "weeks", "selector")},
                                sort_keys=True))
    return key(ra) == key(rb)


def _from_reply(op: dict, text: str) -> bool:
    """The rule's quote is in the planner's reply (not only in their original message)."""
    quote = ((op.get("rule") or {}).get("source") or {}).get("quote") or ""
    norm = lambda t: " ".join(t.lower().split())
    return bool(quote) and norm(quote)[:60] in norm(text)


def _same_kind_numbers(a: dict, b: dict) -> bool:
    return (a.get("op") == b.get("op") == "add" and a["rule"].get("type") == b["rule"].get("type")
            and json.dumps(a["rule"].get("params"), sort_keys=True) == json.dumps(b["rule"].get("params"), sort_keys=True))


def _reresolved(ops: list[dict], data: dict) -> list[dict]:
    """Added rules re-resolved from their selector on (changed) data: after "Mekoralis is in Vietnam" the
    Vietnam rule covers Mekoralis's products too. Rules without a selector stay as they are."""
    out = []
    for op in ops:
        sel = (op.get("rule") or {}).get("scope", {}).get("selector") if op["op"] == "add" else None
        if sel:
            try:
                ids, problems = rules.resolve_selector(sel, data)
                new_ids = {k: v for k, v in ids.items() if k in ("products", "suppliers", "warehouses")}
                if not problems and new_ids.get("products") != []:      # never re-resolve to "no product"
                    rule = {**op["rule"], "scope": {**op["rule"]["scope"], **new_ids}}
                    rule["description"] = rules.describe(rule)
                    rule["label"] = rules.label_of({k: v for k, v in rule.items() if k != "label"})
                    op = {"op": "add", "rule": rule}
            except Exception:           # keep the rule as it was (live 15:01: a crash here lost the turn)
                pass
        out.append(op)
    return out


def _valid_only(ops: list[dict], data: dict) -> tuple[list[dict], list[str]]:
    """Last guard before a proposal: a rule that doesn't validate (e.g. a kept rule that selects no product) is
    left out and named, instead of sending a proposal the service has to reject (a decline costs the turn)."""
    keep, notes = [], []
    for op in ops:
        if op["op"] == "add":
            try:
                bad = rules.validate_rule(op["rule"], data)
            except Exception as error:
                bad = [type(error).__name__]
            if bad:
                quote = ((op["rule"].get("source") or {}).get("quote") or op["rule"].get("description") or "")
                notes.append(f"I left out '{quote}': {bad[0]}.")
                continue
        keep.append(op)
    return keep, notes


def _parse(text, files, active_rules, db_path, pending, history, call, started) -> dict:
    def left() -> float:
        return PARSE_BUDGET_S - (time.monotonic() - started)

    data = _data(db_path, active_rules)
    if pending:
        drafts = pending.get("draft_ops") or []
        # (1) "Apply the rule exactly as I wrote it." -> the literal reading, no model call, never ask again.
    texts, unreadable = read_files(files)
    if unreadable:      # never guess what a file says: ask about it by name (no model call needed)
        bad = unreadable[0]
        return _ask(text, [{"kind": "unreadable_file", "detail": bad["reason"], "names": [bad["name"]]}],
                    pending, active_rules, files)
    sources = {"message": text, **texts}
    if pending and pending.get("original_text") and pending["original_text"] != text:
        sources = {"message": text, "original message": pending["original_text"], **texts}
    name_text = " ".join(list(sources.values()) + [(pending or {}).get("question") or ""])
    deadline = started + PARSE_BUDGET_S - 10     # the near-match quote search stops trying after this
    # The extraction and the row judge for tables run in parallel (the judge is a small task on the smaller model).
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        judge = pool.submit(judge_tables, text, sources, min(MODEL_CAP_S, left() - 5), call) \
            if any(is_table(n, t) for n, t in sources.items() if n != "message") else None
        tbl = extract(text, sources, active_rules, min(MODEL_CAP_S, left() - 5), call=call, pending=pending,
                      history=history)
        try:
            verdicts = judge.result() if judge else {}
        except Exception:               # the judge failed: one retry, then rows of that table are asked about
            try:
                verdicts = judge_tables(text, sources, min(MODEL_CAP_S, left() - 5), call) if judge else {}
            except Exception:
                verdicts = {}

    if pending:
        tbl = _fill_from_gap(tbl, pending, data)
    intent = tbl.get("intent")
    if intent == "withdraw":
        return {"type": "decline", "text": "Understood, nothing changes: no rule was added.", "ops": [],
                "cause": {"kind": "withdrawn", "mention": []}}
    if intent == "undo":
        return _undo(text, tbl.get("back_to"), history, active_rules, pending)
    drafts, kind = [], "none"
    if pending:                         # a reply to our own question (CONTRACT §3 follow-up order)
        drafts = pending.get("draft_ops") or []
        kind = (tbl.get("reply") or {}).get("kind") or "none"
        options = pending.get("options") or []
        pick = (tbl.get("reply") or {}).get("option")
        if kind == "as_written" and (pending.get("literal_ops") or drafts):
            return _proposal(drafts + (pending.get("literal_ops") or []), [], active_rules, [])
        if kind == "option" and isinstance(pick, int) and 1 <= pick <= len(options):
            return _proposal(drafts + options[pick - 1]["ops"], [], active_rules, [])
        if kind == "unrelated":         # (5) drop pending, read it as a new message
            return _parse(text, files, active_rules, db_path, None, history, call, started)

    doubts: list = []
    times = _time_readings(tbl, text, left, call, sources)
    group_cache: dict = {}

    def group_fn(said, of, current):
        """The group agent's members, once per group and data version; None if it can't be used."""
        key = (said.lower(), of, tuple(sorted((i, str(v.get("country")), str(v.get("category")))
                                              for t in ("suppliers", "products") for i, v in current[t].items())))
        if key not in group_cache:
            try:
                group_cache[key] = judge_group(said, of, current, min(MODEL_CAP_S, left() - 10), call=call) \
                    if left() > REPAIR_MIN_S else None
            except Exception:
                group_cache[key] = None
        return group_cache[key]

    relation_cache: dict = {}

    def relation_fn(message, new_description, old, same_scope=True):
        """The relation agent's decision (cached per pair); None when it can't be used (then unclear)."""
        key = (new_description, old.get("id"))
        if key not in relation_cache:
            try:
                relation_cache[key] = relation(message, new_description, old, min(MODEL_CAP_S, left() - 10),
                                               call=call, same_scope=same_scope) if left() > REPAIR_MIN_S else None
            except Exception:
                relation_cache[key] = None
        return relation_cache[key]

    number_cache: dict = {}

    def number_fn(quote):
        """The numbers a second reading finds in the quote (numbers in words); empty if it can't be used."""
        if quote not in number_cache:
            try:
                number_cache[quote] = set(stated_numbers(quote, min(MODEL_CAP_S, left() - 10), call=call)) \
                    if left() > REPAIR_MIN_S else set()
            except Exception:
                number_cache[quote] = set()
        return number_cache[quote]

    def evaluate(t, first=False, on=None):
        doubts.clear()
        return _evaluate(t, sources, text, on or data, active_rules, deadline, verdicts, name_text, doubts, first,
                         times, group_fn, relation_fn, number_fn)

    ops, problems, issues, understood, notes = evaluate(tbl, first=left() > REPAIR_MIN_S + 10)
    if problems and left() > REPAIR_MIN_S:
        try:
            tbl2 = repair(tbl, problems, text, sources, active_rules, min(MODEL_CAP_S, left() - 5), call=call,
                          pending=pending)
            ops, problems, issues, understood, notes = evaluate(tbl2)
        except llm.LLMError:
            pass                        # keep the first reading's result: a question naming the problem

    if pending and not issues and not problems:
        # (3)/(4) The rule we asked about is kept exactly like the rules kept aside (re-resolved on the changed
        # data, dropped only if the reply restates or replaces it), whatever else the reply says. Live 14:46: a
        # reply giving the value AND restating the other rule lost the rule we had asked about.
        # Fix 3 (exam x-407): the rule we asked about stays only when the reply gives a missing value; when the
        # planner changes the rule ("Then make sure ... in Munich"), their new rule replaces the old reading.
        gave_value = any(op["op"] == "add" and op["rule"]["type"] == "data_change" for op in ops)
        if gave_value:
            drafts = drafts + [op for op in pending.get("literal_ops") or [] if op not in drafts]
        # Fix D. Drafts were checked last turn: they stay as they are (re-resolved on changed data). A rule the
        # model re-read from the ORIGINAL message that matches a draft (same type and numbers) is a copy: dropped.
        # A rule the REPLY states that covers a draft's products replaces that draft ("make the others 25 days").
        changed_data = rules.apply_rule_changes(data, [op["rule"] for op in ops
                                                       if op["op"] == "add" and op["rule"]["type"] == "data_change"])
        drafts = _reresolved(drafts, changed_data)
        ops = [op for op in ops if not (op["op"] == "add" and not _from_reply(op, text)
                                         and any(_same_kind_numbers(op, d) for d in drafts))]
        drafts = [d for d in drafts if not any(_same_rule(d, op) or (op["op"] == "add" and _from_reply(op, text)
                                                                       and d["op"] == "add"
                                                                       and _overlaps(op["rule"], d["rule"]))
                                               for op in ops)]
        ops = drafts + ops
        if pending.get("rows"):         # rules held back by a data gap (a group member): read them again now
            held_ops, held_problems, held_issues, _, _ = evaluate({"intent": "rules", "rows": pending["rows"],
                                                                   "targets": []}, on=changed_data)
            if not held_problems and not held_issues:
                ops = ops + [op for op in held_ops if not any(_same_rule(op, o) for o in ops)]
            else:
                notes = notes + ["I couldn't finish the rule held back by the missing value yet: "
                                 + "; ".join(r.get("quote", "") for r in pending["rows"])]
        if pending.get("translate"):    # a rule we could only express once a data fact is known: express it now
            found = _translated(pending.get("original_text") or text, pending["translate"], sources, changed_data,
                                active_rules, deadline, verdicts, name_text, left, call)
            ops = ops + (found.get("ops") or [])
            if not found.get("ops"):
                notes = notes + ["I couldn't express this rule yet: " + "; ".join(pending["translate"])]
        ops = sorted(ops, key=lambda op: not (op["op"] == "add" and op["rule"]["type"] == "data_change"))
        # A kept rule that still can't be finished on the corrected data (its old reading only made sense with the
        # gap): read the ORIGINAL message again, with the reply's data changes as if approved (live 18:50, ex-11
        # reword 3: "all other products" selected nothing). Rules the reply restated are not added twice.
        changes = [op for op in ops if op["op"] == "add" and op["rule"]["type"] == "data_change"]
        broken = [op for op in ops if op["op"] == "add" and op["rule"]["type"] != "data_change"
                  and _invalid(op["rule"], changed_data)]
        if changes and broken and pending.get("original_text") and left() > REPAIR_MIN_S + 10:
            temp = [{**op["rule"], "id": f"D{i + 1}"} for i, op in enumerate(changes)]
            again = _parse(pending["original_text"], files, active_rules + temp, db_path, None, history, call,
                           started)
            if again.get("type") == "proposal":
                fresh = [op for op in again["ops"] if op["op"] == "add" and op["rule"]["type"] != "data_change"]
                kept = [op for op in ops if op not in broken]
                fresh = [op for op in fresh if not any(_same_kind_numbers(op, k) for k in kept)]
                ops = kept + fresh
    elif pending and (pending.get("questions_asked") or 0) >= 2 and (pending.get("literal_ops") or drafts):
        # The planner answers at most two questions per turn: never a third one, take the literal reading.
        return _proposal(drafts + (pending.get("literal_ops") or []), understood, active_rules, notes)

    translated_here = False
    # Translator (step 2): a rule that fits no type directly gets one try with the existing building blocks.
    unsupported = [i for i in issues if i["kind"] == "unsupported" and i.get("quote")]
    if unsupported and not problems and left() > REPAIR_MIN_S:
        data_now = rules.apply_rule_changes(data, [op["rule"] for op in ops if op["op"] == "add"
                                                   and op["rule"]["type"] == "data_change"])
        found = _translated(text, [i["quote"] for i in unsupported], sources, data_now, active_rules, deadline,
                            verdicts, name_text, left, call)
        translated_here = True
        if found.get("gaps"):
            g_text, cause, missing = gap_answer(found["gaps"])
            keep = drafts + ops
            return {"type": "data_gap", "text": g_text, "ops": [], "cause": cause,
                    "pending": {**_pending(text, g_text, pending, files, keep), "missing": missing,
                                "translate": [i["quote"] for i in unsupported]}}
        if found.get("ops") is not None:
            ops = ops + found["ops"]
            if pending:                 # a reply turn: the rules kept aside go with it (the reply branch was skipped)
                ops = [d for d in drafts if not any(_same_rule(d, o) for o in ops)] + ops
            issues = [i for i in issues if i not in unsupported] + found["issues"]
            problems = problems + found["problems"]
            understood = understood + found["understood"]
            notes = notes + found["notes"]
        elif found.get("cannot"):
            for i in unsupported:
                i["detail"] = f"{i['detail']} ({found['cannot']})"
    if issues and all(i["kind"] == "unsupported" for i in issues) and not problems and not ops:
        d, cause = reply.decline(issues)
        return {"type": "decline", "text": d, "ops": [], "cause": cause}
    # Fix A: a sentence that fits no rule type next to clear rules ("cover the rest from other suppliers") does
    # not hold the clear rules back: propose them and say which words gave no rule.
    if issues and all(i["kind"] == "unsupported" for i in issues) and ops:
        notes = notes + [f"I made no rule from {i['detail'].split(' fits')[0]}: it fits none of the rule types."
                         for i in issues]
        issues = []
    # A batch: ask only about the unclear part, keep the clear rules for the proposal that answers the question.
    keep = drafts + ops
    group_gaps = [i for i in issues if i["kind"] == "group_gap"]
    if group_gaps:      # a group member can't be decided because a data value is missing: data_gap, never guess
        g_text, cause, missing = gap_answer([it for g in group_gaps for it in g["items"]])
        return {"type": "data_gap", "text": g_text, "ops": [], "cause": cause,
                "pending": {**_pending(text, g_text, pending, files, keep), "missing": missing,
                            "rows": [g["row"] for g in group_gaps]}}
    new = [i for i in issues if i["kind"] == "new_supplier"]
    if new:     # A3 -> T1: a supplier the data doesn't have: ask for what we'd need to plan with it
        g_text, cause, missing = gap_answer([new_supplier_gap(new[0]["names"][0])])
        return {"type": "data_gap", "text": g_text, "ops": [], "cause": cause,
                "pending": {**_pending(text, g_text, pending, files, keep), "missing": missing}}
    if issues:
        return _ask(text, [i for i in issues if i["kind"] != "unsupported"] or issues, pending, active_rules, files,
                    keep)
    if problems:
        return _ask(text, [{"kind": "ungrounded", "detail": problems[0], "names": []}], pending, files=files,
                    draft_ops=keep)
    found = _document_values(text, ops, data, pending, files, left, call, notes)
    if found is not None:
        if found.get("ask"):
            return found["ask"]
        ops, notes = found["ops"], found["notes"]
    careful = _careful(text, ops, active_rules, data, doubts, db_path, pending, files, left, call)
    if careful is not None:
        return careful
    removed = {op["rule_id"] for op in ops if op["op"] == "remove"}
    staying = [r for r in active_rules if r.get("id") not in removed]
    now = rules.apply_rule_changes(data, [op["rule"] for op in ops if op["op"] == "add"
                                          and op["rule"]["type"] == "data_change"])
    return _proposal(ops, understood, active_rules, notes + binding_notes(ops, staying), now)


def _careful(text, ops, active_rules, data, doubts, db_path, pending, files, left, call) -> dict | None:
    """The checks between a clear reading and a proposal (slice 3), in the order of what a wrong plan would cost:
    a value the rule needs is missing (data_gap), a limit no plan can meet (decline, or ask with the lead-time
    map), a contradiction with an active rule (question), two readings that give different plans (question).
    Each answer names its cause and keeps what is needed to finish the turn in `pending`."""
    adds = [op["rule"] for op in ops if op["op"] == "add"]
    changes = [r for r in adds if r["type"] == "data_change"]
    now = rules.apply_rule_changes(data, changes) if changes else data
    asked = (pending or {}).get("questions_asked", 0)

    def held(kind, answer_text, cause, extra):
        # literal_ops = the reading as written WITHOUT the rules kept in draft_ops (an answer adds those once).
        drafts = extra.get("draft_ops") or []
        extra = {**extra, "literal_ops": [op for op in extra.get("literal_ops", ops) if op not in drafts]}
        cause.setdefault("evidence", answer_text)
        return {"type": kind, "text": answer_text, "ops": [], "cause": cause,
                "pending": {**_pending(text, answer_text, pending, files), **extra}}

    # T1: data gaps. Never guess a value the rule depends on (KIT_README); the clear rules wait in draft_ops.
    gaps = known_gaps(now, db_path)
    for r in adds:
        if r["type"] == "data_change":
            continue
        items = gaps_for(r, now, gaps)
        if items:
            g_text, cause, missing = gap_answer(items)
            drafts = [op for op in ops if not (op["op"] == "add" and op["rule"] is r)]
            return held("data_gap", g_text, cause, {"missing": missing, "draft_ops": drafts})

    # T5: limits no plan can meet. Lost sales first: the lead-time map shows from when the limit can hold.
    for r in adds:
        if r["type"] == "lost_sales_max":
            found = lost_sales_answer(r, now)
            if found:
                others = [op for op in ops if not (op["op"] == "add" and op["rule"] is r)]
                if asked >= 2:          # no third question: take the first option (each product's first week)
                    opts = found[2].get("options") or [{"ops": [{"op": "add", "rule": r}]}]
                    return _proposal(others + opts[0]["ops"], [], active_rules, [])
                q_text, cause, extra = found
                return held("question", q_text, cause, {**extra, "draft_ops": others})
    removed = {op["rule_id"] for op in ops if op["op"] == "remove"}
    found = impossible_answer([r for r in adds if r["type"] != "data_change"],
                              [r for r in active_rules if r.get("id") not in removed], now)
    if found:
        d_text, cause = found
        return {"type": "decline", "text": d_text, "ops": [], "cause": cause}

    # T4: contradictions with active rules (same-type stricter/looser is not one: binding_notes).
    if asked < 2:
        found = conflict_answer(ops, active_rules, now)
        if found:
            c_text, cause, extra = found
            return held("question", c_text, cause, extra)

    # T3: the model saw two readings: ask only if they give different plans (DECISIONS 04:05).
    if asked < 2 and doubts and left() > REPAIR_MIN_S:
        for row, rule in doubts:
            try:
                ra, rb = two_readings(text, row, active_rules, min(MODEL_CAP_S, left() - 10), call=call)
            except llm.LLMError:
                continue                # can't get both readings: propose the literal one (1-in-3 principle)
            a, _, _ = row_to_rule(ra, now, text)
            b, _, _ = row_to_rule(rb, now, text)
            if a is None or b is None or same_plan(a, b, now):
                continue
            q_text, cause, extra = ambiguity_answer(text, a, b, now)
            others = [op for op in ops if not (op["op"] == "add" and op["rule"] is rule)]
            for opt in extra.get("options", []):
                opt["ops"] = others + opt["ops"]
            extra["literal_ops"] = ops
            return held("question", q_text, cause, extra)
    return None


def parse(text: str, files: list[dict], active_rules: list[dict], db_path: str,
          pending: dict | None = None, history: list[dict] | None = None, *, _call=None) -> dict:
    """Return a ParseResult: {"type", "text", "ops", "cause", "pending"} (CONTRACT.md section 3).

    files:        [{"name": "policy.pdf", "content": b"..."}]  (the service decodes the base64)
    active_rules: the active rules with ids, in the order they were activated
    db_path:      path of the ORIGINAL db.sqlite; data_change rules are applied with rules.apply_rule_changes()
    pending:      the `pending` of our previous answer if it was a question or data_gap, else None
    history:      the approved proposals so far, oldest first (CONTRACT.md v0.4; for "undo the last change")
    _call:        tests only: a fake for service/llm.chat_json
    The text of a question, data_gap or decline names the cause (product, supplier, rule or value).
    """
    started = time.monotonic()
    try:
        return _parse(text, files or [], active_rules or [], db_path, pending, history or [],
                      _call or llm.chat_json, started)
    except llm.LLMError as error:
        out = llm.fallback_answer(text, str(error))
    except Exception as error:  # never crash a call: a question costs at most this rule
        traceback.print_exc()
        out = _ask(text, [{"kind": "error", "detail": f"an internal error ({type(error).__name__})", "names": []}],
                   pending)
    if pending:     # keep what the open question needs: "as I wrote it" next turn still has the rule
        out["pending"] = {**_pending(text, out["text"], pending, files, pending.get("draft_ops")),
                          "options": pending.get("options") or [], "missing": pending.get("missing") or []}
    return out
