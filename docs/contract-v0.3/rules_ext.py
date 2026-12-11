"""Prototype of the proposed CONTRACT v0.3 rule extensions (NOT part of the contract yet).

If Iram approves PROPOSAL.md, these functions move into shared/rules.py (rule_to_checks,
validate_rule, apply_rule_changes) and this file is deleted. Until then it only extends
shared/rules.py and never changes it, so v0.2 code keeps working.

What it adds (PROPOSAL.md, section 3):
  P1 sum_limit.params.per              one total per supplier / product / warehouse / week / month
  P2 stock_min.params.at = "start"     start-of-week minimum (checker: start_stock_min)
  P3 stock_min.params.cover_weeks      "next N weeks of forecast" as a week-by-week minimum
  P4 line_max.params.week_basis        "arrival": weeks are delivery weeks, shifted per lane
  P5 lost_sales_max.params.max_share   share of the demand in scope instead of units
  P6 type stock_value_max              checker: stock_value_max
  P7 type surcharge                    a rule that only adds a cost (checker: sum with penalty)
  P8 relative data changes             price_pct, demand_pct, capacity_pct, retailer demand, supplier-wide lanes
  P9 calendar helpers                  week_of_date, weeks_overlapping, MONTH_WEEKS
  P10 min_lost_sales                   unavoidable lost sales, for decline / question pre-checks
"""

from __future__ import annotations

import copy
import math
import os
import sqlite3
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "shared")))
import rules as R  # noqa: E402  shared/rules.py (v0.2)
import checker  # noqa: E402  tests/checker.py, put on sys.path by shared/rules.py

# --------------------------------------------------------------------- P9 calendar
# README: "a week belongs to the month of its Monday. January is weeks 1 to 4, February weeks 5 to 8,
# March weeks 9 to 13. 'This quarter' means weeks 1 to 13."
MONTH_WEEKS = {1: [1, 2, 3, 4], 2: [5, 6, 7, 8], 3: [9, 10, 11, 12, 13]}
PLANNING_START = date(2027, 1, 4)  # README: "Week 1 starts on 4 January 2027"


def week_of_date(d: date) -> int:
    """Week number of a calendar day (can be < 1 or > 13: outside the plan)."""
    return (d - PLANNING_START).days // 7 + 1


def month_of_week(week: int) -> int:
    """README: the month of a week is the month of its Monday."""
    return (PLANNING_START + timedelta(weeks=week - 1)).month


def weeks_overlapping(first: date, last: date, policy: str = "any_day") -> list[int]:
    """Plan weeks touched by the closed period [first, last].

    policy="any_day": a week counts if any of its days is in the period (safe for closures).
    policy="full":    only weeks fully inside the period.
    A closure from Wednesday to Friday therefore blocks its week under "any_day". That is our
    assumption (open decision D3 in PROPOSAL.md); the kit example (25 Jan to 7 Feb = weeks 4, 5) is
    the same under both policies.
    """
    out = []
    for wk in R.WEEKS:
        mon = PLANNING_START + timedelta(weeks=wk - 1)
        sun = mon + timedelta(days=6)
        if policy == "any_day" and mon <= last and sun >= first:
            out.append(wk)
        elif policy == "full" and mon >= first and sun <= last:
            out.append(wk)
    return out


# --------------------------------------------------------------------- P10 pre-checks

def min_lost_sales(data: dict, products=None, warehouses=None, weeks=None) -> int:
    """Lost sales that no plan can avoid: those in weeks before the first new order can arrive.

    Exact lower bound: before first_arrival_week(p) stock only comes from start stock and open
    orders, which the plan cannot change. Use it before proposing a lost_sales_max rule:
    if the bound is above the limit, the rule is impossible as written (decline, or ask whether
    it should start in the first week an order can arrive).
    """
    sim = checker.simulate(data, {})
    total = 0
    for p in (products or data["products"]):
        first = R.first_arrival_week(data, p)
        for w in (warehouses or data["warehouses"]):
            for wk in (weeks or data["weeks"]):
                if first is None or wk < first:
                    total += sim["lost_sales"][p, w, wk]
    return total


# --------------------------------------------------------------------- validation

