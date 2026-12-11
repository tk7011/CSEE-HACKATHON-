"""Shared rule helpers: the one place that turns a rule's words into numbers.

Part of the shared contract (CONTRACT.md); change only via the contract process in AGENTS.md. Standard library + the kit's tests/checker.py.

- validate_rule(rule)              -> list of problems ([] = valid)
- load_data(db_path)               -> same dict as tests/checker.py load_data
- apply_rule_changes(data, rules)  -> data with all data_change rules applied
- days_to_units(data, p, w, days, kind)  -> exact unit threshold (README "days of stock")
- first_arrival_week(data, p)      -> first week a new order of product p can arrive
- rule_to_checks(rule, data)       -> checker.py checks for this rule (lets anyone grade a plan locally)
- data_changes_of(rules)           -> merged checker data_changes dict
- find_conflicts(new_rule, active_rules, data) -> ids of active rules that contradict new_rule

The solver should use days_to_units / first_arrival_week so its constraints use
exactly the numbers that the checker grades against.
"""

from __future__ import annotations

import copy
import math
import os
import sys

_KIT_TESTS = os.path.join(os.path.dirname(__file__), "..", "tests")
sys.path.insert(0, os.path.abspath(_KIT_TESTS))
import checker  # noqa: E402  (tests/checker.py from the kit)

WEEKS = list(range(1, 14))

RULE_TYPES = {
    "stock_min",            # safety / minimum stock at END of week  -> end_stock_min
    "stock_max_on_arrival", # max stock at START of week, only in weeks with a new arrival -> start_stock_max_on_arrival
    "line_max",             # cap (0 = ban) per order line, optional "unless low stock" exception -> line_max
    "sum_limit",            # total quantity / spend / number of orders over a selection -> sum
    "multiple_of",          # each order line a multiple of N -> multiple
    "order_size_min",       # each order (supplier x warehouse x week) has >= N units -> order_size_min
    "lost_sales_max",       # lost sales of a selection <= N units -> lost_sales_max
    "data_change",          # changes a value in the data (price, lead time, MOQ, capacity, demand, lane, attribute)
}

SCOPE_KEYS = ("suppliers", "products", "warehouses", "weeks")


# ---------------------------------------------------------------- validation

def validate_rule(rule: dict) -> list[str]:
    p = []
    if rule.get("type") not in RULE_TYPES:
        return [f"unknown type {rule.get('type')!r}"]
    scope = rule.get("scope", {})
    for key in scope:
        if key not in SCOPE_KEYS:
            p.append(f"unknown scope key {key!r}")
        elif scope[key] is not None and not (isinstance(scope[key], list) and all(isinstance(x, int) for x in scope[key])):
            p.append(f"scope.{key} must be null or a list of ints")
    prm = rule.get("params", {})
    t = rule["type"]
    if t in ("stock_min", "stock_max_on_arrival"):
        if ("days" in prm) == ("units" in prm):
            p.append("give exactly one of params.days / params.units")
    elif t == "line_max":
        if not isinstance(prm.get("max_units"), int):
            p.append("params.max_units (int) required")
    elif t == "sum_limit":
        if prm.get("measure") not in ("quantity", "spend", "orders"):
            p.append("params.measure must be quantity|spend|orders")
        if prm.get("op") not in ("<=", ">="):
            p.append("params.op must be <= or >=")
        if not isinstance(prm.get("value"), (int, float)):
            p.append("params.value required")
    elif t == "multiple_of":
        if not isinstance(prm.get("multiple"), int) or prm["multiple"] < 1:
            p.append("params.multiple (int >= 1) required")
    elif t == "order_size_min":
        if not isinstance(prm.get("min_units"), int):
            p.append("params.min_units required")
    elif t == "lost_sales_max":
        if not isinstance(prm.get("max_units"), int):
            p.append("params.max_units required")
    elif t == "data_change":
        if not isinstance(prm.get("changes"), dict):
            p.append("params.changes (checker data_changes format) required")
    return p


