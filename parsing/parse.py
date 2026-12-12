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

import os
import re
import time
import traceback

from . import reply
from .deps import llm, rules
from .extract import extract, repair
from .files import read_files
from .rowcheck import is_table, judge_tables
from .ground import find_quote, number_problems, ungrounded_scope
from .resolve import row_to_rule

ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")

PARSE_BUDGET_S = 100.0   # the service cuts parse() at 110 s
MODEL_CAP_S = 90.0       # service/llm.py's own hard deadline per call
REPAIR_MIN_S = 20.0      # no repair round with less time left than this

_DATA_CACHE: dict = {}
# Words that mean an ACTIVE rule changes (only checked when rules are active and no question of ours is open).
_CHANGE_WORDS = re.compile(r"\b(instead|replace[sd]?|replacing|no longer|undo|remove|delete|cancel|scrap|drop|"
                           r"change|changes|changed|update|revise|correct(?:ion)?|not in weeks?)\b", re.I)


def _data(db_path: str, active_rules: list[dict]) -> dict:
    """The data with the active data changes applied. The file is read once per (path, mtime) (DECISIONS 01:20)."""
    key = (db_path, os.path.getmtime(db_path))
    if key not in _DATA_CACHE:
        _DATA_CACHE.clear()
        _DATA_CACHE[key] = rules.load_data(db_path)
    changes = [r for r in active_rules if r.get("type") == "data_change"]
    return rules.apply_rule_changes(_DATA_CACHE[key], changes) if changes else _DATA_CACHE[key]


# A table row whose status says it is not in force (slice 2, ex-17 style lists). Only checked for rows of a CSV/TSV
# file, and only when the planner's own message does not use the same word ("apply the drafts too").
_NOT_IN_FORCE = re.compile(r"\b(draft|drafts|cancell?ed|canceled|rejected|withdrawn|obsolete|inactive|on hold|"
                           r"pending|proposed|not approved|do not use|don't use|superseded|expired|deleted)\b", re.I)


def _row_line(match: dict, sources: dict[str, str]) -> str | None:
    """The table line ("row N: ...") a quote sits in, when it comes from a CSV/TSV file; else None."""
    name = match["source"]
    if not re.search(r"\.(csv|tsv)$", name, re.I):
        return None
    src = sources[name]
    start = src.rfind("\n", 0, match["start"]) + 1
    end = src.find("\n", match["end"])
    return src[start:end if end >= 0 else len(src)]


def _not_in_force(match: dict, sources: dict[str, str], message: str) -> str | None:
    """The status word that keeps a table row out of the plan ("draft", "cancelled"), or None."""
    line = _row_line(match, sources)
    hit = _NOT_IN_FORCE.search(line or "")
    if not hit or _asks_to_include(hit.group(1), message):
        return None
    return hit.group(1).lower()


_INCLUDE = r"(apply|include|including|use|add|take|also|too|as well|even|all)"
_EXCLUDE = r"(ignore|skip|exclude|excluding|without|except|leave out|not|n't|no|only|never|drop)"


def _asks_to_include(word: str, message: str) -> bool:
    """True only when the planner asks for those rows ("apply the drafts too", "include pending entries").
    Naming them to leave them out ("ignore the drafts", "only the approved entries, not the drafts") keeps the
    filter on: a draft minimum in the plan is a wrong plan (-0.5)."""
    stem = re.escape(word.lower().rstrip("s"))
    for sentence in re.split(r"(?<=[.!?;])\s+", message.lower()):
        m = re.search(rf"\b{stem}\w*", sentence)
        if not m:
            continue
        before = sentence[max(0, m.start() - 60):m.start()]
        after = sentence[m.end():m.end() + 20]
        if re.search(rf"\b{_EXCLUDE}\b", before) or re.search(r"\b(only|approved)\b", sentence) and not \
                re.search(r"\b(too|as well|also|including|include)\b", sentence):
            continue
        if re.search(rf"\b{_INCLUDE}\b", before) or re.search(r"\b(too|as well)\b", after):
            return True
    return False


def _where(i: int, row: dict) -> str:
    """How a repair message points at one cell of the table: the row number, its action and type, its quote."""
    return f"row {i + 1} ({row.get('action', 'add')} {row.get('type')}, quote '{row.get('quote') or ''}')"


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
              deadline: float | None = None, verdicts: dict | None = None):
    """Check every row. Returns (ops, problems the model could fix, issues for the planner, understood names,
    notes for the proposal text).
    Each problem names its row and field (e.g. "row 2 (add stock_min, quote '...'): params.days = 45: ...")
    so the repair changes that cell, not another 45 elsewhere in the table."""
    files = [n for n in sources if n != "message"]
    if tbl.get("intent") == "not_a_rule" or not tbl.get("rows"):
        return [], [], [{"kind": "no_rule", "detail": "no rule found", "names": files}], [], []
    active = {r.get("id"): r for r in active_rules}
    ops, problems, issues, understood, notes = [], [], [], [], []
    used_rows: set = set()
    for i, row in enumerate(tbl["rows"]):
        where = _where(i, row)
        quote = row.get("quote") or ""
        action = row.get("action") or "add"
        if action in ("replace", "remove"):
            target = row.get("target")
            if target not in active:
                issues.append({"kind": "which_rule", "detail": f"which active rule '{quote}' means",
                               "names": [r for r in active]})
                continue
        match = find_quote(quote, sources, deadline=deadline)
        if match is None:
            problems.append(f"{where}: quote: this text is not in the message" + (" or the files" if files else ""))
            continue
        row = {**row, "source": match["source"]}     # where the quote really is, not where the model says it is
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
            elif match["source"] not in (verdicts or {}):   # the judge failed for this file: old word filter
                status = _not_in_force(match, sources, text)
                if status:
                    notes.append(f"I left out {line.split(':', 1)[0]} of {match['source']} because it is marked "
                                 f"'{status}'.")
                    continue
        if action == "remove":
            ops.append({"op": "remove", "rule_id": row["target"]})
            continue
        if row.get("type") == "unsupported":
            issues.append({"kind": "unsupported", "detail": f"'{quote}' fits no rule type", "names": []})
            continue
        problems += [f"{where}: {path} = {value}: this number is not in the quote" for path, value in
                     number_problems(row, quote)]
        problems += [f"{where}: {p}" for p in ungrounded_scope(row, sources)]
        rule, row_issues, names = row_to_rule(row, data, text)
        understood += names
        for iss in row_issues:
            (problems.append(f"{where}: {iss['detail']}") if iss["kind"] == "invalid" else issues.append(iss))
        if rule is None:
            continue
        if action == "replace":
            ops += [{"op": "remove", "rule_id": row["target"]}, {"op": "add", "rule": rule}]
            continue
        # The model says "add", but the planner talks about changing and an active rule of the same kind
        # covers the same products: ask which, rather than add a rule next to the old one (-0.5 if wrong).
        clash = [rid for rid, r in active.items() if _overlaps(rule, r)]
        if clash and _CHANGE_WORDS.search(text):
            issues.append({"kind": "change_or_add", "detail": rule["description"], "names": clash})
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


