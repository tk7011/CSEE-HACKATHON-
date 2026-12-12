"""Task 3: a table row becomes a contract rule; names via the data, weeks by code (design §5.4).

The recorded rows are what a correct model answer looks like for ex-01 to ex-07 (turn 0). The test compares the
CHECKS the checker would grade (rules.rule_to_checks), not the JSON text: two equivalent rules both pass.
"""

import json

import pytest

from conftest import DB, FIXTURES
from parsing.deps import rules
from parsing.prompt import _row
from parsing.resolve import row_to_rule, weeks_of

DATA = rules.load_data(DB)


def same_checks(ours, expected):
    key = lambda cs: sorted(json.dumps(c, sort_keys=True) for c in cs)
    return key(rules.rule_to_checks(ours, DATA)) == key(rules.rule_to_checks(expected, DATA))


def say(case, turn=0):
    return FIXTURES[case]["turns"][turn]["say"]


def expected_rules(case, turn=0):
    return [op["rule"] for op in FIXTURES[case]["turns"][turn]["ops"] if op["op"] == "add"]


RECORDED = {
    "ex-01": [_row("stock_min", "Keep 30 days of safety stock for all drinks",
                   selector={"category": ["Drinks"]}, params={"days": 30})],
    "ex-02": [_row("line_max", "Do not order anything from them in weeks 4, 5 and 6",
                   selector={"supplier_names": ["Wiszelka Partners"]},
                   when={"mode": "during", "weeks": [4, 5, 6]}, params={"max_units": 0})],
    "ex-03": [_row("stock_min", "at least 500 units of Olive Oil 500 ml in each warehouse at the end of the week",
                   selector={"product_names": ["Olive Oil 500 ml"]}, params={"units": 500})],
    "ex-04": [_row("line_max", "Order from Brenkhof Produktion only every second week, starting in week 1, except for products with less than 10 days of stock",
                   selector={"supplier_names": ["Brenkhof Produktion"]},
                   when={"mode": "only_in", "every_n_weeks": 2, "start_week": 1},
                   params={"max_units": 0, "unless_days_below": 10})],
    "ex-05": [_row("stock_min", "Snacks need 25 days of safety stock in Hamburg",
                   selector={"category": ["Snacks"], "warehouse_names": ["Hamburg"]}, params={"days": 25}),
              _row("stock_min", "In Munich, 15 days are enough",
                   selector={"category": ["Snacks"], "warehouse_names": ["Munich"]}, params={"days": 15})],
    "ex-06": [_row("sum_limit", "In weeks 1 to 4, spend at most 90,000 euros on purchases in total",
                   selector={"exclude": {"category": ["Drinks"], "product_names": None, "product_name_contains": None,
                                         "product_supplier_country": None}},
                   when={"mode": "during", "from_week": 1, "to_week": 4},
                   params={"measure": "spend", "op": "<=", "value": 90000})],
    "ex-07": [_row("line_max", "Do not order from Castorella Alimentos in weeks 2 to 4",
                   selector={"supplier_names": ["Castorella Alimentos"]},
                   when={"mode": "during", "from_week": 2, "to_week": 4}, params={"max_units": 0})],
}


@pytest.mark.parametrize("case", sorted(RECORDED))
def test_recorded_rows_give_the_fixture_rules(case):
    expected = expected_rules(case)
    assert len(RECORDED[case]) == len(expected)
    for row, exp in zip(RECORDED[case], expected):
        rule, issues, _ = row_to_rule(row, DATA, say(case))
        assert issues == [], issues
        assert rules.validate_rule(rule, DATA) == []
        assert same_checks(rule, exp), (rule, exp)
        assert rule["scope"].get("selector")                     # the planner's grouping is kept (v0.6)
        assert "id" not in rule and rule["description"] == rules.describe(rule)
        assert rule["source"] == {"kind": "planner", "text": say(case), "file": None, "quote": row["quote"]}


def test_every_second_week_bans_the_complement():
    assert weeks_of({"mode": "only_in", "every_n_weeks": 2, "start_week": 1})[0] == [2, 4, 6, 8, 10, 12]
    assert weeks_of({"mode": "only_in", "every_n_weeks": 3, "start_week": 2})[0] == [1, 3, 4, 6, 7, 9, 10, 12, 13]


def test_dates_block_every_touched_week():
    assert weeks_of({"mode": "during", "from_date": "2027-01-27", "to_date": "2027-02-03"})[0] == [4, 5]
    assert weeks_of({"mode": "during", "from_date": "2027-01-25", "to_date": "2027-02-07"})[0] == [4, 5]


def test_months_follow_the_readme_rule():
    assert weeks_of({"mode": "during", "months": ["February"]})[0] == [5, 6, 7, 8]
    weeks, problems = weeks_of({"mode": "during", "months": ["April"]})
    assert weeks == [] and problems


def test_from_week_runs_to_the_end_and_all_means_none():
    assert weeks_of({"mode": "during", "from_week": 8})[0] == list(range(8, 14))
    assert weeks_of({"mode": "all"})[0] is None


def test_single_typo_is_understood():
    row = _row("line_max", "no orders to Castorela", selector={"supplier_names": ["Castorela Alimentos"]},
               params={"max_units": 0})
    rule, issues, understood = row_to_rule(row, DATA, "no orders to Castorela")
    assert issues == [] and rule["scope"]["suppliers"] == [6]
    assert understood == [("Castorela Alimentos", "Castorella Alimentos")]


def test_unknown_name_is_an_issue():
    row = _row("stock_min", "30 days of Zebra Juice", selector={"product_names": ["Zebra Juice"]}, params={"days": 30})
    rule, issues, _ = row_to_rule(row, DATA, "30 days of Zebra Juice")
    assert rule is None and issues[0]["kind"] == "unknown_name" and "Zebra Juice" in issues[0]["names"]


def test_missing_number_is_never_filled():
    row = _row("stock_min", "more safety stock for drinks", selector={"category": ["Drinks"]})
    rule, issues, _ = row_to_rule(row, DATA, "more safety stock for drinks")
    assert rule is None and [i["kind"] for i in issues] == ["missing_number"]


def test_unsupported_row():
    rule, issues, _ = row_to_rule(_row("unsupported", "make the trucks greener"), DATA, "make the trucks greener")
    assert rule is None and issues[0]["kind"] == "unsupported"
