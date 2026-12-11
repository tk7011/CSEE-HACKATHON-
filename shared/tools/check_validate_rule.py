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
print("ALL VALIDATION CHECKS HOLD" if not bad else f"{bad} PROBLEMS")
sys.exit(bool(bad))