def _pending(text: str, question_text: str, pending: dict | None, files: list[dict] | None = None) -> dict:
    asked = (pending or {}).get("questions_asked", 0) + 1
    return {"original_text": text, "question": question_text, "options": [], "literal_ops": [], "missing": [],
            "draft_ops": [], "questions_asked": asked,
            "files": [str((f or {}).get("name")) for f in files or [] if (f or {}).get("name")]}


def _ask(text: str, issues: list[dict], pending: dict | None, active_rules: list[dict] | None = None,
         files: list[dict] | None = None) -> dict:
    q, cause = reply.question(issues, active_rules or [])
    return {"type": "question", "text": q, "ops": [], "cause": cause, "pending": _pending(text, q, pending, files)}


def _parse(text, files, active_rules, db_path, pending, history, call, started) -> dict:
    def left() -> float:
        return PARSE_BUDGET_S - (time.monotonic() - started)

    data = _data(db_path, active_rules)
    texts, unreadable = read_files(files)
    if unreadable:      # never guess what a file says: ask about it by name (no model call needed)
        bad = unreadable[0]
        return _ask(text, [{"kind": "unreadable_file", "detail": bad["reason"], "names": [bad["name"]]}],
                    pending, active_rules, files)
    sources = {"message": text, **texts}
    deadline = started + PARSE_BUDGET_S - 10     # the near-match quote search stops trying after this
    # The extraction and the row judge for tables run in parallel (the judge is a small task on the smaller model).
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        judge = pool.submit(judge_tables, text, sources, min(MODEL_CAP_S, left() - 5), call) \
            if any(is_table(n, t) for n, t in sources.items() if n != "message") else None
        tbl = extract(text, sources, active_rules, min(MODEL_CAP_S, left() - 5), call=call)
        try:
            verdicts = judge.result() if judge else {}
        except Exception:               # never let the judge break the message: old filter instead
            verdicts = {}

    intent = tbl.get("intent")
    if intent == "withdraw":
        return {"type": "decline", "text": "Understood, nothing changes: no rule was added.", "ops": [],
                "cause": {"kind": "withdrawn", "mention": []}}
    if intent == "undo":
        if history:
            ops = rules.invert_ops(history[-1])
            return {"type": "proposal", "text": "I will undo the last approved change: " + "; ".join(
                f"remove {op['rule_id']}" if op["op"] == "remove" else f"restore {op['rule'].get('id')} "
                f"({op['rule'].get('description')})" for op in ops) + ". Approve to activate.", "ops": ops}
        return _ask(text, [{"kind": "no_rule", "detail": "nothing to undo", "names": []}], pending, active_rules)
    if intent == "answer" and pending:          # answers to our own questions: slice 3
        return _ask(text, [{"kind": "change_rule", "detail": "answer", "names": []}], pending, active_rules)

    ops, problems, issues, understood, notes = _evaluate(tbl, sources, text, data, active_rules, deadline, verdicts)
    if problems and left() > REPAIR_MIN_S:
        try:
            tbl2 = repair(tbl, problems, text, sources, active_rules, min(MODEL_CAP_S, left() - 5), call=call)
            ops, problems, issues, understood, notes = _evaluate(tbl2, sources, text, data, active_rules, deadline, verdicts)
        except llm.LLMError:
            pass                        # keep the first reading's result: a question naming the problem

    if issues and all(i["kind"] == "unsupported" for i in issues) and not problems and not ops:
        d, cause = reply.decline(issues)
        return {"type": "decline", "text": d, "ops": [], "cause": cause}
    if issues:
        return _ask(text, [i for i in issues if i["kind"] != "unsupported"] or issues, pending, active_rules, files)
    if problems:
        return _ask(text, [{"kind": "ungrounded", "detail": problems[0], "names": []}], pending, files=files)
    return {"type": "proposal", "text": reply.proposal(ops, understood, active_rules, notes), "ops": ops}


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
        return llm.fallback_answer(text, str(error))
    except Exception as error:  # never crash a call: a question costs at most this rule
        traceback.print_exc()
        return _ask(text, [{"kind": "error", "detail": f"an internal error ({type(error).__name__})", "names": []}],
                    pending)
