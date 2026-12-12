"""Going back in the change history like git (slice 4). Invented rules only."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.parse import parse
from parsing.prompt import _table, build_messages
from parsing.deps import rules


@dataclass
class Result:
    data: object


def fake(t, seen=None):
    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if seen is not None:
            seen.append(messages)
        return Result(json.loads(json.dumps(t)))
    return call


def rule(rid, desc):
    return {"id": rid, "type": "stock_min", "description": desc, "scope": {"suppliers": None, "products": [1],
            "warehouses": None, "weeks": None}, "params": {"days": int(rid[1:]) * 10}}


R1, R2, R3 = rule("R1", "snacks 10 days"), rule("R2", "drinks 20 days"), rule("R3", "snacks 30 days")
HISTORY = [{"proposal": 1, "ops": [{"op": "add", "rule": R1}]},
           {"proposal": 2, "ops": [{"op": "add", "rule": R2}]},
           {"proposal": 3, "ops": [{"op": "remove", "rule_id": "R1", "rule": R1}, {"op": "add", "rule": R3}]}]
ACTIVE = [R2, R3]


def undo(back_to, history=HISTORY, active=ACTIVE, seen=None):
    return parse("Go back.", [], active, DB, history=history,
                 _call=fake(_table([], intent="undo", back_to=back_to), seen))


def test_undo_the_last_two_changes():
    out = undo(1)                          # the state right after change 1: only R1
    assert out["type"] == "proposal"
    assert {"op": "remove", "rule_id": "R2"} in out["ops"] and {"op": "remove", "rule_id": "R3"} in out["ops"]
    assert {"op": "add", "rule": R1} in out["ops"] and len(out["ops"]) == 3
    assert "go back 2 change(s)" in out["text"]


def test_undo_only_the_last_change_by_default():
    out = undo(None)
    assert sorted(op["op"] for op in out["ops"]) == ["add", "remove"]
    assert {"op": "remove", "rule_id": "R3"} in out["ops"] and {"op": "add", "rule": R1} in out["ops"]


def test_back_to_before_all_changes():
    out = undo(0)
    assert sorted(op.get("rule_id") for op in out["ops"]) == ["R2", "R3"]


def test_an_unknown_point_asks_with_the_changes_listed():
    out = undo(7)
    assert out["type"] == "question" and "change 3" in out["text"]


def test_a_rule_added_and_removed_later_cancels_out():
    history = HISTORY + [{"proposal": 4, "ops": [{"op": "remove", "rule_id": "R2", "rule": R2}]}]
    out = undo(2, history=history, active=[R3])   # after change 2: R1 and R2
    assert {"op": "remove", "rule_id": "R3"} in out["ops"]
    assert {op["rule"]["id"] for op in out["ops"] if op["op"] == "add"} == {"R1", "R2"}


def test_the_model_sees_the_numbered_history():
    msgs = build_messages("undo the last two changes", {"message": "x"}, rules.load_names(), ACTIVE, history=HISTORY)
    last = msgs[-1]["content"]
    assert "Change 3: removed R1 (snacks 10 days); added R3 (snacks 30 days)" in last
