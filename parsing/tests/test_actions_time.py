"""Per-row actions (add / replace / remove), undo, time words computed by code, and repair messages that point at
one cell of the table (row + field)."""

import json
from dataclasses import dataclass

from conftest import DB, FIXTURES
from parsing.deps import rules
from parsing.parse import parse
from parsing.prompt import _row
from parsing.resolve import weeks_of
from test_resolve import same_checks

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(*tables, seen=None):
    seq = [json.loads(json.dumps(t)) for t in tables]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if seen is not None:
            seen.append(messages)
        return Result(seq.pop(0) if len(seq) > 1 else seq[0])
    return call


def table(rows, intent="rules", targets=None):
    return {"intent": intent, "rows": rows, "targets": targets or []}


EX07 = FIXTURES["ex-07"]["turns"]
R1 = dict(EX07[0]["ops"][0]["rule"])                    # Castorella weeks 2-4, id R1
R2 = dict(EX07[1]["ops"][1]["rule"])                    # Castorella weeks 6-8, id R2


def test_ex07_replace_gives_remove_plus_add():
    msg = EX07[1]["say"]
    row = _row("line_max", "the Castorella closure is in weeks 6 to 8, not in weeks 2 to 4",
               selector={"supplier_names": ["Castorella Alimentos"]},
               when={"mode": "during", "from_week": 6, "to_week": 8}, params={"max_units": 0},
               action="replace", target="R1")
    out = parse(msg, [], [R1], DB, _call=fake(table([row], targets=["R1"])))
    assert out["type"] == "proposal", out
    assert out["ops"][0] == {"op": "remove", "rule_id": "R1"}
    assert out["ops"][1]["op"] == "add" and same_checks(out["ops"][1]["rule"], R2)
    assert "Remove R1" in out["text"]


def test_ex07_remove_gives_remove_only():
    msg = EX07[2]["say"]
    row = _row("line_max", "Remove the closure rule completely", action="remove", target="R2")
    out = parse(msg, [], [R2], DB, _call=fake(table([row], targets=["R2"])))
    assert out["type"] == "proposal" and out["ops"] == [{"op": "remove", "rule_id": "R2"}]


def test_unknown_target_asks_which_rule():
    row = _row("line_max", "Remove the closure rule completely", action="remove", target="R9")
    out = parse(EX07[2]["say"], [], [R2], DB, _call=fake(table([row])))
    assert out["type"] == "question" and "R2" in out["text"]


def test_add_that_talks_about_change_with_the_same_scope_replaces():
    # Slice 3, A7 (plan approved 13:40): same type, same supplier/products/warehouses, change words -> replace.
    msg = "Change of plan: no orders from Castorella Alimentos in weeks 3 to 5."
    row = _row("line_max", "no orders from Castorella Alimentos in weeks 3 to 5",
               selector={"supplier_names": ["Castorella Alimentos"]},
               when={"mode": "during", "from_week": 3, "to_week": 5}, params={"max_units": 0})
    out = parse(msg, [], [R1], DB, _call=fake(table([row])))
    assert out["type"] == "proposal" and out["ops"][0] == {"op": "remove", "rule_id": "R1"}


def test_add_that_talks_about_change_and_partly_overlaps_asks():
    msg = "Change of plan: no orders of Olive Oil 500 ml from Castorella Alimentos in weeks 3 to 5."
    row = _row("line_max", "no orders of Olive Oil 500 ml from Castorella Alimentos in weeks 3 to 5",
               selector={"supplier_names": ["Castorella Alimentos"], "product_names": ["Olive Oil 500 ml"]},
               when={"mode": "during", "from_week": 3, "to_week": 5}, params={"max_units": 0})
    out = parse(msg, [], [R1], DB, _call=fake(table([row])))
    assert out["type"] == "question" and "R1" in out["text"]


def test_add_with_change_word_but_no_overlap_is_a_proposal():
    msg = "Due to a change in packaging, keep 30 days of stock for all drinks."
    row = _row("stock_min", "keep 30 days of stock for all drinks", selector={"category": ["Drinks"]}, params={"days": 30})
    out = parse(msg, [], [R1], DB, _call=fake(table([row])))
    assert out["type"] == "proposal"


def test_undo_inverts_the_last_approval():
    history = [{"proposal": 1, "ops": [{"op": "add", "rule": R1}]}]
    out = parse("Undo the last change.", [], [R1], DB, _call=fake(table([], intent="undo")), history=history)
    assert out["type"] == "proposal" and out["ops"] == [{"op": "remove", "rule_id": "R1"}]


def test_time_words_are_counted_by_code():
    assert weeks_of({"mode": "during", "before_week": 5})[0] == [1, 2, 3, 4]
    assert weeks_of({"mode": "during", "until_week": 5})[0] == [1, 2, 3, 4, 5]
    assert weeks_of({"mode": "during", "after_week": 10})[0] == [11, 12, 13]
    assert weeks_of({"mode": "during", "first_n_weeks": 2})[0] == [1, 2]
    assert weeks_of({"mode": "during", "last_n_weeks": 3})[0] == [11, 12, 13]
    assert weeks_of({"mode": "during", "last_n_weeks": 1})[0] == [13]
    assert weeks_of({"mode": "during", "from_week": 3})[0] == list(range(3, 14))


def test_time_word_numbers_are_grounded():
    from parsing.ground import missing_numbers
    assert missing_numbers({"params": {}, "when": {"before_week": 5}}, "no orders before week 5") == []
    assert missing_numbers({"params": {}, "when": {"last_n_weeks": 3}}, "in the last three weeks") == []
    assert missing_numbers({"params": {}, "when": {"last_n_weeks": 1}}, "in the final week") == []
    assert missing_numbers({"params": {}, "when": {"until_week": 7}}, "until week 5") == ["7"]


def test_repair_message_points_at_row_and_field():
    msg = "Snacks need 25 days of safety stock in Hamburg. In Munich, 15 days are enough."
    good = _row("stock_min", "Snacks need 25 days of safety stock in Hamburg",
                selector={"category": ["Snacks"], "warehouse_names": ["Hamburg"]}, params={"days": 25})
    bad = _row("stock_min", "In Munich, 15 days are enough",
               selector={"category": ["Snacks"], "warehouse_names": ["Munich"]}, params={"days": 25})
    seen = []
    parse(msg, [], [], DB, _call=fake(table([good, bad]), table([good, bad]), seen=seen))
    repair_note = seen[1][-1]["content"]
    assert "row 2" in repair_note and "params.days = 25" in repair_note and "row 1" not in repair_note
