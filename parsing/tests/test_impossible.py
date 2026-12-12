"""T5: impossible rules -> decline; lost-sales limits below the unavoidable -> question with the lead-time map.
Invented scenarios, offline, on the real data."""

import pytest

from conftest import DB
from parsing.deps import rules
from parsing.impossible import earliest_weeks, impossible_answer, lost_sales_answer

HOUSEHOLD = [25, 26, 27, 28, 29, 30]
DRINKS = [7, 8, 9, 10, 11, 12]
PERSONAL_CARE = [19, 20, 21, 22, 23, 24]


@pytest.fixture(scope="module")
def data():
    return rules.load_data(DB)


def _stock_min(products, days, category):
    return {"type": "stock_min", "scope": {"products": products, "selector": {"category": [category]}},
            "params": {"days": days}}


def _lost(products, max_units=0, weeks=None, share=None):
    prm = {"max_share": share} if share is not None else {"max_units": max_units}
    return {"type": "lost_sales_max", "scope": {"products": products, "weeks": weeks,
                                                "selector": {"category": ["Personal Care"]}}, "params": prm}


# ---------------------------------------------------------------- impossible_answer

def test_household_stock_over_capacity_declines(data):
    # "Keep 120 days of stock for every household product." 120 days of Household alone fits (rules.impossible_reason
    # first fails at 270 days: 81,060 units in Munich vs 81,000), so the scenario uses 300 days.
    out = impossible_answer([_stock_min(HOUSEHOLD, 300, "Household")], [], data)
    assert out is not None
    text, cause = out
    assert cause["kind"] == "impossible" and cause["products"] == HOUSEHOLD
    assert "91,609" in text and "86,000" in text  # units needed vs capacity
    assert "Hamburg" in cause["mention"] and all(m in text for m in cause["mention"])
    assert cause["evidence"] in text
    assert "household" in text


def test_120_days_household_impossible_with_active_rule(data):
    # "Keep 120 days of stock for every household product" with an active 40-day minimum for every other product:
    # each fits alone, together they need 89,955 units in Hamburg (capacity 86,000).
    active = [{"type": "stock_min", "scope": {"products": list(range(1, 25))}, "params": {"days": 40}}]
    out = impossible_answer([_stock_min(HOUSEHOLD, 120, "Household")], active, data)
    assert out is not None
    text, cause = out
    assert "89,955" in text and "86,000" in text and cause["mention"] == ["Hamburg"]


def test_active_rules_already_impossible_give_none(data):
    # 60 days of everything is already over capacity: the new rule is not the cause, so no decline for it.
    active = [{"type": "stock_min", "scope": {"products": None}, "params": {"days": 60}}]
    assert rules.impossible_reason(active, data) is not None
    assert impossible_answer([_stock_min(HOUSEHOLD, 120, "Household")], active, data) is None


def test_drinks_20_days_possible(data):
    assert impossible_answer([_stock_min(DRINKS, 20, "Drinks")], [], data) is None


# ---------------------------------------------------------------- earliest_weeks

def test_earliest_weeks_agree_with_first_arrival_week(data):
    for e in earliest_weeks(data, sorted(data["products"])):
        assert e["week"] == rules.first_arrival_week(data, e["product"])
        assert e["name"] == data["products"][e["product"]]["name"]
        if e["week"] is None:
            assert e["supplier"] is None
        else:
            assert e["week"] == 1 + e["lead_time_weeks"]
            assert e["supplier"] in {s["name"] for s in data["suppliers"].values()}


def test_earliest_weeks_no_lane():
    data = {"products": {1: {"name": "X"}}, "suppliers": {1: {"name": "S"}},
            "lanes": {(1, 1): {"price": 1, "lead_time_weeks": None, "min_order_quantity": 1}}}
    assert earliest_weeks(data, [1]) == [{"product": 1, "name": "X", "week": None, "supplier": None,
                                          "lead_time_weeks": None}]


# ---------------------------------------------------------------- lost_sales_answer

def test_no_lost_sales_personal_care_asks_with_map(data):
    rule = _lost(PERSONAL_CARE)
    out = lost_sales_answer(rule, data)
    assert out is not None
    text, cause, pending = out
    assert text.startswith("No lost sales on personal care products isn't possible in the first weeks")
    assert text.rstrip().endswith("Should the limit apply from those weeks?")
    for e in earliest_weeks(data, PERSONAL_CARE):
        line = f"{e['name']}: from week {e['week']} ({e['supplier']}, {e['lead_time_weeks']}-week lead time)"
        assert line in text
        assert e["name"] in cause["mention"]
    assert cause["kind"] == "impossible" and cause["products"] == PERSONAL_CARE
    assert f"{rules.min_lost_sales(data, PERSONAL_CARE):,}" in cause["evidence"]

    assert pending["literal_ops"] == [{"op": "add", "rule": rule}]
    per, latest = pending["options"]
    assert per["label"] == "from each product's first possible week"
    first = {e["product"]: e["week"] for e in earliest_weeks(data, PERSONAL_CARE)}
    covered = []
    for op in per["ops"]:
        r = op["rule"]
        wk = {first[p] for p in r["scope"]["products"]}
        assert len(wk) == 1 and r["scope"]["weeks"] == list(range(wk.pop(), 14))
        covered += r["scope"]["products"]
    assert sorted(covered) == PERSONAL_CARE
    assert len(per["ops"]) == len(set(first.values()))
    w = max(first.values())
    assert latest["label"].startswith(f"from week {w} for all")
    assert latest["ops"][0]["rule"]["scope"]["weeks"] == list(range(w, 14))
    for opt in pending["options"]:
        for op in opt["ops"]:
            r = op["rule"]
            assert op["op"] == "add"
            assert rules.validate_rule(r, data) == []
            assert r["description"] == rules.describe(r) and r["label"] == rules.label_of(r)
            assert r["params"] == {"max_units": 0}
            assert r["scope"].get("selector")
            assert rules.min_lost_sales(data, r["scope"]["products"], None, r["scope"]["weeks"]) == 0


def test_no_lost_sales_from_week_6_possible_or_asks(data):
    weeks = list(range(6, 14))
    rule = _lost(PERSONAL_CARE, weeks=weeks)
    if rules.min_lost_sales(data, PERSONAL_CARE, None, weeks) == 0:
        assert lost_sales_answer(rule, data) is None
    else:  # some product can't arrive by week 6: still a question
        assert lost_sales_answer(rule, data) is not None


def test_share_limit_and_truncated_map(data):
    rule = {"type": "lost_sales_max", "scope": {"products": None}, "params": {"max_share": 0.0}}
    out = lost_sales_answer(rule, data)
    assert out is not None
    text, _, pending = out
    assert "and 20 more" in text and "0% of the forecast" in text
    for opt in pending["options"]:
        for op in opt["ops"]:
            assert rules.validate_rule(op["rule"], data) == []


def test_reachable_limit_and_other_types_give_none(data):
    big = rules.min_lost_sales(data, PERSONAL_CARE)
    assert lost_sales_answer(_lost(PERSONAL_CARE, max_units=big), data) is None
    assert lost_sales_answer(_stock_min(DRINKS, 20, "Drinks"), data) is None
