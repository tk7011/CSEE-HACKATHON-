"""T4: a new rule that contradicts an active one -> question naming the active rule, with the choices as options.
Invented scenarios only (DECISIONS 13:35)."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.conflicts import binding_notes, conflict_answer
from parsing.deps import rules
from parsing.parse import parse
from parsing.prompt import _row, _table
from parsing.resolve import row_to_rule

DATA = rules.load_data(DB)


def rule(row, rid=None):
    r, issues, _ = row_to_rule(row, DATA, row["quote"])
    assert r is not None, issues
    return dict(r, id=rid) if rid else r


PANTRY_40 = rule(_row("stock_min", "at least 40 days for pantry products", selector={"category": ["Pantry"]},
                      params={"days": 40}), "R1")
PANTRY_40_HH = rule(_row("stock_min", "at least 40 days for pantry products in Hamburg",
                         selector={"category": ["Pantry"], "warehouse_names": ["Hamburg"]}, params={"days": 40}), "R1")
MAX_21_MUC = _row("stock_max_on_arrival", "never more than three weeks of stock of anything in Munich",
                  selector={"warehouse_names": ["Munich"]}, params={"days": 21})


@dataclass
class Result:
    data: object


def fake(t):
    return lambda *a, **k: Result(json.loads(json.dumps(t)))


def test_conflict_names_the_active_rule_and_offers_two_choices():
    new = rule(MAX_21_MUC)
    out = conflict_answer([{"op": "add", "rule": new}], [PANTRY_40], DATA)
    assert out is not None
    text, cause, pending = out
    assert "R1" in text and "40" in text and "Munich" in text
    assert cause["kind"] == "conflict" and cause["rules"] == ["R1"] and "R1" in cause["mention"]
    labels = [o["label"] for o in pending["options"]]
    assert len(labels) == 2
    replace, narrow = pending["options"]
    assert {"op": "remove", "rule_id": "R1"} in replace["ops"]
    narrowed = [op["rule"] for op in narrow["ops"] if op["op"] == "add"][0]
    pantry = {p for p, v in DATA["products"].items() if v["category"] == "Pantry"}
    assert not pantry & set(narrowed["scope"]["products"])            # pantry left out of the new maximum
    assert rules.validate_rule(narrowed, DATA) == []
    assert not rules.find_conflicts(narrowed, [PANTRY_40], DATA)


def test_no_overlap_no_conflict():
    pantry_21_muc = rule(_row("stock_max_on_arrival", "at most 21 days for pantry in Munich",
                              selector={"category": ["Pantry"], "warehouse_names": ["Munich"]}, params={"days": 21}))
    assert conflict_answer([{"op": "add", "rule": pantry_21_muc}], [PANTRY_40_HH], DATA) is None


def test_same_type_stricter_is_a_note_not_a_conflict():
    snacks_20 = rule(_row("stock_min", "at least 20 days for snacks", selector={"category": ["Snacks"]},
                          params={"days": 20}), "R2")
    snacks_35 = rule(_row("stock_min", "at least 35 days for snacks", selector={"category": ["Snacks"]},
                          params={"days": 35}))
    assert conflict_answer([{"op": "add", "rule": snacks_35}], [snacks_20], DATA) is None
    notes = binding_notes([{"op": "add", "rule": snacks_35}], [snacks_20])
    assert notes and "R2" in notes[0] and "35" in notes[0]


def test_parse_asks_on_conflict():
    out = parse("Never more than three weeks of stock of anything in Munich.", [], [PANTRY_40], DB,
                _call=fake(_table([MAX_21_MUC])))
    assert out["type"] == "question" and "R1" in out["text"]
    assert len(out["pending"]["options"]) == 2 and out["pending"]["literal_ops"]
