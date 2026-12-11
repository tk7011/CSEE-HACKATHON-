"""Shared rule helpers: the one place that turns a rule's words into numbers.

Part of the shared contract (CONTRACT.md v0.3; plain-language guide: docs/RULE_MANUAL.md); change only via the contract process in AGENTS.md. Standard library + the kit's tests/checker.py.

- validate_rule(rule)              -> list of problems ([] = valid)
- load_data(db_path)               -> same dict as tests/checker.py load_data
- apply_rule_changes(data, rules)  -> data with all data_change rules applied
- days_to_units(data, p, w, days, kind)  -> exact unit threshold (README "days of stock")
- first_arrival_week(data, p)      -> first week a new order of product p can arrive
- rule_to_checks(rule, data)       -> checker.py checks for this rule (lets anyone grade a plan locally)
- data_changes_of(rules)           -> merged data_changes as stored (may hold relative kinds)
- absolute_changes(base, rules)    -> merged checker data_changes, relative kinds computed (for checker.check_plan)
- find_conflicts(new_rule, active_rules, data) -> ids of active rules that contradict new_rule
- impossible_reason(rules, data)   -> why no plan can satisfy the rules alone, or None
- min_lost_sales(data, p, w, wk)   -> lost sales that no plan can avoid
- week_of_date, weeks_overlapping, month_of_week, MONTH_WEEKS -> README calendar (v0.3)

The solver should use days_to_units / first_arrival_week so its constraints use
exactly the numbers that the checker grades against.
"""

from __future__ import annotations

import copy
import math
import os
import sqlite3
import sys
from datetime import date, timedelta

_KIT_TESTS = os.path.join(os.path.dirname(__file__), "..", "tests")
sys.path.insert(0, os.path.abspath(_KIT_TESTS))
import checker  # noqa: E402  (tests/checker.py from the kit)

WEEKS = list(range(1, 14))
DEFAULT_DB = os.environ.get("DB_PATH") or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "db.sqlite"))

# ---------------------------------------------------------------- calendar (README "Definitions for Rules")
# README: "Week 1 starts on 4 January 2027" and "a week belongs to the month of its Monday. January is weeks
# 1 to 4, February weeks 5 to 8, March weeks 9 to 13. 'This quarter' means weeks 1 to 13."
PLANNING_START = date(2027, 1, 4)
MONTH_WEEKS = {1: [1, 2, 3, 4], 2: [5, 6, 7, 8], 3: [9, 10, 11, 12, 13]}


def week_of_date(d: date) -> int:
    """Plan week of a calendar day (< 1 or > 13 means outside the plan)."""
    return (d - PLANNING_START).days // 7 + 1


def month_of_week(week: int) -> int:
    return (PLANNING_START + timedelta(weeks=week - 1)).month


def weeks_overlapping(first: date, last: date, policy: str = "any_day") -> list[int]:
    """Plan weeks touched by the period [first, last]. Decision D3 (v0.3): a closure blocks every week it
    touches ("any_day"), because an order placed in that week could not be taken. "full" = only whole weeks."""
    out = []
    for wk in WEEKS:
        mon = PLANNING_START + timedelta(weeks=wk - 1)
        sun = mon + timedelta(days=6)
        if (policy == "any_day" and mon <= last and sun >= first) or (policy == "full" and mon >= first and sun <= last):
            out.append(wk)
    return out


