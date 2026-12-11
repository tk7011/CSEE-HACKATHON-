"""Parser: planner message + attached files -> one answer (section 3 of CONTRACT.md).

STUB: it answers the questions, data gaps and declines of the 17 example messages
from shared/rules_fixtures.json by exact text and declines everything else. With
PARSER_STUB_PROPOSALS=1 it also returns the fixtures' proposals, so the Solver and
the Service can run the example cases end to end before the real parser exists.
(Off by default: with the stub solver, which ignores rules, each proposal scores -0.5.) The Parser role replaces the body of parse(); the signature and the
return shape (ParseResult) stay as they are.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

ANSWER_TYPES = ("proposal", "question", "data_gap", "decline")

_FIXTURES = Path(__file__).resolve().parents[1] / "shared" / "rules_fixtures.json"
_BY_SAY = {t["say"].strip(): t for c in json.loads(_FIXTURES.read_text())["cases"].values() for t in c["turns"]}


def parse(text: str, files: list[dict], active_rules: list[dict], db_path: str,
          pending: dict | None = None, history: list[dict] | None = None) -> dict:
    """Return a ParseResult: {"type", "text", "ops", "cause", "pending"} (CONTRACT.md section 3).

    files:        [{"name": "policy.pdf", "content": b"..."}]  (the service decodes the base64)
    active_rules: the active rules with ids, in the order they were activated
    db_path:      path of the ORIGINAL db.sqlite; apply data_change rules with rules.apply_rule_changes()
    pending:      the `pending` of our previous answer if it was a question or data_gap, else None
    history:      the approved proposals so far, oldest first (CONTRACT.md v0.4; for "undo the last change")
    The text of a question, data_gap or decline must name the cause (product, supplier, rule or value):
    the test script looks for these words.
    """
    # TODO (Parser): call the OpenAI model (key only from OPENAI_API_KEY), check the data and the active rules.
    turn = _BY_SAY.get(text.strip())
    if turn is None:
        return {"type": "decline", "text": "Stub parser: I don't know this message yet.", "ops": [],
                "cause": {"kind": "unsupported"}}
    if turn["expect"] == "proposal" and os.environ.get("PARSER_STUB_PROPOSALS") != "1":
        return {"type": "decline", "text": "Stub parser: proposals are off.", "ops": [], "cause": {"kind": "unsupported"}}
    if turn["expect"] == "proposal":
        ops = copy.deepcopy(turn["ops"])
        for op in ops:  # the parser never chooses ids: the rule store does on approval
            if op["op"] == "add":
                op["rule"].pop("id", None)
        described = " ".join(op["rule"]["description"] for op in ops if op["op"] == "add") or "Remove the rule."
        return {"type": "proposal", "text": f"I understood: {described} Approve to activate.", "ops": ops}
    return {"type": turn["expect"][0], "text": turn["note"], "ops": [], "cause": turn["cause"],
            "pending": {"original_text": text, "question": turn["note"], "draft_ops": []}}