NEW_TYPES = {"stock_value_max", "surcharge"}
PER_KEYS = ("supplier", "product", "warehouse", "week", "month")


def validate_rule(rule: dict) -> list[str]:
    t = rule.get("type")
    prm = rule.get("params", {})
    problems = [] if t in NEW_TYPES else R.validate_rule(rule)
    if t == "sum_limit" and prm.get("per") is not None:
        if not (isinstance(prm["per"], list) and all(k in PER_KEYS for k in prm["per"])):
            problems.append(f"params.per must be null or a list of {PER_KEYS}")
        if "week" in prm["per"] and "month" in prm["per"]:
            problems.append("params.per: use week or month, not both")
    if t == "stock_min":
        if prm.get("at", "end") not in ("end", "start"):
            problems.append("params.at must be end or start")
        if "cover_weeks" in prm:
            problems = [x for x in problems if "exactly one of" not in x]
            if sum(k in prm for k in ("days", "units", "cover_weeks")) != 1:
                problems.append("give exactly one of params.days / units / cover_weeks")
    if t == "line_max" and prm.get("week_basis", "order") not in ("order", "arrival"):
        problems.append("params.week_basis must be order or arrival")
    if t == "lost_sales_max" and "max_share" in prm:
        problems = [x for x in problems if "max_units" not in x]
        if not 0 <= prm["max_share"] <= 1:
            problems.append("params.max_share must be in [0, 1]")
    if t == "stock_value_max":
        if not isinstance(prm.get("max_value"), (int, float)):
            problems.append("params.max_value (euros) required")
        if prm.get("unit_value", "lowest_price") not in ("lowest_price",):
            problems.append("params.unit_value must be lowest_price")
    if t == "surcharge":
        if prm.get("measure") not in ("quantity", "spend", "orders"):
            problems.append("params.measure must be quantity|spend|orders")
        if not isinstance(prm.get("amount"), (int, float)):
            problems.append("params.amount (euros per unit / per euro of spend / per order) required")
    return problems


# --------------------------------------------------------------------- rule -> checks

def _groups(scope: dict, per: list[str], data: dict) -> list[dict]:
    """Split a sum's selection into one filter set per group (P1)."""
    filters = [{"suppliers": scope.get("suppliers"), "products": scope.get("products"),
                "warehouses": scope.get("warehouses"), "weeks": scope.get("weeks")}]
    universe = {"supplier": ("suppliers", data["suppliers"]), "product": ("products", data["products"]),
                "warehouse": ("warehouses", data["warehouses"]), "week": ("weeks", data["weeks"])}
    for key in per:
        new = []
        for f in filters:
            if key == "month":
                for weeks in MONTH_WEEKS.values():
                    sel = [w for w in weeks if f["weeks"] is None or w in f["weeks"]]
                    if sel:
                        new.append({**f, "weeks": sel})
                continue
            field, members = universe[key]
            for m in (f[field] if f[field] is not None else sorted(members)):
                new.append({**f, field: [m]})
        filters = new
    return filters