RULE_TYPES = {
    "stock_min",            # safety / minimum stock at END of week  -> end_stock_min
    "stock_max_on_arrival", # max stock at START of week, only in weeks with a new arrival -> start_stock_max_on_arrival
    "line_max",             # cap (0 = ban) per order line, optional "unless low stock" exception -> line_max
    "sum_limit",            # total quantity / spend / number of orders over a selection -> sum
    "multiple_of",          # each order line a multiple of N -> multiple
    "order_size_min",       # each order (supplier x warehouse x week) has >= N units -> order_size_min
    "lost_sales_max",       # lost sales of a selection <= N units -> lost_sales_max
    "data_change",          # changes a value in the data (price, lead time, MOQ, capacity, demand, lane, attribute, relative kinds)
    "stock_value_max",      # v0.3: stock value of a warehouse per week <= euros -> stock_value_max
    "surcharge",            # v0.3: a rule that only adds a cost -> sum with penalty (graded through the total cost)
}
PER_KEYS = ("supplier", "product", "warehouse", "week", "month")  # v0.3: sum_limit.params.per
RELATIVE_KINDS = ("price_pct", "demand_pct", "capacity_pct")       # v0.3: computed by absolute_changes()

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
        amounts = ("days", "units", "cover_weeks") if t == "stock_min" else ("days", "units")
        if sum(k in prm for k in amounts) != 1:
            p.append("give exactly one of params." + " / ".join(amounts))
        if t == "stock_min" and prm.get("at", "end") not in ("end", "start"):
            p.append("params.at must be end or start")
    elif t == "line_max":
        if not isinstance(prm.get("max_units"), int):
            p.append("params.max_units (int) required")
        if prm.get("week_basis", "order") not in ("order", "arrival"):
            p.append("params.week_basis must be order or arrival")
    elif t == "sum_limit":
        if prm.get("measure") not in ("quantity", "spend", "orders"):
            p.append("params.measure must be quantity|spend|orders")
        if prm.get("op") not in ("<=", ">="):
            p.append("params.op must be <= or >=")
        if not isinstance(prm.get("value"), (int, float)):
            p.append("params.value required")
        per = prm.get("per")
        if per is not None:
            if not (isinstance(per, list) and all(k in PER_KEYS for k in per)):
                p.append(f"params.per must be null or a list of {PER_KEYS}")
            elif "week" in per and "month" in per:
                p.append("params.per: use week or month, not both")
    elif t == "multiple_of":
        if not isinstance(prm.get("multiple"), int) or prm["multiple"] < 1:
            p.append("params.multiple (int >= 1) required")
    elif t == "order_size_min":
        if not isinstance(prm.get("min_units"), int):
            p.append("params.min_units required")
    elif t == "lost_sales_max":
        if ("max_units" in prm) == ("max_share" in prm):
            p.append("give exactly one of params.max_units / max_share")
        elif "max_share" in prm and not (isinstance(prm["max_share"], (int, float)) and 0 <= prm["max_share"] <= 1):
            p.append("params.max_share must be in [0, 1]")
        elif "max_units" in prm and not isinstance(prm["max_units"], int):
            p.append("params.max_units must be an int")
    elif t == "stock_value_max":
        if not isinstance(prm.get("max_value"), (int, float)):
            p.append("params.max_value (euros) required")
        if prm.get("unit_value", "lowest_price") != "lowest_price":
            p.append("params.unit_value must be lowest_price")
    elif t == "surcharge":
        if prm.get("measure") not in ("quantity", "spend", "orders"):
            p.append("params.measure must be quantity|spend|orders")
        if not isinstance(prm.get("amount"), (int, float)):
            p.append("params.amount required (euros per unit / per euro of spend / per order)")
    elif t == "data_change":
        if not isinstance(prm.get("changes"), dict):
            p.append("params.changes (checker data_changes format) required")
    return p


# ---------------------------------------------------------------- data

def load_data(db_path: str) -> dict:
    """The checker's data dict, plus the retailer forecasts (only needed for retailer demand changes)."""
    data = checker.load_data(db_path)
    data.update(_retailer_data(db_path))
    return data


def _retailer_data(db_path: str) -> dict:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    forecast = {(p, r, wk): q for p, r, wk, q in con.execute("SELECT ProductId, RetailerId, Week, Quantity FROM Forecast")}
    warehouse_of = dict(con.execute("SELECT Id, WarehouseId FROM Retailer"))
    con.close()
    return {"retailer_forecast": forecast, "retailer_warehouse": warehouse_of}


def data_changes_of(rules: list[dict]) -> dict:
    """Merge the changes of all data_change rules as stored, in rule order (later wins). May contain the
    relative kinds; use absolute_changes() for anything that goes to the checker."""
    merged: dict[str, list] = {}
    for rule in rules:
        if rule["type"] == "data_change":
            for kind, items in rule["params"]["changes"].items():
                merged.setdefault(kind, []).extend(items)
    return merged


