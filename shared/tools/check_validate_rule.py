"""Regression checks for rules.validate_rule: rules that used to pass and then crashed checker.py or silently
changed meaning (docs/contract-review.md, findings H1-H3). Run from the repo root:
    python shared/tools/check_validate_rule.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rules as R  # noqa: E402

S = lambda **k: {"suppliers": None, "products": None, "warehouses": None, "weeks": None, **k}  # noqa: E731
MUST_FAIL = {
    "supplier filter on a stock rule (became every product)": {"type": "stock_min", "scope": S(suppliers=[1]), "params": {"days": 30}},
    "supplier filter on lost sales (became every product)": {"type": "lost_sales_max", "scope": S(suppliers=[1]), "params": {"max_units": 0}},
    "week 14 (checker KeyError)": {"type": "stock_min", "scope": S(products=[8], weeks=[14]), "params": {"units": 10}},
    "unknown product id": {"type": "stock_min", "scope": S(products=[99]), "params": {"units": 10}},
    "empty list (selects nothing)": {"type": "stock_min", "scope": S(products=[]), "params": {"days": 5}},
    "negative cap": {"type": "line_max", "scope": S(suppliers=[1]), "params": {"max_units": -1}},
    "negative surcharge": {"type": "surcharge", "scope": S(), "params": {"measure": "orders", "amount": -50}},
    "unknown change kind (dropped silently)": {"type": "data_change", "scope": S(), "params": {"changes": {"order_cost": [{"supplier": 1}]}}},
    "price on a lane that does not exist (checker KeyError)": {"type": "data_change", "scope": S(), "params": {"changes": {"price": [{"supplier": 1, "product": 30, "price": 5}]}}},
}
MUST_PASS = {
    "supplier-wide lead time": {"type": "data_change", "scope": S(), "params": {"changes": {"lead_time": [{"supplier": 1, "product": None, "lead_time_weeks": 8}]}}},
    "price cut": {"type": "data_change", "scope": S(), "params": {"changes": {"price_pct": [{"supplier": 6, "product": None, "pct": -5}]}}},
    "closure": {"type": "line_max", "scope": S(suppliers=[5], weeks=[4, 5, 6]), "params": {"max_units": 0, "unless_days_below": None}},
}
data = R.load_data(R.DEFAULT_DB)
bad = 0
for name, rule in MUST_FAIL.items():
    probs = R.validate_rule(rule, data)
    print(("ok   " if probs else "MISS ") + name + (f": {probs[0]}" if probs else ""))
    bad += not probs
for name, rule in MUST_PASS.items():
    probs = R.validate_rule(rule, data)
    print(("ok   " if not probs else "FAIL ") + name + (f": {probs}" if probs else ""))
    bad += bool(probs)

# ---- v0.5 behaviour (docs/contract-review.md M1, M2, L1, M3)
def expect(name, ok, detail=""):
    global bad
    print(("ok   " if ok else "FAIL ") + name + (f": {detail}" if detail and not ok else ""))
    bad += not ok


lanes = lambda d, s: {p: ln["lead_time_weeks"] for (ss, p), ln in d["lanes"].items() if ss == s}  # noqa: E731
every_week = {"type": "sum_limit", "scope": S(suppliers=[2]), "params": {"measure": "orders", "op": ">=", "value": 1, "per": ["week"]}}
expect("'order from Brenkhof every week' counts only weeks 1-11 (2-week lead time)",
       [c["weeks"] for c in R.rule_to_checks(every_week, data)] == [[w] for w in range(1, 12)])
delta = {"type": "data_change", "scope": S(), "params": {"changes": {"lead_time_delta": [{"supplier": 2, "product": None, "weeks_delta": 1}]}}}
expect("lead_time_delta +1 on Brenkhof gives 3 weeks on every lane", set(lanes(R.apply_rule_changes(data, [delta]), 2).values()) == {3})
wide = {"type": "data_change", "scope": S(), "params": {"changes": {"lead_time": [{"supplier": 5, "product": None, "lead_time_weeks": 4}]}}}
expect("supplier-wide lead time does not fill the missing Body Lotion lead time", lanes(R.apply_rule_changes(data, [wide]), 5)[21] is None)
cost = {"type": "cost_max", "scope": S(), "params": {"max_cost": 280000}}
expect("cost_max is valid and becomes a checker cost_max check",
       not R.validate_rule(cost, data) and R.rule_to_checks(cost, data) == [{"type": "cost_max", "value": 280000}])
expect("cost_max with a scope is rejected", bool(R.validate_rule(dict(cost, scope=S(suppliers=[1])), data)))
known = {(x["entity"], tuple(x["id"]), x["field"]) for x in R.suspect_values(data)}
expect("suspect_values finds the five known data problems", known == {
    ("lane", (5, 21), "lead_time_weeks"), ("lane", (6, 27), "price"), ("supplier", (3,), "country"),
    ("supplier", (4,), "country"), ("product", (29,), "shelf_life_days")}, str(known))
try:
    import json
    import jsonschema
    schema = json.load(open(os.path.join(os.path.dirname(__file__), "..", "schema", "rule.schema.json")))
    def schema_ok(rule):
        try:
            jsonschema.validate(R.to_wire(rule), schema)
            return True
        except jsonschema.ValidationError:
            return False
    expect("schema rejects a supplier filter on stock_min", not schema_ok(MUST_FAIL["supplier filter on a stock rule (became every product)"]))
    expect("schema accepts cost_max and lead_time_delta", schema_ok(cost) and schema_ok(delta))
except ImportError:
    print("skip schema checks (pip install jsonschema)")

print("ALL VALIDATION CHECKS HOLD" if not bad else f"{bad} PROBLEMS")
sys.exit(bool(bad))
