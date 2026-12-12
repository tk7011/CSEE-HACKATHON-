"""Which weeks does each rule's time phrase mean? A second, independent reading (Taha, 2026-12-12 16:55:
"an agent that understands time, not words that we match").

The main reading writes time as fields ("from week 8" -> after/from_week, "February" -> months, dates -> from/to
date) and code counts the weeks. This agent reads each rule's words again, with the plan's calendar written out by
code, and answers the week list directly. Code then compares the two readings:
    same weeks        -> accepted
    different weeks   -> one repair round that shows the model both lists and the agent's reason
    still different   -> a question naming both week lists (the planner decides)
No word patterns anywhere: two independent readings that agree are the evidence.

One call per message for all rows (the smaller model: the first fallback in service/llm.py MODELS, so no model is
named here). If the call fails, the main reading stands alone.
"""

from __future__ import annotations

import json
from datetime import timedelta

from .deps import llm, rules

WEEKS_SCHEMA = {
    "name": "rule_weeks",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["rows"],
        "properties": {"rows": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["row", "weeks", "why"],
            "properties": {
                "row": {"type": "integer"},
                "weeks": {"type": ["array", "null"], "items": {"type": "integer"}},
                "why": {"type": "string"},
            }}}},
    },
}

_MONTHS = {1: "January", 2: "February", 3: "March"}


def calendar_text() -> str:
    """The plan's calendar, written by code from rules.py (the README's definitions, KIT_README lines 166-167)."""
    lines = []
    for w in range(1, 14):
        start = rules.PLANNING_START + timedelta(days=7 * (w - 1))
        end = start + timedelta(days=6)
        month = next(_MONTHS[m] for m, ws in rules.MONTH_WEEKS.items() if w in ws)
        lines.append(f"week {w}: Monday {start:%d %B %Y} to Sunday {end:%d %B %Y} (counts as {month})")
    return "\n".join(lines)


SYSTEM = """You read the TIME in a supply planner's rules. The plan has weeks 1 to 13 of 2027, Monday to Sunday:
{calendar}
Definitions (from the planner's handbook): a week belongs to the month of its Monday (January = weeks 1-4,
February = weeks 5-8, March = weeks 9-13); "this quarter" = weeks 1-13. A period given as dates covers every week
it touches, even partly (a closure on Wednesday blocks that week).

For each numbered rule below, answer the weeks its time words NAME, as a full list of week numbers:
- "in weeks 4 to 6" -> [4,5,6]; "from week 8 on" -> [8,...,13]; "before week 5" -> [1,2,3,4];
  "the first 3 weeks" -> [1,2,3]; "in February" -> [5,6,7,8]; "odd weeks" -> [1,3,5,7,9,11,13];
  "every other week starting in week 2" -> [2,4,...,12]; "15 to 26 February" -> the weeks those days touch.
- For "only in X" / "only every other week" answer the weeks named (where it IS allowed), not the others.
- Exceptions that depend on stock or another condition ("unless stock is below 7 days, an even-week order is
  fine") are not time: ignore them and answer the weeks the rule itself names.
- No time words at all, or the whole plan ("always", "this quarter") -> null.
- "From now on", "going forward", "from today", "no more ..." mean the WHOLE plan (null): the plan is being made
  now; the date a letter, note or email was written does not shift it. Only an explicit date or week
  ("from 15 February", "from week 5") starts later.
- why: one short sentence ("from week 8 on = weeks 8 to 13").
Read the planner's meaning, not single words. Answer every rule number exactly once."""


def _row_line(i: int, row: dict, context: str) -> str:
    kind = row.get("type") or "rule"
    return f"Rule {i} ({kind}): \"{row.get('quote', '')}\""


def judge_weeks(rows: list[tuple[int, dict, str]], deadline_s: float, call=llm.chat_json) -> dict[int, dict]:
    """{row index: {"weeks": sorted list | None, "why": str}} for rows given as (index, row, sentence).
    Raises llm.LLMError when the answer can't be used (the caller then keeps the main reading alone)."""
    if not rows:
        return {}
    model = (llm.MODELS.get("fallbacks") or [None])[0]
    # The whole text each rule comes from (message or file): time words can sit in a heading or an earlier line
    # ("From week 5 on:" above a list, "valid February-March" on a PDF's first page).
    contexts = []
    for _, _, ctx in rows:
        if ctx and ctx not in contexts:
            contexts.append(ctx)
    text = "\n\n".join(f"Text {n + 1}:\n{c[:6000]}" for n, c in enumerate(contexts))
    messages = [{"role": "system", "content": SYSTEM.format(calendar=calendar_text())},
                {"role": "user", "content": text + "\n\nRules (read each one's time in its text above):\n" +
                 "\n".join(_row_line(i, r, c) for i, r, c in rows)}]
    result = call(messages, schema=WEEKS_SCHEMA, model=model, deadline_s=deadline_s)
    data = result.data if hasattr(result, "data") else result
    wanted = {i for i, _, _ in rows}
    out: dict[int, dict] = {}
    for item in (data or {}).get("rows", []) if isinstance(data, dict) else []:
        i = item.get("row")
        weeks = item.get("weeks")
        if i not in wanted or (weeks is not None and not isinstance(weeks, list)):
            continue
        weeks = sorted({w for w in weeks if isinstance(w, int) and 1 <= w <= 13}) if weeks is not None else None
        out[i] = {"weeks": None if weeks in (None, []) or weeks == list(range(1, 14)) else weeks,
                  "why": str(item.get("why") or "")}
    if not out:
        raise llm.LLMError("bad_output", "no usable rows in the answer")
    return out


def stated_weeks(when: dict) -> list[int] | None:
    """The weeks the main reading's time fields NAME (for only_in: the allowed weeks, not their complement)."""
    from .resolve import weeks_of
    when = dict(when or {})
    if (when.get("mode") or "all") == "all" and not any(v for k, v in when.items() if k != "mode"):
        return None
    weeks, _ = weeks_of({**when, "mode": "during"})
    if weeks is None or sorted(weeks) == list(range(1, 14)):
        return None
    return sorted(weeks)


def phrase(weeks: list[int] | None) -> str:
    """A week list in plain words, made by code: 'weeks 7 to 10', 'weeks 1, 3, 5, 7, 9, 11 and 13', 'all weeks'."""
    if not weeks:
        return "all weeks"
    if len(weeks) == 1:
        return f"week {weeks[0]}"
    if weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f"weeks {weeks[0]} to {weeks[-1]}"
    return "weeks " + ", ".join(map(str, weeks[:-1])) + f" and {weeks[-1]}"


def disagreement(row: dict, verdict: dict | None) -> dict | None:
    """None if the two readings agree (or there is no second reading); else what each one says."""
    if not verdict:
        return None
    mine = stated_weeks(row.get("when") or {})
    if row.get("type") == "data_change":
        listed = sorted({w for ch in row.get("changes") or [] for w in (ch.get("weeks") or [])})
        if listed:
            mine = None if listed == list(range(1, 14)) else listed
    if mine == verdict["weeks"]:
        return None
    return {"mine": phrase(mine), "theirs": phrase(verdict["weeks"]), "why": verdict["why"],
            "text": f"your time fields give {phrase(mine)}, a second reading gives {phrase(verdict['weeks'])} "
                    f"({verdict['why']}); keep yours if the planner's words support it"}