def to_absolute(changes: dict, data: dict) -> dict:
    """Turn one rule's changes into the checker's absolute kinds, against `data` = the data with all EARLIER
    rules applied. The stored rule keeps the planner's own numbers ("+6%"); code does the arithmetic.

      price_pct    {"supplier": 1, "product": 14 | null, "pct": 6, "weeks": [5..13] (optional)}
      demand_pct   {"product": 8, "warehouse": 2 | null, "retailer": 4 (optional), "weeks": [...] (optional), "pct": 30}
      capacity_pct {"warehouse": 1, "weeks": [7..10] (optional), "pct": -60}
      lead_time / min_order_quantity with "product": null = every lane of that supplier.
    Rounding (decision D6): prices to 6 decimals, demand to whole units, capacity down.
    """
    out = {k: list(v) for k, v in changes.items() if k not in RELATIVE_KINDS}
    for kind in ("lead_time", "min_order_quantity"):
        if kind in out:
            out[kind] = [dict(c, product=p) for c in out[kind]
                         for p in ([c["product"]] if c.get("product") is not None
                                   else [pp for (s, pp) in sorted(data["lanes"]) if s == c["supplier"]])]
    for c in changes.get("price_pct", []):
        for (s, p), lane in sorted(data["lanes"].items()):
            if s != c["supplier"] or (c.get("product") is not None and p != c["product"]):
                continue
            if c.get("weeks") is None:
                out.setdefault("price", []).append({"supplier": s, "product": p, "price": round(lane["price"] * (1 + c["pct"] / 100), 6)})
            else:
                for wk in c["weeks"]:  # one entry per week, so an earlier week price is the base
                    out.setdefault("price", []).append({"supplier": s, "product": p, "weeks": [wk],
                                                        "price": round(checker.price_in_week(lane, wk) * (1 + c["pct"] / 100), 6)})
    for c in changes.get("demand_pct", []):
        weeks = c.get("weeks") or data["weeks"]
        if c.get("retailer") is not None:
            rd = data if "retailer_forecast" in data else _retailer_data(DEFAULT_DB)
            w = rd["retailer_warehouse"][c["retailer"]]
            for wk in weeks:
                extra = round(rd["retailer_forecast"].get((c["product"], c["retailer"], wk), 0) * c["pct"] / 100)
                out.setdefault("demand", []).append({"product": c["product"], "warehouse": w, "week": wk,
                                                     "quantity": max(data["demand"].get((c["product"], w, wk), 0) + extra, 0)})
        else:
            for w in ([c["warehouse"]] if c.get("warehouse") else sorted(data["warehouses"])):
                for wk in weeks:
                    out.setdefault("demand", []).append({"product": c["product"], "warehouse": w, "week": wk,
                                                         "quantity": round(data["demand"].get((c["product"], w, wk), 0) * (1 + c["pct"] / 100))})
    for c in changes.get("capacity_pct", []):
        wh = data["warehouses"][c["warehouse"]]
        for wk in c.get("weeks") or data["weeks"]:
            out.setdefault("capacity", []).append({"warehouse": c["warehouse"], "week": wk,
                                                   "capacity": math.floor(checker.capacity_in_week(wh, wk) * (1 + c["pct"] / 100))})
    return out


def _apply_absolute(data: dict, changes: dict) -> dict:
    changes = dict(changes)
    attrs = changes.pop("attribute", [])
    data = checker.apply_changes(data, changes)
    if attrs:
        data = copy.deepcopy(data)
        for a in attrs:  # {"entity": "supplier", "id": 3, "field": "country", "value": "Vietnam"}
            data[a["entity"] + "s"][a["id"]][a["field"]] = a["value"]
    return data


def _apply_sequential(base: dict, rules: list[dict]) -> tuple[dict, dict]:
    data, merged = base, {}
    for rule in rules:
        if rule["type"] != "data_change":
            continue
        absolute = to_absolute(rule["params"]["changes"], data)
        data = _apply_absolute(data, absolute)
        for kind, items in absolute.items():
            merged.setdefault(kind, []).extend(items)
    return data, merged


def apply_rule_changes(data: dict, rules: list[dict]) -> dict:
    """Data with all data_change rules applied, one rule after the other (later wins). Checker kinds,
    'attribute' fixes (only matter for scoping) and the v0.3 relative kinds."""
    return _apply_sequential(data, rules)[0]


def absolute_changes(base: dict, rules: list[dict]) -> dict:
    """The merged checker data_changes of the rules (relative kinds computed, 'attribute' dropped)."""
    merged = _apply_sequential(base, rules)[1]
    merged.pop("attribute", None)
    return merged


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