# ---------------------------------------------------------------- data

def load_data(db_path: str) -> dict:
    return checker.load_data(db_path)


def data_changes_of(rules: list[dict]) -> dict:
    """Merge the changes of all data_change rules, in rule order (later wins)."""
    merged: dict[str, list] = {}
    for rule in rules:
        if rule["type"] == "data_change":
            for kind, items in rule["params"]["changes"].items():
                merged.setdefault(kind, []).extend(items)
    return merged


def apply_rule_changes(data: dict, rules: list[dict]) -> dict:
    """Checker kinds (lane, price, lead_time, min_order_quantity, demand, capacity) plus
    'attribute' fixes (e.g. a supplier's country) that only matter for scoping."""
    changes = data_changes_of(rules)
    attrs = changes.pop("attribute", [])
    data = checker.apply_changes(data, changes)
    if attrs:
        data = copy.deepcopy(data)
        for a in attrs:  # {"entity": "supplier", "id": 3, "field": "country", "value": "Vietnam"}
            data[a["entity"] + "s"][a["id"]][a["field"]] = a["value"]
    return data


def forecast_total(data: dict, product: int, warehouse: int) -> int:
    return sum(data["demand"].get((product, warehouse, w), 0) for w in data["weeks"])


def days_to_units(data: dict, product: int, warehouse: int, days: float, kind: str) -> int:
    """README: S units have at least N days when S * 91 >= N * (sum of 13 weekly forecasts).

    kind="min"  : smallest S with >= N days        -> stock_min threshold
    kind="max"  : largest S with <= N days         -> stock_max threshold
    kind="below": "less than N days" <=> S < this  -> line_max unless_start_stock_below
    """
    x = days * forecast_total(data, product, warehouse) / (len(data["weeks"]) * 7)
    x = round(x, 9)
    if kind in ("min", "below"):
        return math.ceil(x)
    if kind == "max":
        return math.floor(x)
    raise ValueError(kind)


def first_arrival_week(data: dict, product: int) -> int | None:
    """First week in which a new order of the product can arrive: 1 + smallest known lead time."""
    lts = [lane["lead_time_weeks"] for (s, p), lane in data["lanes"].items() if p == product and lane["lead_time_weeks"] is not None]
    return 1 + min(lts) if lts else None


def _sel(scope: dict, key: str, universe) -> list[int]:
    v = scope.get(key)
    return sorted(universe) if v is None else list(v)


# ---------------------------------------------------------------- rule -> checker checks

