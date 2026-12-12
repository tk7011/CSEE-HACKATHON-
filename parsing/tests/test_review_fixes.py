"""The independent review of slice 1 (2026-12-12): each finding pinned by a test.

#1 intents other than new rules never become add-only proposals; #2 scope must be grounded (week ranges, dates,
months, names); #3 inexact names only for small slips; #4 before/until/last weeks; #5 more number forms;
#6 stock rules scoped by supplier; #7 an empty week list; minor: integral floats, categories in product_names,
an error during repair.
"""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import llm, rules
from parsing.ground import missing_numbers, ungrounded_scope
from parsing.parse import parse
from parsing.prompt import _row
from parsing.resolve import row_to_rule

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(*tables):
    seq = [json.loads(json.dumps(t)) for t in tables]

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        return Result(seq.pop(0) if len(seq) > 1 else seq[0])
    return call


def table(rows, intent="new_rules", targets=None):
    return {"intent": intent, "rows": rows, "targets": targets or []}


R1 = {"id": "R1", "type": "stock_min", "label": "Snacks 30 days, Hamburg", "description": "Each snack has at least 30 days.",
      "scope": {"suppliers": None, "products": [1, 2, 3, 4, 5, 6], "warehouses": [1], "weeks": None}, "params": {"days": 30}}


# ---- #1 intents
def test_replace_is_never_an_add_only_proposal():
    msg = "Change the Hamburg snack safety stock to 20 days instead."
    row = _row("stock_min", msg.rstrip("."), selector={"category": ["Snacks"], "warehouse_names": ["Hamburg"]},
               params={"days": 20})
    for intent in ("replace", "remove", "undo", "answer"):
        out = parse(msg, [], [R1], DB, _call=fake(table([row], intent=intent, targets=["R1"])))
        assert out["type"] != "proposal" or any(op["op"] == "remove" for op in out["ops"]), intent


def test_withdraw_declines():
    out = parse("Never mind.", [], [], DB, _call=fake(table([], intent="withdraw")))
    assert out["type"] == "decline" and out["cause"]["kind"] == "withdrawn"


# ---- #2 grounding of scope
def test_week_list_needs_a_range_word():
    row = {"params": {"max_units": 0}, "when": {"weeks": [3, 4, 5, 6, 7, 8, 9]}}
    assert missing_numbers(row, "no orders from Lotavana in weeks 3 and 9") != []
    assert missing_numbers(row, "no orders from Lotavana in weeks 3 to 9") == []
    assert missing_numbers(row, "no orders from Lotavana in weeks 3-9") == []
    row2 = {"params": {"days": 10}, "when": {"weeks": list(range(2, 11))}}
    assert missing_numbers(row2, "keep 10 days of stock in week 2") != []


def test_open_range_needs_a_from_word():
    assert missing_numbers({"params": {"max_units": 0}, "when": {"from_week": 5}}, "no orders in week 5") != []
    assert missing_numbers({"params": {"days": 35}, "when": {"from_week": 8}}, "from week 8 on, 35 days") == []


def test_dates_and_months_must_be_in_the_quote():
    msg = "Lotavana is closed for the holiday."
    row = _row("line_max", "Lotavana is closed for the holiday", selector={"supplier_names": ["Lotavana Foods"]},
               when={"mode": "during", "from_date": "2027-03-08", "to_date": "2027-03-12"}, params={"max_units": 0})
    assert ungrounded_scope(row, {"message": msg})
    ok = dict(row, quote="Lotavana is closed 8 to 12 March")
    assert ungrounded_scope(ok, {"message": "Lotavana is closed 8 to 12 March."}) == []
    m = _row("stock_min", "35 days in February", selector={"category": ["Snacks"]},
             when={"mode": "during", "months": ["March"]}, params={"days": 35})
    assert ungrounded_scope(m, {"message": "Snacks need 35 days in February."})


def test_selector_names_must_be_in_the_message():
    msg = "Keep 20 days of stock on snacks."
    row = _row("stock_min", "Keep 20 days of stock on snacks",
               selector={"category": ["Snacks"], "warehouse_names": ["Munich"]}, params={"days": 20})
    assert ungrounded_scope(row, {"message": msg})
    good = _row("stock_min", "Keep 20 days of stock on snacks", selector={"category": ["Snacks"]}, params={"days": 20})
    assert ungrounded_scope(good, {"message": msg}) == []
    alias = _row("stock_min", "30 days of cover for every beverage", selector={"category": ["Drinks"]}, params={"days": 30})
    assert ungrounded_scope(alias, {"message": "Please hold 30 days of cover for every beverage."}) == []
    typo = _row("line_max", "No orders from Brenkof", selector={"supplier_names": ["Brenkhof Produktion"]},
                params={"max_units": 0})
    assert ungrounded_scope(typo, {"message": "No orders from Brenkof in week 3."}) == []


def test_invented_warehouse_becomes_a_question_not_a_plan():
    msg = "Keep 20 days of stock on snacks."
    row = _row("stock_min", "Keep 20 days of stock on snacks",
               selector={"category": ["Snacks"], "warehouse_names": ["Munich"]}, params={"days": 20})
    assert parse(msg, [], [], DB, _call=fake(table([row])))["type"] == "question"