def _groups(scope: dict, per: list[str], data: dict) -> list[dict]:
    """Split a sum's selection into one filter set per group (sum_limit.params.per). [] = one group."""
    filters = [{k: scope.get(k) for k in SCOPE_KEYS}]
    universe = {"supplier": "suppliers", "product": "products", "warehouse": "warehouses", "week": "weeks"}
    for key in per:
        new = []
        for f in filters:
            if key == "month":  # README months by week number
                new += [{**f, "weeks": sel} for sel in
                        ([w for w in mw if f["weeks"] is None or w in f["weeks"]] for mw in MONTH_WEEKS.values()) if sel]
            else:
                field = universe[key]
                new += [{**f, field: [m]} for m in (f[field] if f[field] is not None else sorted(data[field]))]
        filters = new
    return filters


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
        # README: "Safety stock ... applies from the first week in which a new order of the product can arrive."
        # We trim every stock bound that way (also start-of-week minimums and maximums).
        kind = "start_stock_max_on_arrival" if t == "stock_max_on_arrival" else (
            "start_stock_min" if prm.get("at") == "start" else "end_stock_min")
        items = []
        for p in products:
            start = first_arrival_week(data, p)
            if start is None:
                continue
            for w in warehouses:
                for wk in weeks:
                    if wk < start:
                        continue
                    if "cover_weeks" in prm:
                        # "Keep next week's forecast in stock": forecast of weeks wk+1 .. wk+N (not the 13-week
                        # average that days use). Decision D4: no bound in week 13, nothing is forecast after it.
                        units = sum(data["demand"].get((p, w, k), 0)
                                    for k in range(wk + 1, min(wk + prm["cover_weeks"], data["weeks"][-1]) + 1))
                        if units == 0:
                            continue
                    elif "units" in prm:
                        units = prm["units"]
                    else:
                        units = days_to_units(data, p, w, prm["days"], "max" if t == "stock_max_on_arrival" else "min")
                    items.append([p, w, wk, units])
        return [{"type": kind, "items": items}]

    if t == "line_max":
        # week_basis "arrival" (v0.3): scope.weeks are delivery weeks ("Munich cannot receive goods in week 9");
        # the order week is the arrival week minus each lane's lead time. Default: README order weeks.
        arrival = prm.get("week_basis") == "arrival"
        items = []
        unless = prm.get("unless_days_below")
        for (sup, p), lane in sorted(data["lanes"].items()):
            if suppliers is not None and sup not in suppliers:
                continue
            if p not in products:
                continue
            lt = lane["lead_time_weeks"]
            if arrival and lt is None:
                continue
            for w in warehouses:
                below = days_to_units(data, p, w, unless, "below") if unless is not None else None
                for wk in weeks:
                    order_week = wk - lt if arrival else wk
                    if order_week not in data["weeks"] or (lt is not None and order_week + lt > data["weeks"][-1]):
                        continue  # no order possible there anyway
                    items.append([sup, p, w, order_week, prm["max_units"], below])
        return [{"type": "line_max", "items": items}]

    if t == "sum_limit":
        # per (v0.3): one total per group, e.g. ["week"] = "at most 1,500 units per week".
        return [{"type": "sum", "measure": prm["measure"], **f, "op": prm["op"], "value": prm["value"],
                 "penalty": prm.get("penalty_per_unit")} for f in _groups(s, prm.get("per") or [], data)]
    if t == "surcharge":
        # A rule that only adds a cost: "sum <= above", each unit over costs `amount`. The checker adds
        # gap x penalty to the total cost (INTERFACE.md: such rules get a cost_max check); the solver adds the same term.
        return [{"type": "sum", "measure": prm["measure"], "suppliers": suppliers, "products": s.get("products"),
                 "warehouses": s.get("warehouses"), "weeks": s.get("weeks"), "op": "<=",
                 "value": prm.get("above", 0), "penalty": prm["amount"]}]
    if t == "stock_value_max":
        # Decision D2: unit value = lowest purchase price of the product over its suppliers (README's
        # remaining-stock basis, without the 80%). The checker takes unit_values from the case file.
        unit_values = {}
        for p in products:
            prices = [lane["price"] for (sup, pp), lane in data["lanes"].items() if pp == p]
            if prices:
                unit_values[str(p)] = min(prices)
        return [{"type": "stock_value_max", "unit_values": unit_values,
                 "items": [[w, wk, prm["max_value"]] for w in warehouses for wk in weeks]}]
    if t == "multiple_of":
        return [{"type": "multiple", "suppliers": suppliers, "products": s.get("products"),
                 "warehouses": s.get("warehouses"), "weeks": s.get("weeks"), "multiple": prm["multiple"]}]
    if t == "order_size_min":
        return [{"type": "order_size_min", "suppliers": suppliers, "products": s.get("products"),
                 "warehouses": s.get("warehouses"), "weeks": s.get("weeks"), "value": prm["min_units"]}]
    if t == "lost_sales_max":
        value = prm.get("max_units")
        if "max_share" in prm:  # v0.3: share of the forecast in scope, rounded down (D6)
            demand = sum(q for (p, w, wk), q in data["demand"].items()
                         if p in products and w in warehouses and wk in weeks)
            value = math.floor(prm["max_share"] * demand)
        return [{"type": "lost_sales_max", "products": s.get("products"), "warehouses": s.get("warehouses"),
                 "weeks": s.get("weeks"), "value": value}]
    if t == "data_change":
        return []  # graded through the changed data (and cost), not a check of its own
    raise ValueError(t)


