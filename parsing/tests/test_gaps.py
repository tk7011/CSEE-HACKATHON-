"""parsing/gaps.py: data gaps a rule depends on, and no false alarms on clear rules (offline, real data)."""

import copy

import pytest

from conftest import DB, FIXTURES
from parsing import gaps as G
from parsing.deps import rules

DATA = rules.load_data(DB)
SUP = {s["name"]: i for i, s in DATA["suppliers"].items()}
PROD = {p["name"]: i for i, p in DATA["products"].items()}


def stored_rule(type_, params, selector=None, suppliers=None, products=None, warehouses=None, weeks=None, data=DATA):
    scope = {"suppliers": suppliers, "products": products, "warehouses": warehouses, "weeks": weeks}
    if selector:
        ids, problems = rules.resolve_selector(selector, data)
        assert not problems, problems
        for k in ("products", "suppliers", "warehouses"):
            if ids[k] is not None:
                scope[k] = ids[k]
        scope["selector"] = selector
    return {"type": type_, "description": "test", "scope": scope, "params": params}


def gaps_of(rule, data=DATA):
    return G.gaps_for(rule, data, G.known_gaps(data, DB if data is DATA else None))


# ---------------------------------------------------------------- invented scenarios

def test_vietnam_stock_names_mekoralis_country():
    rule = stored_rule("stock_min", {"days": 21}, {"product_supplier_country": ["Vietnam"]})
    items = gaps_of(rule)
    assert [(i["name"], i["field"]) for i in items] == [("Mekoralis Trading", "country")]
    text, cause, missing = G.gap_answer(items)
    assert "Mekoralis Trading" in text and "country" in text and "Vietnam" in text
    assert cause["kind"] == "missing_value" and cause["field"] == "Supplier.Country"
    assert cause["suppliers"] == [SUP["Mekoralis Trading"]]
    assert cause["evidence"] == "Supplier.Country is empty for Mekoralis Trading"
    assert missing == [{"entity": "supplier", "id": SUP["Mekoralis Trading"], "field": "country"}]


def test_body_lotion_only_from_wiszelka_needs_lane_lead_time():
    bl = PROD["Body Lotion 250 ml"]
    others = sorted(s for (s, p) in DATA["lanes"] if p == bl and s != SUP["Wiszelka Partners"])
    rule = stored_rule("line_max", {"max_units": 0, "unless_days_below": None}, suppliers=others, products=[bl])
    items = gaps_of(rule)
    assert [(i["id"], i["field"]) for i in items] == [([SUP["Wiszelka Partners"], bl], "lead_time_weeks")]
    assert items[0]["name"] == "Wiszelka Partners → Body Lotion 250 ml"
    text, cause, missing = G.gap_answer(items)
    for m in cause["mention"]:
        assert m in text
    assert {"Wiszelka Partners", "Body Lotion 250 ml", "lead time"} <= set(cause["mention"])
    assert cause["field"] == "Supplier_Product.LeadTimeWeeks"
    assert missing == [{"entity": "lane", "id": [SUP["Wiszelka Partners"], bl], "field": "lead_time_weeks"}]


@pytest.mark.parametrize("measure", ["spend", "orders"])
def test_castorella_order_cost_blanked_copy_is_a_gap(measure):
    data = copy.deepcopy(DATA)
    cas = SUP["Castorella Alimentos"]
    data["suppliers"][cas]["order_cost"] = None
    rule = stored_rule("sum_limit", {"measure": measure, "op": "<=", "value": 5000, "penalty_per_unit": None,
                                     "per": ["week"]},
                       {"supplier_names": ["Castorella Alimentos"]}, data=data)
    items = gaps_of(rule, data)
    assert ("Castorella Alimentos", "order_cost") in [(i["name"], i["field"]) for i in items]
    text, cause, _ = G.gap_answer([i for i in items if i["field"] == "order_cost"])
    assert "Castorella Alimentos" in text and "order cost" in text
    assert cause["field"] == "Supplier.OrderCost"
    # the same rule on the real data has no order-cost gap
    assert all(i["field"] != "order_cost" for i in gaps_of(rule))


def test_drinks_twenty_days_no_gap():
    assert gaps_of(stored_rule("stock_min", {"days": 20}, {"category": ["Drinks"]})) == []


def test_siamelle_th_is_thailand_not_a_gap():
    siam = SUP["Siamelle Naturals"]
    assert all(not (g["entity"] == "supplier" and g["id"] == siam) for g in G.known_gaps(DATA, DB))
    names = sorted(DATA["products"][p]["name"] for (s, p) in DATA["lanes"] if s == siam)
    rule = stored_rule("stock_min", {"days": 30},
                       {"product_supplier_country": ["Thailand"], "product_names": names})
    assert all(i["id"] != siam for i in gaps_of(rule) if i["entity"] == "supplier")


