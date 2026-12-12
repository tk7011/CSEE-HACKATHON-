"""Value rows for every data_change kind (CONTRACT §2), invented scenarios. A relative change keeps the planner's
own number; its effect on the data must equal the absolute values (rules.apply_rule_changes)."""

import json
from dataclasses import dataclass

from conftest import DB
from parsing.deps import rules
from parsing.ground import change_problems
from parsing.parse import parse
from parsing.prompt import _change, _row, _table
from parsing.resolve import change_to_rule

DATA = rules.load_data(DB)


@dataclass
class Result:
    data: object


def fake(t):
    return lambda *a, **k: Result(json.loads(json.dumps(t)))


def rule_of(*changes, quote="x"):
    r, issues, _ = change_to_rule(_row("data_change", quote, changes=list(changes)), DATA)
    assert not issues, issues
    return r


def capacity(data, w, wk):
    return rules.checker.capacity_in_week(data["warehouses"][w], wk)


def test_only_half_of_munich_is_available_in_weeks_3_to_5():
    msg = "Munich gets new shelves in weeks 3 to 5; only half of the space, 50%, can be used then."
    row = _row("data_change", "Munich gets new shelves in weeks 3 to 5; only half of the space, 50%, can be used then",
               changes=[_change("capacity_pct", warehouse="Munich", weeks=[3, 4, 5], value=50, change="remaining")])
    assert change_problems(row, row["quote"], msg) == []
    out = parse(msg, [], [], DB, _call=fake(_table([row])))
    assert out["type"] == "proposal", out
    after = rules.apply_rule_changes(DATA, [out["ops"][0]["rule"]])
    for wk in (3, 4, 5):
        assert capacity(after, 2, wk) == capacity(DATA, 2, wk) // 2
    assert capacity(after, 2, 6) == capacity(DATA, 2, 6)
    assert capacity(after, 1, 4) == capacity(DATA, 1, 4)


def test_week_between_the_ends_needs_a_range_word():
    row = _row("data_change", "Munich in weeks 3 and 5 at 50%",
               changes=[_change("capacity_pct", warehouse="Munich", weeks=[3, 4, 5], value=50, change="remaining")])
    assert any("weeks = 4" in p for p in change_problems(row, row["quote"], "Munich"))


def test_capacity_in_units():
    r = rule_of(_change("capacity", warehouse="Hamburg", weeks=[2], value=50000))
    assert r["params"]["changes"]["capacity"] == [{"warehouse": 1, "week": 2, "capacity": 50000}]


def test_demand_up_by_a_fifth_in_munich():
    r = rule_of(_change("demand_pct", product="Iced Green Tea 500 ml", warehouse="Munich", weeks=[6, 7], value=20,
                        change="up"))
    after = rules.apply_rule_changes(DATA, [r])
    p = 9
    assert after["demand"][(p, 2, 6)] == round(DATA["demand"][(p, 2, 6)] * 1.2)
    assert after["demand"][(p, 1, 6)] == DATA["demand"][(p, 1, 6)]


def test_price_down_and_lead_time_longer_for_a_whole_supplier():
    r = rule_of(_change("price_pct", supplier="Brenkhof Produktion", product="Oat Drink 1 l", value=10, change="down"),
                _change("lead_time_delta", supplier="Lotavana Foods", value=1, change="up"))
    ch = r["params"]["changes"]
    assert ch["price_pct"][0]["pct"] == -10 and ch["lead_time_delta"][0]["weeks_delta"] == 1
    after = rules.apply_rule_changes(DATA, [r])
    lot = [k for k in DATA["lanes"] if k[0] == 1 and DATA["lanes"][k]["lead_time_weeks"] is not None]
    assert all(after["lanes"][k]["lead_time_weeks"] == DATA["lanes"][k]["lead_time_weeks"] + 1 for k in lot)


def test_new_lane():
    r = rule_of(_change("lane", supplier="Castorella Alimentos", product="Shampoo 300 ml", price=1.8,
                        lead_time_weeks=2, min_order_quantity=200))
    assert r["params"]["changes"]["lane"] == [{"supplier": 6, "product": 19, "price": 1.8, "lead_time_weeks": 2,
                                                "min_order_quantity": 200}]


def test_percent_without_direction_asks():
    _, issues, _ = change_to_rule(_row("data_change", "x", changes=[
        _change("capacity_pct", warehouse="Hamburg", value=40)]), DATA)
    assert issues and issues[0]["kind"] == "missing_number"