def rule_to_checks(rule: dict, data: dict) -> list[dict]:
    """Like shared/rules.rule_to_checks, plus the v0.3 proposals."""
    t, s, prm = rule["type"], rule.get("scope", {}), rule.get("params", {})

    if t == "sum_limit" and prm.get("per"):  # P1
        return [{"type": "sum", "measure": prm["measure"], **f, "op": prm["op"], "value": prm["value"],
                 "penalty": prm.get("penalty_per_unit")} for f in _groups(s, prm["per"], data)]

    if t == "stock_min" and ("cover_weeks" in prm or prm.get("at") == "start"):  # P2, P3
        kind = "start_stock_min" if prm.get("at") == "start" else "end_stock_min"
        products = R._sel(s, "products", data["products"])
        warehouses = R._sel(s, "warehouses", data["warehouses"])
        weeks = R._sel(s, "weeks", data["weeks"])
        items = []
        for p in products:
            first = R.first_arrival_week(data, p)
            if first is None:
                continue  # no lane with a lead time: data gap, the parser must have caught it
            for w in warehouses:
                for wk in weeks:
                    if wk < first:
                        continue
                    if "cover_weeks" in prm:
                        # "Keep next week's demand in stock": end stock of week wk >= forecast of wk+1..wk+N.
                        nxt = range(wk + 1, min(wk + prm["cover_weeks"], data["weeks"][-1]) + 1)
                        units = sum(data["demand"].get((p, w, k), 0) for k in nxt)
                        if units == 0:
                            continue  # week 13: no forecast after the plan (open decision D4)
                    elif "units" in prm:
                        units = prm["units"]
                    else:
                        units = R.days_to_units(data, p, w, prm["days"], "min")
                    items.append([p, w, wk, units])
        return [{"type": kind, "items": items}]

    if t == "line_max" and prm.get("week_basis") == "arrival":  # P4
        # "No deliveries can arrive in Munich in week 9": the order week is the arrival week minus the
        # lead time of each lane, so the same rule blocks different order weeks per supplier.
        items = []
        products = R._sel(s, "products", data["products"])
        warehouses = R._sel(s, "warehouses", data["warehouses"])
        arrival_weeks = R._sel(s, "weeks", data["weeks"])
        unless = prm.get("unless_days_below")
        for (sup, p), lane in sorted(data["lanes"].items()):
            if (s.get("suppliers") is not None and sup not in s["suppliers"]) or p not in products:
                continue
            lt = lane["lead_time_weeks"]
            if lt is None:
                continue
            for w in warehouses:
                below = R.days_to_units(data, p, w, unless, "below") if unless is not None else None
                for arr in arrival_weeks:
                    if arr - lt in data["weeks"]:
                        items.append([sup, p, w, arr - lt, prm["max_units"], below])
        return [{"type": "line_max", "items": items}]

    if t == "lost_sales_max" and "max_share" in prm:  # P5
        demand = sum(q for (p, w, wk), q in data["demand"].items()
                     if all(f is None or k in f for k, f in zip((p, w, wk), (s.get("products"), s.get("warehouses"), s.get("weeks")))))
        return [{"type": "lost_sales_max", "products": s.get("products"), "warehouses": s.get("warehouses"),
                 "weeks": s.get("weeks"), "value": math.floor(prm["max_share"] * demand)}]

    if t == "stock_value_max":  # P6
        # Unit value = lowest price of the product over its suppliers (the README's remaining-stock
        # basis, without the 80%). Open decision D2: the checker takes unit_values from the case.
        products = R._sel(s, "products", data["products"])
        unit_values = {}
        for p in products:
            prices = [lane["price"] for (sup, pp), lane in data["lanes"].items() if pp == p]
            if prices:
                unit_values[str(p)] = min(prices)
        items = [[w, wk, prm["max_value"]] for w in R._sel(s, "warehouses", data["warehouses"])
                 for wk in R._sel(s, "weeks", data["weeks"])]
        return [{"type": "stock_value_max", "items": items, "unit_values": unit_values}]

    if t == "surcharge":  # P7
        # "Lotavana charges 150 euros handling per order": sum of orders <= 0, each one over costs 150.
        # The checker adds gap x penalty to the total cost, so the solver must add the same term.
        return [{"type": "sum", "measure": prm["measure"], "suppliers": s.get("suppliers"),
                 "products": s.get("products"), "warehouses": s.get("warehouses"), "weeks": s.get("weeks"),
                 "op": "<=", "value": prm.get("above", 0), "penalty": prm["amount"]}]

    return R.rule_to_checks(rule, data)


# --------------------------------------------------------------------- P8 relative data changes