def test_ex11_turn0_on_original_data_names_mekoralis():
    rule = stored_rule("stock_min", {"days": 45}, {"product_supplier_country": ["Thailand"]})
    items = gaps_of(rule)
    assert [(i["name"], i["field"]) for i in items] == [("Mekoralis Trading", "country")]
    excl = stored_rule("stock_min", {"days": 20}, {"exclude": {"product_supplier_country": ["Thailand"]}})
    assert [i["name"] for i in gaps_of(excl)] == ["Mekoralis Trading"]


def test_gap_elsewhere_does_not_matter():
    # Wiszelka's whole range in weeks 4-6 and multiples of 100: neither needs the Body Lotion lead time
    w = SUP["Wiszelka Partners"]
    assert gaps_of(stored_rule("line_max", {"max_units": 0, "unless_days_below": None}, suppliers=[w],
                               weeks=[4, 5, 6])) == []
    assert gaps_of(stored_rule("multiple_of", {"multiple": 100}, suppliers=[w])) == []
    # Surface Cleaner's 195 € lane: spend over all suppliers still has the cheap lane
    sc = PROD["Surface Cleaner 750 ml"]
    assert gaps_of(stored_rule("sum_limit", {"measure": "spend", "op": "<=", "value": 9e4, "penalty_per_unit": None},
                               products=[sc])) == []


def test_spend_on_the_wrong_price_lane_is_a_wrong_value():
    cas, sc = SUP["Castorella Alimentos"], PROD["Surface Cleaner 750 ml"]
    rule = stored_rule("sum_limit", {"measure": "spend", "op": "<=", "value": 500, "penalty_per_unit": None},
                       suppliers=[cas], products=[sc])
    items = gaps_of(rule)
    assert [(i["id"], i["field"]) for i in items] == [([cas, sc], "price")]
    text, cause, _ = G.gap_answer(items)
    assert cause["kind"] == "wrong_value" and "195" in text and "Surface Cleaner 750 ml" in text


def test_new_supplier_gap():
    item = G.new_supplier_gap("Kokoya Ltd")
    text, cause, missing = G.gap_answer([item])
    assert "Kokoya Ltd" in text and "lead time" in text and "order cost" in text and "price" in text
    assert cause["kind"] == "missing_value" and "Kokoya Ltd" in cause["mention"]
    assert missing[0]["name"] == "Kokoya Ltd" and missing[0]["id"] is None


def test_known_gaps_drops_fixed_country_and_caches():
    fix = {"type": "data_change", "scope": {"suppliers": None, "products": None, "warehouses": None, "weeks": None},
           "params": {"changes": {"attribute": [{"entity": "supplier", "id": SUP["Mekoralis Trading"],
                                                 "field": "country", "value": "Vietnam"}]}}}
    fixed = rules.apply_rule_changes(DATA, [fix])
    assert any(g["field"] == "country" for g in G.known_gaps(DATA, DB))
    assert not any(g["field"] == "country" for g in G.known_gaps(fixed, DB))
    assert G.known_gaps(DATA, DB) == G.known_gaps(DATA, DB)


# ---------------------------------------------------------------- no false alarms on the kit's proposals

def _proposal_turns():
    for case, spec in FIXTURES.items():
        for i, turn in enumerate(spec["turns"]):
            if turn.get("expect") == "proposal" and turn.get("ops"):
                yield case, i


@pytest.mark.parametrize("case,turn", list(_proposal_turns()))
def test_no_false_alarms_on_fixture_proposals(case, turn):
    turns = FIXTURES[case]["turns"]
    changes = [o["rule"] for t in turns[: turn + 1] for o in t.get("ops", [])
               if o.get("op") == "add" and o["rule"]["type"] == "data_change"]
    data = rules.apply_rule_changes(DATA, changes)
    known = G.known_gaps(data, DB)
    for op in turns[turn]["ops"]:
        if op.get("op") == "add":
            assert G.gaps_for(op["rule"], data, known) == [], (case, turn, op["rule"]["description"])


def _ban(weeks):
    return {"type": "line_max", "scope": {"suppliers": [2], "products": [21], "warehouses": None, "weeks": weeks,
            "selector": {"supplier_names": ["Brenkhof Produktion"], "product_names": ["Body Lotion 250 ml"]}},
            "params": {"max_units": 0}}


def test_a_ban_to_the_end_of_the_plan_needs_the_other_lane():
    # live x-311 (invented here): from week 3 on, no Body Lotion from Brenkhof -> only Wiszelka, no lead time
    items = G.gaps_for(_ban(list(range(3, 14))), DATA, G.known_gaps(DATA))
    assert items and items[0]["name"] == "Wiszelka Partners → Body Lotion 250 ml"


def test_a_temporary_ban_does_not_need_the_other_lane():
    assert G.gaps_for(_ban([3, 4, 5]), DATA, G.known_gaps(DATA)) == []
