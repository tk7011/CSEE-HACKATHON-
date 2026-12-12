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
from .ground import find_quote, missing_numbers, ungrounded_scope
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


def _evaluate(tbl: dict, sources: dict[str, str], text: str, data: dict):
    """Check every row: (rules, problems the model could fix, issues for the planner, understood names)."""
    if tbl.get("intent") == "not_a_rule" or not tbl.get("rows"):
        return [], [], [{"kind": "no_rule", "detail": "no rule found", "names": []}], []
    found, problems, issues, understood = [], [], [], []
    for row in tbl["rows"]:
        quote = row.get("quote") or ""
        if row.get("type") == "unsupported":
            issues.append({"kind": "unsupported", "detail": f"'{quote}' fits no rule type", "names": []})
            continue
        if find_quote(quote, sources) is None:
            problems.append(f"the quote '{quote}' is not in the message")
            continue
        for n in missing_numbers(row, quote):
            problems.append(f"the number {n} is not in your quote '{quote}'")
        problems += ungrounded_scope(row, sources)
        rule, row_issues, names = row_to_rule(row, data, text)
        understood += names
        for i in row_issues:
            (problems.append(f"{i['detail']} (in '{quote}')") if i["kind"] == "invalid" else issues.append(i))
        if rule is not None:
            found.append(rule)          # row_to_rule already ran rules.validate_rule
    return found, problems, issues, understood


def _pending(text: str, question_text: str, pending: dict | None) -> dict:
    asked = (pending or {}).get("questions_asked", 0) + 1
    return {"original_text": text, "question": question_text, "options": [], "literal_ops": [], "missing": [],
            "draft_ops": [], "questions_asked": asked, "files": []}


def _ask(text: str, issues: list[dict], pending: dict | None, active_rules: list[dict] | None = None) -> dict:
    q, cause = reply.question(issues, active_rules or [])
    return {"type": "question", "text": q, "ops": [], "cause": cause, "pending": _pending(text, q, pending)}


def _parse(text, files, active_rules, db_path, pending, history, call, started) -> dict:
    def left() -> float:
        return PARSE_BUDGET_S - (time.monotonic() - started)

    data = _data(db_path, active_rules)
    sources = {"message": text}
    tbl = extract(text, sources, active_rules, min(MODEL_CAP_S, left() - 5), call=call)

    # Slice 1 only adds rules. Changing or removing active rules (slice 4) and answers to our own questions
    # (slice 3) must never become an add-only proposal: the old rule would stay active and bind (-0.5).
    intent = tbl.get("intent")
    if intent in ("new_rules", "answer") and active_rules and _CHANGE_WORDS.search(text) and not pending:
        intent = "replace"              # the model called it new, but the planner talks about changing a rule
    if intent == "withdraw":
        return {"type": "decline", "text": "Understood, nothing changes: no rule was added.", "ops": [],
                "cause": {"kind": "withdrawn", "mention": []}}
    if intent in ("remove", "replace", "undo") or (intent == "answer" and pending):
        return _ask(text, [{"kind": "change_rule", "detail": intent,
                            "names": [r for r in tbl.get("targets") or []]}], pending, active_rules)

    found, problems, issues, understood = _evaluate(tbl, sources, text, data)
    if problems and left() > REPAIR_MIN_S:
        try:
            tbl2 = repair(tbl, problems, text, sources, active_rules, min(MODEL_CAP_S, left() - 5), call=call)
            found, problems, issues, understood = _evaluate(tbl2, sources, text, data)
        except llm.LLMError:
            pass                        # keep the first reading's result: a question naming the problem

    if issues and all(i["kind"] == "unsupported" for i in issues) and not problems and not found:
        d, cause = reply.decline(issues)
        return {"type": "decline", "text": d, "ops": [], "cause": cause}
    if issues:
        return _ask(text, [i for i in issues if i["kind"] != "unsupported"] or issues, pending)
    if problems:
        return _ask(text, [{"kind": "ungrounded", "detail": problems[0], "names": []}], pending)
    return {"type": "proposal", "text": reply.proposal(found, understood),
            "ops": [{"op": "add", "rule": r} for r in found]}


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