def _retailer_shares(db_path: str) -> dict:
    """(product, retailer, week) -> forecast, and retailer -> warehouse. Read-only."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    fc = {(p, r, wk): q for p, r, wk, q in con.execute("SELECT ProductId, RetailerId, Week, Quantity FROM Forecast")}
    wh = dict(con.execute("SELECT Id, WarehouseId FROM Retailer"))
    con.close()
    return {"forecast": fc, "warehouse_of": wh}


def to_absolute(changes: dict, data: dict, db_path: str) -> dict:
    """Turn the relative kinds a planner says into the checker's absolute kinds, against `data`
    (the data with all EARLIER rules applied). Deterministic, so the stored rule can keep the
    planner's own words ("+6%") and every part computes the same numbers.

    Relative kinds (ours):
      price_pct    {"supplier": 1, "product": 14 | null, "pct": 6, "weeks": [5..13] | absent}
      demand_pct   {"product": 8, "warehouse": 2 | null, "retailer": 4 | absent, "weeks": [...], "pct": 30}
      capacity_pct {"warehouse": 1, "weeks": [7,8,9,10], "pct": -60}
    Also: lead_time / min_order_quantity with "product": null = every lane of that supplier.
    """
    out = {k: list(v) for k, v in changes.items() if k not in ("price_pct", "demand_pct", "capacity_pct")}
    for kind in ("lead_time", "min_order_quantity"):
        expanded = []
        for c in out.get(kind, []):
            if c.get("product") is None:
                expanded += [{**c, "product": p} for (s, p) in sorted(data["lanes"]) if s == c["supplier"]]
            else:
                expanded.append(c)
        if expanded:
            out[kind] = expanded
    for c in changes.get("price_pct", []):
        for (s, p), lane in sorted(data["lanes"].items()):
            if s != c["supplier"] or (c.get("product") is not None and p != c["product"]):
                continue
            weeks = c.get("weeks")
            if weeks is None:
                out.setdefault("price", []).append(
                    {"supplier": s, "product": p, "price": round(lane["price"] * (1 + c["pct"] / 100), 6)})
            else:
                for wk in weeks:  # one entry per week keeps an earlier week-price as the base
                    base = checker.price_in_week(lane, wk)
                    out.setdefault("price", []).append(
                        {"supplier": s, "product": p, "price": round(base * (1 + c["pct"] / 100), 6), "weeks": [wk]})
    shares = None
    for c in changes.get("demand_pct", []):
        weeks = c.get("weeks") or data["weeks"]
        if c.get("retailer") is not None:
            shares = shares or _retailer_shares(db_path)
            w = shares["warehouse_of"][c["retailer"]]
            for wk in weeks:
                extra = shares["forecast"].get((c["product"], c["retailer"], wk), 0) * c["pct"] / 100
                q = data["demand"].get((c["product"], w, wk), 0) + round(extra)
                out.setdefault("demand", []).append({"product": c["product"], "warehouse": w, "week": wk, "quantity": max(q, 0)})
        else:
            for w in ([c["warehouse"]] if c.get("warehouse") else sorted(data["warehouses"])):
                for wk in weeks:
                    q = round(data["demand"].get((c["product"], w, wk), 0) * (1 + c["pct"] / 100))
                    out.setdefault("demand", []).append({"product": c["product"], "warehouse": w, "week": wk, "quantity": q})
    for c in changes.get("capacity_pct", []):
        wh = data["warehouses"][c["warehouse"]]
        for wk in c.get("weeks") or data["weeks"]:
            cap = checker.capacity_in_week(wh, wk)
            out.setdefault("capacity", []).append(
                {"warehouse": c["warehouse"], "week": wk, "capacity": math.floor(cap * (1 + c["pct"] / 100))})
    return out


def apply_rule_changes(base: dict, rules: list[dict], db_path: str) -> tuple[dict, dict]:
    """Apply data_change rules one by one, in rule order (later wins).
    Returns (changed data, merged absolute checker data_changes)."""
    data, merged = base, {}
    for r in rules:
        if r["type"] != "data_change":
            continue
        absolute = to_absolute(r["params"]["changes"], data, db_path)
        data = R.apply_rule_changes(data, [{"type": "data_change", "params": {"changes": absolute}}])
        for kind, items in absolute.items():
            merged.setdefault(kind, []).extend(items)
    merged.pop("attribute", None)
    return data, merged


def check_plan(db_path: str, orders: list, rules: list[dict]) -> dict:
    """Grade a plan against our own rule JSON with the kit's checker (v0.3 version of rules.check_plan)."""
    base = R.load_data(db_path)
    data, changes = apply_rule_changes(base, rules, db_path)
    graded = [{"rule": r.get("id", f"R{i+1}"), "checks": rule_to_checks(r, data)} for i, r in enumerate(rules)]
    return checker.check_plan(base, orders, graded, changes)