def check_plan(db_path: str, orders: list, rules: list[dict]) -> dict:
    """Grade a plan locally against our own rule JSON (no case file needed)."""
    base = load_data(db_path)
    data, changes = _apply_sequential(base, rules)
    changes.pop("attribute", None)
    graded = [{"rule": r.get("id", f"R{i+1}"), "checks": rule_to_checks(r, data)} for i, r in enumerate(rules)]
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

    if new_rule["type"] == "sum_limit":
        return _sum_conflicts(new_rule, active_rules, data)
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


def _sum_conflicts(new_rule: dict, active_rules: list[dict], data: dict) -> list[str]:
    """A ">= X" total and a "<= Y" total over the same selection and measure with X > Y (hard limits only)."""
    def bounds(rule):
        out = {}
        for c in rule_to_checks(rule, data):
            if c.get("penalty") is None:
                key = (c["measure"],) + tuple(tuple(c[k]) if c[k] is not None else None for k in SCOPE_KEYS)
                out[key] = (c["op"], c["value"])
        return out
    new_b, hits = bounds(new_rule), []
    for r in active_rules:
        if r["type"] != "sum_limit":
            continue
        old_b = bounds(r)
        for key, (op, val) in new_b.items():
            if key in old_b and old_b[key][0] != op:
                lo, hi = (val, old_b[key][1]) if op == ">=" else (old_b[key][1], val)
                if lo > hi:
                    hits.append(r.get("id"))
                    break
    return hits


def min_lost_sales(data: dict, products=None, warehouses=None, weeks=None) -> int:
    """Lost sales that no plan can avoid: those before the first week a new order can arrive (exact lower bound;
    before that week stock only comes from start stock and open orders, which the plan cannot change)."""
    sim = checker.simulate(data, {})
    total = 0
    for p in (products or data["products"]):
        first = first_arrival_week(data, p)
        for w in (warehouses or data["warehouses"]):
            for wk in (weeks or data["weeks"]):
                if first is None or wk < first:
                    total += sim["lost_sales"][p, w, wk]
    return total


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
    # v0.3: lost-sales limits below what every plan loses (decision D5: ask whether to start later).
    for r in rules:
        if r["type"] == "lost_sales_max":
            c = rule_to_checks(r, data)[0]
            lost = min_lost_sales(data, c["products"], c["warehouses"], c["weeks"])
            if lost > c["value"]:
                firsts = [first_arrival_week(data, p) or 14 for p in (c["products"] or data["products"])]
                return (f"Every plan loses at least {lost:,} units of sales there, because no new order can arrive "
                        f"before week {min(firsts)}; the limit is {c['value']:,} units.")
    # v0.3: stock value limits already broken by stock that is there without any new order.
    sim = None
    for r in rules:
        if r["type"] == "stock_value_max":
            sim = sim or checker.simulate(data, {})
            c = rule_to_checks(r, data)[0]
            for w, wk, mx in c["items"]:
                if wk < min(first_arrival_week(data, int(p)) or 14 for p in c["unit_values"]):
                    v = sum(sim["end_stock"][int(p), w, wk] * u for p, u in c["unit_values"].items())
                    if v > mx:
                        return (f"Stock already in {data['warehouses'][w]['name']} is worth {v:,.0f} euros at the end "
                                f"of week {wk}, before any new order can arrive; the limit is {mx:,.0f}.")
    return None
