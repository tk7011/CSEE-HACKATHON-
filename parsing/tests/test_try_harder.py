"""T6: try harder before asking (A1, A3, A4, A6, A7). Invented scenarios only (DECISIONS 13:35)."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import rules
from parsing.parse import parse
from parsing.prompt import _row, _table
from parsing.resolve import row_to_rule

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


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


def test_a1_no_rule_but_a_number_looks_again():
    msg = "It'd be great if HH never dropped under 20 days of snacks, thanks!"
    row = _row("stock_min", "never dropped under 20 days of snacks", selector={"category": ["Snacks"],
               "warehouse_names": ["Hamburg"]}, params={"days": 20})
    seen = []
    out = parse(msg, [], [], DB, _call=fake(_table([], intent="not_a_rule"), _table([row]), seen=seen))
    assert out["type"] == "proposal" and adds(out)[0]["params"]["days"] == 20
    assert "read the message again" in seen[1][-1]["content"]


def test_a1_small_talk_stays_no_rule_after_the_second_look():
    seen = []
    out = parse("Thanks, that's all for today!", [], [], DB, _call=fake(_table([], intent="not_a_rule"), seen=seen))
    assert out["type"] == "question" and len(seen) == 2       # one second look, no word signals


def test_a3_typo_gets_the_closest_names_and_a_second_look():
    msg = "No orders from Brenkhoff Gmbh in week 5."
    bad = _row("line_max", "No orders from Brenkhoff Gmbh in week 5", selector={"supplier_names": ["Brenkhoff Gmbh"]},
               when={"mode": "during", "weeks": [5]}, params={"max_units": 0})
    good = dict(bad, selector=dict(bad["selector"], supplier_names=["Brenkhof Produktion"]))
    seen = []
    out = parse(msg, [], [], DB, _call=fake(_table([bad]), _table([good]), seen=seen))
    assert "Brenkhof Produktion" in seen[1][-1]["content"]
    assert out["type"] == "proposal" and adds(out)[0]["scope"]["suppliers"] == [2]


def test_a3_new_supplier_is_a_data_gap():
    msg = "Order 500 units of coconut milk from Kokoya Ltd, our new coconut supplier, in week 3."
    row = _row("sum_limit", "Order 500 units of coconut milk from Kokoya Ltd", selector={
        "supplier_names": ["Kokoya Ltd"], "product_names": ["Coconut Milk 400 ml"]},
        when={"mode": "during", "weeks": [3]}, params={"measure": "quantity", "op": ">=", "value": 500})
    out = parse(msg, [], [], DB, _call=fake(_table([row]), _table([row])))
    assert out["type"] == "data_gap" and "Kokoya Ltd" in out["text"]


def test_a4_all_coconut_products_takes_every_match():
    names = [v["name"] for v in DATA["products"].values() if "coconut" in v["name"].lower()]
    row = _row("stock_min", "30 days for all coconut products", selector={"product_names": ["coconut"]},
               params={"days": 30})
    rule, issues, understood = row_to_rule(row, DATA, "Keep 30 days for all coconut products.")
    if issues:      # 'coconut' isn't a name resolve_name knows: the model writes product_name_contains instead
        row["selector"] = {"product_name_contains": ["coconut"]}
        rule, issues, understood = row_to_rule(row, DATA, "Keep 30 days for all coconut products.")
    assert issues == []
    assert sorted(DATA["products"][p]["name"] for p in rule["scope"]["products"]) == sorted(names)


def test_a4_size_picks_one():
    row = _row("stock_min", "35 days of the coconut water 500 ml", selector={"product_names": ["coconut water 500 ml"]},
               params={"days": 35})
    rule, issues, _ = row_to_rule(row, DATA, "Keep 35 days of the coconut water 500 ml.")
    assert issues == [] and rule["scope"]["products"] == [7]


def _active(row, rid):
    r, issues, _ = row_to_rule(row, DATA, row["quote"])
    assert not issues
    return dict(r, id=rid)


LOTAVANA = _active(_row("line_max", "no orders from Lotavana in week 4", selector={"supplier_names": ["Lotavana Foods"]},
                        when={"mode": "during", "weeks": [4]}, params={"max_units": 0}), "R1")
SNACKS = _active(_row("stock_min", "20 days for snacks", selector={"category": ["Snacks"]}, params={"days": 20}), "R2")


def test_a6_the_reading_names_the_rule_meant():
    # the model names the target from the active rules it sees; code no longer guesses by shared words
    row = _row("line_max", "Drop the Lotavana block", action="remove", target="R1")
    out = parse("Drop the Lotavana block.", [], [LOTAVANA, SNACKS], DB, _call=fake(_table([row], targets=["R1"])))
    assert out["type"] == "proposal" and out["ops"] == [{"op": "remove", "rule_id": "R1"}]
    row = _row("line_max", "Drop the Lotavana block", action="remove", target=None)
    out = parse("Drop the Lotavana block.", [], [LOTAVANA, SNACKS], DB, _call=fake(_table([row])))
    assert out["type"] == "question"


def test_a6_two_equally_likely_rules_still_ask():
    other = dict(LOTAVANA, id="R3", description=LOTAVANA["description"].replace("4", "9"))
    row = _row("line_max", "Drop the Lotavana block", action="remove", target=None)
    out = parse("Drop the Lotavana block.", [], [LOTAVANA, other], DB, _call=fake(_table([row])))
    assert out["type"] == "question"


def test_a7_change_of_plan_same_scope_replaces(relation_says):
    relation_says("replace")
    closed = _active(_row("line_max", "Castorella closed in weeks 2 to 4",
                          selector={"supplier_names": ["Castorella Alimentos"]},
                          when={"mode": "during", "from_week": 2, "to_week": 4}, params={"max_units": 0}), "R1")
    msg = "Change of plan: Castorella is closed in weeks 6 and 7."
    row = _row("line_max", "Castorella is closed in weeks 6 and 7", selector={"supplier_names": ["Castorella Alimentos"]},
               when={"mode": "during", "weeks": [6, 7]}, params={"max_units": 0})
    out = parse(msg, [], [closed], DB, _call=fake(_table([row])))
    assert out["type"] == "proposal"
    assert out["ops"][0] == {"op": "remove", "rule_id": "R1"} and adds(out)[0]["scope"]["weeks"] == [6, 7]


def test_relation_unclear_asks_naming_the_active_rule(relation_says):
    relation_says("unclear")
    closed = _active(_row("line_max", "Castorella closed in weeks 2 to 4",
                          selector={"supplier_names": ["Castorella Alimentos"]},
                          when={"mode": "during", "from_week": 2, "to_week": 4}, params={"max_units": 0}), "R1")
    row = _row("line_max", "Castorella is closed in weeks 6 and 7", selector={"supplier_names": ["Castorella Alimentos"]},
               when={"mode": "during", "weeks": [6, 7]}, params={"max_units": 0})
    out = parse("Castorella is closed in weeks 6 and 7.", [], [closed], DB, _call=fake(_table([row])))
    assert out["type"] == "question" and "R1" in out["text"]


def test_relation_agent_output_is_checked():
    import pytest
    from parsing.deps import llm
    from parsing.relation import relation
    with pytest.raises(llm.LLMError):
        relation("m", "new", {"id": "R1", "description": "old"}, 10, call=lambda *a, **k: Result({"decision": "maybe"}))
    got = relation("m", "new", {"id": "R1", "description": "old"}, 10,
                   call=lambda *a, **k: Result({"decision": "both", "because": "either"}))
    assert got["decision"] == "both"


def test_a_partial_overlap_is_added_next_to_the_old_rule(relation_says):
    # live ex-05 (invented wording): a new rule for other weeks and both warehouses next to a Hamburg rule
    relation_says("unclear")             # partial overlap + unclear -> add as written (the stricter binds)
    hh = _active(_row("stock_min", "drinks 20 days in Hamburg", selector={"category": ["Drinks"],
                      "warehouse_names": ["Hamburg"]}, params={"days": 20}), "R1")
    row = _row("stock_min", "from week 6 drinks need 30 days in both warehouses", selector={"category": ["Drinks"]},
               when={"mode": "during", "from_week": 6}, params={"days": 30})
    out = parse("Also, from week 6 drinks need 30 days in both warehouses.", [], [hh], DB, _call=fake(_table([row])))
    assert out["type"] == "proposal" and [op["op"] for op in out["ops"]] == ["add"]
    assert "R1" in out["text"] and "stricter" in out["text"]


def test_replace_or_both_question_saves_both_answers(relation_says):
    relation_says("unclear")
    closed = _active(_row("line_max", "Castorella closed in weeks 2 to 4",
                          selector={"supplier_names": ["Castorella Alimentos"]},
                          when={"mode": "during", "from_week": 2, "to_week": 4}, params={"max_units": 0}), "R1")
    row = _row("line_max", "Castorella is closed in weeks 6 and 7", selector={"supplier_names": ["Castorella Alimentos"]},
               when={"mode": "during", "weeks": [6, 7]}, params={"max_units": 0})
    out = parse("Castorella is closed in weeks 6 and 7.", [], [closed], DB, _call=fake(_table([row])))
    p = out["pending"]
    assert out["type"] == "question" and p["literal_ops"][0]["op"] == "add"
    assert [o["label"] for o in p["options"]] == ["replace R1", "keep both"]
    again = parse("Apply the rule exactly as I wrote it.", [], [closed], DB, pending=p,
                  _call=fake(_table([], reply="as_written")))
    assert again["type"] == "proposal" and [op["op"] for op in again["ops"]] == ["add"]


def test_replace_without_the_planners_own_words_is_asked(monkeypatch):
    # live x-410 (invented here): a contradicting new rule, the agent says replace but its reason isn't in the message
    import importlib
    parse_module = importlib.import_module("parsing.parse")
    monkeypatch.setattr(parse_module, "relation",
                        lambda *a, **k: {"decision": "replace", "because": "the new limit replaces the old one"})
    cap = _active(_row("sum_limit", "at most 3,000 units from Lotavana", selector={"supplier_names": ["Lotavana Foods"]},
                       params={"measure": "quantity", "op": "<=", "value": 3000}), "R1")
    row = _row("sum_limit", "We promised Lotavana at least 5,000 units", selector={"supplier_names": ["Lotavana Foods"]},
               params={"measure": "quantity", "op": ">=", "value": 5000})
    out = parse("We promised Lotavana at least 5,000 units.", [], [cap], DB, _call=fake(_table([row])))
    assert out["type"] == "question" and "R1" in out["text"]


def test_a_rule_this_message_already_replaces_is_not_asked_about_again(relation_says):
    relation_says("replace")
    both = _active(_row("stock_min", "snacks 25 days", selector={"category": ["Snacks"]}, params={"days": 25}), "R1")
    munich = _row("stock_min", "Snacks in Munich now need 30 days", selector={"category": ["Snacks"],
                  "warehouse_names": ["Munich"]}, params={"days": 30}, action="replace", target="R1")
    hamburg = _row("stock_min", "Hamburg stays at 25 days", selector={"category": ["Snacks"],
                   "warehouse_names": ["Hamburg"]}, params={"days": 25})
    out = parse("Snacks in Munich now need 30 days instead of 25. Hamburg stays at 25 days.", [], [both], DB,
                _call=fake(_table([munich, hamburg])))
    assert out["type"] == "proposal"
    assert [op["op"] for op in out["ops"]] == ["remove", "add", "add"]