# ---- #3 inexact names
def _supplier_row(name):
    return _row("line_max", "x", selector={"supplier_names": [name]}, params={"max_units": 0})


def _product_row(name):
    return _row("line_max", "x", selector={"product_names": [name]}, params={"max_units": 0})


def test_small_slips_are_understood():
    for said, real in (("Castorela Alimentos", 6), ("Brenkof", 2), ("Brenkhof", 2), ("Siamelle", 4)):
        rule, issues, _ = row_to_rule(_supplier_row(said), DATA, "x")
        assert issues == [] and rule["scope"]["suppliers"] == [real], said


def test_different_names_are_asked():
    for said in ("coconut oil", "coconut water 1 l", "olive oil 1 l"):
        rule, issues, _ = row_to_rule(_product_row(said), DATA, "x")
        assert rule is None and issues, said
    rule, issues, _ = row_to_rule(_supplier_row("Mekoralis Ltd"), DATA, "x")
    assert rule is None and issues


# ---- #4 before / until / last
def test_relative_weeks():
    assert missing_numbers({"params": {"max_units": 0}, "when": {"to_week": 4}}, "no orders before week 5") == []
    assert missing_numbers({"params": {"max_units": 0}, "when": {"from_week": 11, "to_week": 13}},
                           "no orders in the last three weeks") == []
    assert missing_numbers({"params": {"max_units": 0}, "when": {"weeks": [13]}}, "nothing in the final week") == []


# ---- #5 number forms
def test_more_number_forms():
    cases = [({"days": 14}, "keep a fortnight of stock"), ({"max_share": 0.5}, "at most half of demand"),
             ({"max_share": 0.05}, "at most 5 per cent"), ({"value": 90000}, "at most 90k euros"),
             ({"value": 90000}, "at most €90 000"), ({"max_units": 1200}, "at most 1 200 units"),
             ({"value": 1200000}, "at most 1.2 million euros"), ({"multiple": 12}, "in packs of a dozen"),
             ({"amount": 0.05}, "5 cents per unit")]
    for params, quote in cases:
        assert missing_numbers({"params": params, "when": {}}, quote) == [], quote
    assert missing_numbers({"params": {"max_units": 0}, "when": {"every_n_weeks": 2, "start_week": 1}},
                           "order from them fortnightly, starting in week 1") == []


# ---- #6 stock rules scoped by supplier
def test_stock_rule_by_supplier_lists_its_products():
    row = _row("stock_min", "30 days for everything we buy from Lotavana",
               selector={"supplier_names": ["Lotavana Foods"]}, params={"days": 30})
    rule, issues, _ = row_to_rule(row, DATA, "30 days for everything we buy from Lotavana")
    assert issues == [] and rules.validate_rule(rule, DATA) == []
    assert rule["scope"]["suppliers"] is None
    assert set(rule["scope"]["products"]) == {p for (s, p) in DATA["lanes"] if s == 1}


def test_stock_rule_by_supplier_country():
    row = _row("stock_min", "45 days for products from Germany", selector={"supplier_country": ["Germany"]},
               params={"days": 45})
    rule, issues, _ = row_to_rule(row, DATA, "45 days for products from Germany")
    assert issues == [] and rules.validate_rule(rule, DATA) == [] and rule["scope"]["products"]


# ---- #7 empty week list
def test_every_week_allowed_is_an_issue_not_a_crash():
    row = _row("line_max", "order every week only", selector={"supplier_names": ["Lotavana Foods"]},
               when={"mode": "only_in", "every_n_weeks": 1, "start_week": 1}, params={"max_units": 0})
    rule, issues, _ = row_to_rule(row, DATA, "order every week only")
    assert rule is None and issues


# ---- minor
def test_integral_floats_become_ints():
    row = _row("multiple_of", "packs of 12", selector={"supplier_names": ["Lotavana Foods"]}, params={"multiple": 12.0})
    rule, issues, _ = row_to_rule(row, DATA, "packs of 12")
    assert issues == [] and rule["params"]["multiple"] == 12 and isinstance(rule["params"]["multiple"], int)


def test_category_written_as_product_is_moved():
    row = _row("stock_min", "30 days for snacks", selector={"product_names": ["Snacks"]}, params={"days": 30})
    rule, issues, _ = row_to_rule(row, DATA, "30 days for snacks")
    assert issues == [] and rule["scope"]["products"] == [1, 2, 3, 4, 5, 6]


def test_error_during_repair_still_answers_from_the_first_table():
    msg = "Keep 30 days of safety stock for all drinks."
    bad = table([_row("stock_min", "something invented", selector={"category": ["Drinks"]}, params={"days": 30})])
    calls = []

    def call(messages, schema=None, model=None, deadline_s=None, max_output_tokens=None):
        calls.append(1)
        if len(calls) == 1:
            return Result(json.loads(json.dumps(bad)))
        raise llm.LLMError("timeout", "no answer")
    out = parse(msg, [], [], DB, _call=call)
    assert out["type"] == "question" and "original_text" in out["pending"]
