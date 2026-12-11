"""Stub of the parser (track 2). Same signature as the real one; answers from rules_fixtures.json
by exact text match, so the service (track 3) can run the 17 example cases end to end today.

Replace the body of parse() with the LLM version. Keep the signature and the return shape.
"""
from __future__ import annotations

import json
import os

_FIX = json.load(open(os.path.join(os.path.dirname(__file__), "..", "rules_fixtures.json")))["cases"]
_BY_SAY = {t["say"].strip(): t for c in _FIX.values() for t in c["turns"]}


def parse(text: str, files: list[dict], active_rules: list[dict], db_path: str,
          pending: dict | None = None) -> dict:
    """
    text         : the planner's message
    files        : [{"name": "policy.pdf", "content": bytes}]  (service decodes base64)
    active_rules : rules currently active (with ids), in activation order
    db_path      : path of db.sqlite (read the ORIGINAL data + apply data_change rules via rules.apply_rule_changes)
    pending      : the `pending` object of our previous answer if it was a question/data_gap, else None

    returns ParseResult (see CONTRACTS.md section 3)
    """
    t = _BY_SAY.get(text.strip())
    if t is None:
        return {"type": "decline", "text": "Stub parser: I don't know this message yet.", "ops": [], "cause": {"kind": "unsupported"}}
    if t["expect"] == "proposal":
        ops = json.loads(json.dumps(t["ops"]))
        for op in ops:  # the real parser does not choose ids: the store does on approve
            if op["op"] == "add":
                op["rule"].pop("id", None)
        descr = " ".join(op["rule"]["description"] for op in ops if op["op"] == "add") or "remove rule(s)"
        return {"type": "proposal", "text": f"I understood: {descr} Approve to activate.", "ops": ops}
    kind = t["expect"][0]
    return {"type": kind, "text": t["note"], "ops": [], "cause": t["cause"], "pending": {"original_text": text, "question": t["note"]}}
