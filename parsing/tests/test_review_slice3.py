"""Fixes for the slice-3 review (docs/parser/review-slice-3.md). Invented scenarios."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import llm, rules
from parsing.conflicts import conflict_answer
from parsing.parse import parse
from parsing.prompt import _change, _row, _table
from parsing.resolve import row_to_rule

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(*tables):
    seq = [json.loads(json.dumps(t)) for t in tables]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        if not seq:
            raise llm.LLMError("down")
        return Result(seq.pop(0) if len(seq) > 1 else seq[0])
    return call


def adds(out):
    return [op["rule"] for op in out["ops"] if op["op"] == "add"]


def active(row, rid):
    r, issues, _ = row_to_rule(row, DATA, row["quote"])
    assert not issues, issues
    return dict(r, id=rid)


NO_LOST = _row("lost_sales_max", "No lost sales on anything", params={"max_units": 0})
HH10 = _row("stock_min", "Keep 10 days of stock of everything in Hamburg", selector={"warehouse_names": ["Hamburg"]},
            params={"days": 10})
MSG = "No lost sales on anything. Keep 10 days of stock of everything in Hamburg."


def test_lost_sales_question_keeps_the_other_rules():
    out = parse(MSG, [], [], DB, _call=fake(_table([NO_LOST, HH10])))
    assert out["type"] == "question"
    p = out["pending"]
    assert [op["rule"]["type"] for op in p["draft_ops"]] == ["stock_min"]
    again = parse("Apply the rule exactly as I wrote it.", [], [], DB, pending=p,
                  _call=fake(_table([], reply="as_written")))
    assert sorted(r["type"] for r in adds(again)) == ["lost_sales_max", "stock_min"]


def test_lost_sales_third_question_keeps_the_other_rules():
    out = parse(MSG, [], [], DB, pending={"original_text": MSG, "question": "?", "questions_asked": 2,
                                          "literal_ops": [], "draft_ops": []}, _call=fake(_table([NO_LOST, HH10])))
    assert out["type"] == "proposal" and "stock_min" in [r["type"] for r in adds(out)]


CAST_45 = active(_row("line_max", "no orders from Castorella in weeks 4 to 5",
                      selector={"supplier_names": ["Castorella Alimentos"]},
                      when={"mode": "during", "from_week": 4, "to_week": 5}, params={"max_units": 0}), "R1")


def test_a7_update_either_adds_instead_of_replacing(relation_says):
    relation_says("both")         # "... weeks 9 and 10 either": the relation agent says both stay
    msg = "Quick update: no orders from Castorella Alimentos in weeks 9 and 10 either."
    row = _row("line_max", "no orders from Castorella Alimentos in weeks 9 and 10",
               selector={"supplier_names": ["Castorella Alimentos"]}, when={"mode": "during", "weeks": [9, 10]},
               params={"max_units": 0})
    out = parse(msg, [], [CAST_45], DB, _call=fake(_table([row])))
    assert out["type"] == "proposal" and out["ops"] == [{"op": "add", "rule": adds(out)[0]}]


def test_a7_change_word_in_another_sentence_does_not_replace():
    msg = "Drop the old idea about promotions. No orders from Castorella Alimentos in weeks 9 and 10."
    row = _row("line_max", "No orders from Castorella Alimentos in weeks 9 and 10",
               selector={"supplier_names": ["Castorella Alimentos"]}, when={"mode": "during", "weeks": [9, 10]},
               params={"max_units": 0})
    out = parse(msg, [], [CAST_45], DB, _call=fake(_table([row])))
    assert not any(op["op"] == "remove" for op in out.get("ops", []))


VIET = _row("stock_min", "Hold three weeks of stock for everything we source from Vietnam",
            selector={"product_supplier_country": ["Vietnam"]}, params={"days": 21})


def test_reply_turn_does_not_duplicate_draft_rules():
    first = parse("Hold three weeks of stock for everything we source from Vietnam. "
                  "Keep 10 days of stock of everything in Hamburg.", [], [], DB, _call=fake(_table([VIET, HH10])))
    assert first["type"] == "data_gap"
    hh_again = dict(HH10, source="original message")
    t2 = _table([_row("data_change", "They're a Vietnamese company",
                      changes=[_change("attribute", supplier="Mekoralis Trading", field="country", value="Vietnam")]),
                 dict(VIET, source="original message"), hh_again], reply="value")
    out = parse("They're a Vietnamese company.", [], [], DB, pending=first["pending"], _call=fake(t2))
    days = sorted(r["params"].get("days") or 0 for r in adds(out))
    assert days == [0, 10, 21]


def test_model_down_in_a_reply_turn_keeps_the_pending():
    pending = {"original_text": "x", "question": "q", "questions_asked": 1, "files": [],
               "literal_ops": [{"op": "add", "rule": {"type": "stock_min"}}], "draft_ops": [{"op": "add", "rule": {}}]}
    out = parse("hmm, not sure", [], [], DB, pending=pending, _call=fake())
    assert out["type"] == "question"
    assert out["pending"]["literal_ops"] == pending["literal_ops"]
    assert out["pending"]["draft_ops"] == pending["draft_ops"]
    assert out["pending"]["original_text"] == "x" and out["pending"]["questions_asked"] == 2


def test_conflict_keep_option_still_applies_the_new_rule_in_the_other_warehouse():
    hh_max = active(_row("stock_max_on_arrival", "at most 10 days of drinks in Hamburg",
                         selector={"category": ["Drinks"], "warehouse_names": ["Hamburg"]}, params={"days": 10}), "R1")
    new, _, _ = row_to_rule(_row("stock_min", "at least 30 days of drinks", selector={"category": ["Drinks"]},
                                 params={"days": 30}), DATA, "")
    text, cause, pending = conflict_answer([{"op": "add", "rule": new}], [hh_max], DATA)
    keep = [op["rule"] for op in pending["options"][1]["ops"] if op["op"] == "add"]
    drinks = {p for p, v in DATA["products"].items() if v["category"] == "Drinks"}
    munich = [r for r in keep if r["scope"]["warehouses"] == [2]]
    assert munich and drinks <= set(munich[0]["scope"]["products"])
    for r in keep:
        assert rules.validate_rule(r, DATA) == []
        assert not rules.find_conflicts(r, [hh_max], DATA)


def test_as_said_is_not_as_written():
    pending = {"original_text": "x", "question": "q", "questions_asked": 1, "files": [], "draft_ops": [],
               "literal_ops": [{"op": "add", "rule": {"type": "stock_min"}}],
               "options": [{"label": "replace R1", "ops": [{"op": "remove", "rule_id": "R1"}]}]}
    out = parse("As I said, replace R1.", [], [], DB, pending=pending, _call=fake(_table([], reply="option", option=1)))
    assert out["ops"] == [{"op": "remove", "rule_id": "R1"}]


def test_a6_one_common_word_is_not_enough():
    hh = active(_row("stock_min", "10 days in Hamburg", selector={"warehouse_names": ["Hamburg"]}, params={"days": 10}),
                "R1")
    snacks = active(_row("stock_min", "20 days for snacks", selector={"category": ["Snacks"]}, params={"days": 20}), "R2")
    row = _row("stock_min", "Remove the warehouse rule please", action="remove", target=None)
    out = parse("Remove the warehouse rule please.", [], [hh, snacks], DB, _call=fake(_table([row])))
    assert out["type"] == "question"


# ---- review of the agents change (17:15), invented sentences

def test_translator_lane_fact_without_supplier_does_not_crash():
    from parsing.translator import apply_derived
    row = _row("order_size_min", "x", selector={"product_names": ["Coconut Chips 100 g"]}, params={"min_units": 1})
    rows, problems, gaps = apply_derived([row], [{"row": 0, "field": "params.min_units", "factor": 2,
                                                  "fact": "min_order_quantity", "product": None, "supplier": None}], DATA)
    assert rows and (problems or not gaps)          # a problem or a value, never a KeyError


def test_retailer_absolute_demand_changes_only_that_retailers_part():
    from parsing.resolve import change_to_rule
    r, issues, _ = change_to_rule(_row("data_change", "x", changes=[
        _change("demand", product="Mango Chips 80 g", retailer="Nordkorba", weeks=[4], value=200)]), DATA)
    assert not issues
    item = r["params"]["changes"]["demand"][0]
    rd = rules._retailer_data(rules.DEFAULT_DB)
    own = rd["retailer_forecast"].get((2, 1, 4), 0)
    assert item == {"product": 2, "warehouse": 1, "week": 4, "quantity": max(DATA["demand"][(2, 1, 4)] - own + 200, 0)}


def test_replace_on_a_partial_overlap_asks(relation_says):
    relation_says("replace")
    everything = active(_row("stock_min", "10 days for everything", params={"days": 10}), "R1")
    row = _row("stock_min", "Coconut Chips need 20 days instead", selector={"product_names": ["Coconut Chips 100 g"]},
               params={"days": 20})
    out = parse("Coconut Chips need 20 days instead.", [], [everything], DB, _call=fake(_table([row])))
    assert out["type"] == "question" and "R1" in out["text"]
