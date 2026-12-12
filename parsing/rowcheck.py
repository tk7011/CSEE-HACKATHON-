"""Which rows of an attached table are in force? A small, focused model call (Taha, 2026-12-12, option B).

The planner's instruction + the table's header + every row go in; one line per row comes out:
    {"row": 3, "in_force": "no", "because": "draft"}
The model understands any wording ("phase 2", "waiting for Sales", a ✗, "valid from February") and the planner's
own instruction ("only the approved ones", "the drafts too"), so there is no word list.

It can't easily make things up: the task is narrow (yes / no / unsure per row), and every "because" must be found in
that row's own line (the same evidence check as for quotes); if not, the call is repeated once, then the row counts
as unsure. It runs in parallel with the extraction, on the smaller model (the first fallback in service/llm.py:
MODELS, so no model is named here). If the call fails, parse.py falls back to the old status-word filter.
"""

from __future__ import annotations

import json
import re

from .deps import llm
from .ground import find_quote

ROW_SCHEMA = {
    "name": "row_status",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["rows"],
        "properties": {"rows": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["row", "in_force", "because", "because_from"],
            "properties": {
                "row": {"type": "integer"},
                "in_force": {"type": "string", "enum": ["yes", "no", "unsure"]},
                "because": {"type": "string"},
                "because_from": {"type": "string", "enum": ["row", "message"]},
            }}}},
    },
}

SYSTEM = """You decide, for every row of a table a supply planner attached, whether that row is IN FORCE for the
planner's instruction. Read the planner's message: it may say which rows count ("only the approved entries",
"include the drafts too", "everything valid from February"). Without such a hint, a row is in force unless the
table itself says it is not final (e.g. draft, cancelled, pending, on hold, rejected, "do not use", inactive).
Answer one line per data row (not the header):
- row: the number after "row " in the table text
- in_force: "yes", "no", or "unsure" only if the table and the message truly leave it open
- because: the exact words you relied on, copied character for character, and because_from: where they are:
  "row" for words from THAT row (for "yes" with no status word in the row, copy the row's first cell), or
  "message" for words from the planner's message
The planner's message beats the table: "row 3 is approved now" or "not the Toothpaste line" decide that row,
whatever its status cell says; then quote the message.
Never guess beyond the table and the message."""

_ROW_LINE = re.compile(r"^row (\d+): (.*)$", re.M)


def table_rows(text: str) -> dict[int, str]:
    """{row number: the row's original line} of a table as files.py writes it ("row N: <line>")."""
    return {int(n): line for n, line in _ROW_LINE.findall(text)}


def is_table(name: str, text: str) -> bool:
    return bool(re.search(r"\.(csv|tsv)$", name, re.I)) and bool(_ROW_LINE.search(text))


def _ask(message: str, name: str, text: str, deadline_s: float, call, note: str | None = None) -> list[dict]:
    user = f"Planner's message:\n{message}\n\nTable {name}:\n{text}"
    if note:
        user += f"\n\nYour previous answer had problems: {note}. Answer again."
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    model = (llm.MODELS.get("fallbacks") or [None])[0]
    res = call(msgs, schema=ROW_SCHEMA, model=model, deadline_s=deadline_s)
    data = getattr(res, "data", None)
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise llm.LLMError("bad_output", "the row judgement is not a list of rows")
    return data["rows"]


def _check(answer: list[dict], rows: dict[int, str], message: str) -> tuple[dict[int, dict], list[str]]:
    """Keep the answers whose 'because' is found where they say: in their own row, or in the planner's message
    (the planner can override the table: "row 3 is approved now"). List the problems."""
    out, problems = {}, []
    for a in answer:
        n = a.get("row")
        if n not in rows or a.get("in_force") not in ("yes", "no", "unsure"):
            continue
        origin = "message" if a.get("because_from") == "message" else "row"
        where = {"message": message} if origin == "message" else {"row": rows[n]}
        if not find_quote(a.get("because") or "", where):
            problems.append(f"row {n}: '{a.get('because')}' is not in the {'message' if origin == 'message' else 'row'}")
            continue
        out[n] = {"in_force": a["in_force"], "because": a["because"], "from": origin}
    missing = [n for n in rows if n not in out and not any(p.startswith(f"row {n}:") for p in problems)]
    if missing:
        problems.append("no answer for row(s) " + ", ".join(map(str, missing)))
    return out, problems


def judge_rows(message: str, name: str, text: str, deadline_s: float, call=llm.chat_json) -> dict[int, dict]:
    """{row number: {"in_force": "yes"|"no"|"unsure", "because": str}} for every row of one table.
    Raises llm.LLMError if the model can't be used (the caller falls back)."""
    rows = table_rows(text)
    if not rows:
        return {}
    judged, problems = _check(_ask(message, name, text, deadline_s, call), rows, message)
    if problems:
        again, _ = _check(_ask(message, name, text, deadline_s, call, "; ".join(problems)), rows, message)
        judged.update({n: v for n, v in again.items() if n not in judged})
    if not judged:                                      # nothing usable at all: the judge failed, not "all unsure"
        raise llm.LLMError("bad_output", "the row judgement gave no usable row")
    for n in rows:                                      # still no grounded answer: unsure, never a guess
        judged.setdefault(n, {"in_force": "unsure", "because": "", "from": "row"})
    return judged


def judge_tables(message: str, sources: dict[str, str], deadline_s: float, call=llm.chat_json) -> dict[str, dict]:
    """judge_rows for every table among the sources: {file name: {row: verdict}}. Files whose judgement failed are
    missing from the result (the caller uses the fallback filter for them)."""
    out = {}
    for name, text in sources.items():
        if name != "message" and is_table(name, text):
            try:
                out[name] = judge_rows(message, name, text, deadline_s, call)
            except llm.LLMError:
                pass
    return out


def debug(verdicts: dict) -> str:
    return json.dumps(verdicts, indent=1)