def rule_to_checks(rule: dict, data: dict) -> list[dict]:
    """The checks tests/checker.py would grade this rule with. `data` must already have
    the active data_change rules applied (apply_rule_changes)."""
    t, s, prm = rule["type"], rule.get("scope", {}), rule.get("params", {})
    products = _sel(s, "products", data["products"])
    warehouses = _sel(s, "warehouses", data["warehouses"])
    weeks = _sel(s, "weeks", data["weeks"])
    suppliers = s.get("suppliers")

    if t in ("stock_min", "stock_max_on_arrival"):
        items = []
        for p in products:
            start = first_arrival_week(data, p)
            if start is None:
                continue
            for w in warehouses:
                if "units" in prm:
                    units = prm["units"]
                else:
                    units = days_to_units(data, p, w, prm["days"], "min" if t == "stock_min" else "max")
                for wk in weeks:
                    if wk >= start:
                        items.append([p, w, wk, units])
        return [{"type": "end_stock_min" if t == "stock_min" else "start_stock_max_on_arrival", "items": items}]

    if t == "line_max":
        items = []
        unless = prm.get("unless_days_below")
        for (sup, p), lane in sorted(data["lanes"].items()):
            if suppliers is not None and sup not in suppliers:
                continue
            if p not in products:
                continue
            for w in warehouses:
                for wk in weeks:
                    lt = lane["lead_time_weeks"]
                    if lt is not None and wk + lt > data["weeks"][-1]:
                        continue  # no order possible there anyway
                    below = days_to_units(data, p, w, unless, "below") if unless is not None else None
                    items.append([sup, p, w, wk, prm["max_units"], below])
        return [{"type": "line_max", "items": items}]

    if t == "sum_limit":
        return [{"type": "sum", "measure": prm["measure"], "suppliers": suppliers, "products": s.get("products"),
                 "warehouses": s.get("warehouses"), "weeks": s.get("weeks"), "op": prm["op"],
                 "value": prm["value"], "penalty": prm.get("penalty_per_unit")}]
    if t == "multiple_of":
        return [{"type": "multiple", "suppliers": suppliers, "products": s.get("products"),
                 "warehouses": s.get("warehouses"), "weeks": s.get("weeks"), "multiple": prm["multiple"]}]
    if t == "order_size_min":
        return [{"type": "order_size_min", "suppliers": suppliers, "products": s.get("products"),
                 "warehouses": s.get("warehouses"), "weeks": s.get("weeks"), "value": prm["min_units"]}]
    if t == "lost_sales_max":
        return [{"type": "lost_sales_max", "products": s.get("products"), "warehouses": s.get("warehouses"),
                 "weeks": s.get("weeks"), "value": prm["max_units"]}]
    if t == "data_change":
        return []  # graded through the changed data (and cost), not a check of its own
    raise ValueError(t)


def check_plan(db_path: str, orders: list, rules: list[dict]) -> dict:
    """Grade a plan locally against our own rule JSON (no case file needed)."""
    base = load_data(db_path)
    data = apply_rule_changes(base, rules)
    graded = [{"rule": r.get("id", f"R{i+1}"), "checks": rule_to_checks(r, data)} for i, r in enumerate(rules)]
    changes = data_changes_of(rules)
    changes.pop("attribute", None)
    return checker.check_plan(base, orders, graded, changes)


# ---------------------------------------------------------------- conflicts

def find_conflicts(new_rule: dict, active_rules: list[dict], data: dict) -> list[str]:
    """Deterministic contradiction test for the common case: a stock minimum above a stock
    maximum for the same product, warehouse and week. Extend as new rule pairs come up."""
    def bounds(rule):
        out = {}
        for c in rule_to_checks(rule, data):
            if c["type"] in ("end_stock_min", "start_stock_max_on_arrival"):
                for p, w, wk, u in c["items"]:
                    out[p, w, wk] = u
        return out

    if new_rule["type"] not in ("stock_min", "stock_max_on_arrival"):
        return []
    new_b = bounds(new_rule)
    hits = []
    for r in active_rules:
        if r["type"] not in ("stock_min", "stock_max_on_arrival") or r["type"] == new_rule["type"]:
            continue
        mins, maxs = (new_b, bounds(r)) if new_rule["type"] == "stock_min" else (bounds(r), new_b)
        if any(k in maxs and mins[k] > maxs[k] for k in mins):
            hits.append(r.get("id"))
    return hits


def impossible_reason(rules: list[dict], data: dict) -> str | None:
    """Cheap pre-check before calling the solver: do the stock minimums alone exceed a
    warehouse's capacity in some week? (ex-13: 90 days of every product.)"""
    need: dict[tuple[int, int, int], int] = {}
    for r in rules:
        if r["type"] == "stock_min":
            for c in rule_to_checks(r, data):
                for p, w, wk, u in c["items"]:
                    need[p, w, wk] = max(need.get((p, w, wk), 0), u)
    for w, wh in data["warehouses"].items():
        for wk in data["weeks"]:
            total = sum(u for (p, ww, k), u in need.items() if ww == w and k == wk)
            cap = checker.capacity_in_week(wh, wk)
            if total > cap:
                return (f"The stock minimums need {total:,} units in {wh['name']} at the end of week {wk}, "
                        f"but its capacity is {cap:,} units.")
    return None
