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
    "cost_max",             # v0.5: the total cost of the plan <= euros -> cost_max (checker.py check type)
}
PER_KEYS = ("supplier", "product", "warehouse", "week", "month")  # v0.3: sum_limit.params.per
RELATIVE_KINDS = ("price_pct", "demand_pct", "capacity_pct", "lead_time_delta")  # computed by absolute_changes() (v0.3, v0.5)

SCOPE_KEYS = ("suppliers", "products", "warehouses", "weeks")
# v0.6 (Taha's proposal): optional scope.selector = how the planner chose the ids ("all Drinks", "suppliers in
# Thailand"). Display, audit and re-resolving only: the solver and the checker plan with the id lists alone.
# Each key fills one id list; a list inside a key means "any of", different keys combine with AND.
SELECTOR_PRODUCT_KEYS = ("category", "product_names", "product_name_contains", "product_supplier_country")
SELECTOR_KEYS = SELECTOR_PRODUCT_KEYS + ("supplier_names", "supplier_country", "warehouse_names", "exclude")


# ---------------------------------------------------------------- validation

def validate_rule(rule: dict, data: dict | None = None) -> list[str]:
    """Problems of one rule ([] = valid). Accepts the stored form and the LLM's wire form (nulls).
    `data` (optional, from load_data) also checks that changed lanes exist."""
    if rule.get("type") in RULE_TYPES:
        rule = normalize_rule(rule)
    p = []
    if rule.get("type") not in RULE_TYPES:
        return [f"unknown type {rule.get('type')!r}"]
    scope = rule.get("scope", {})
    for key in scope:
        if key == "selector":
            p += _selector_problems(rule, data)
        elif key not in SCOPE_KEYS:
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
    elif t == "cost_max":
        if not isinstance(prm.get("max_cost"), (int, float)) or prm.get("max_cost", 0) <= 0:
            p.append("params.max_cost (euros > 0) required")
        if any(v is not None for k, v in scope.items() if k != "selector") or scope.get("selector"):
            p.append("cost_max is about the whole plan: every scope key must be null")
    elif t == "data_change":
        if not isinstance(prm.get("changes"), dict):
            p.append("params.changes (checker data_changes format) required")
        else:
            p += _change_problems(prm["changes"], data)
    p += _range_problems(rule, data)
    return p


# Ids and weeks the data has (the same ranges as shared/schema/rule.schema.json). Out-of-range values used to pass
# validate_rule and then either crash checker.py (week 14 -> KeyError) or silently select nothing.
_ID_RANGE = {"suppliers": range(1, 7), "products": range(1, 31), "warehouses": range(1, 3), "weeks": range(1, 14)}
# Types whose checks are per product / warehouse: rule_to_checks ignores scope.suppliers for them, so a supplier
# filter ("safety stock for Lotavana's products") silently became "every product". The parser must list the products.
_NO_SUPPLIER_SCOPE = ("stock_min", "stock_max_on_arrival", "lost_sales_max", "stock_value_max")
_NON_NEGATIVE = {"days", "units", "cover_weeks", "max_units", "value", "min_units", "max_value", "above", "multiple", "max_cost"}


def _range_problems(rule: dict, data: dict | None) -> list[str]:
    p, scope, prm = [], rule.get("scope", {}), rule.get("params", {})
    for key, allowed in _ID_RANGE.items():
        ids = scope.get(key)
        if isinstance(ids, list):
            if not ids:
                p.append(f"scope.{key} is an empty list (use null for all; an empty list selects nothing)")
            bad = [i for i in ids if isinstance(i, int) and i not in allowed]
            if bad:
                p.append(f"scope.{key} has unknown ids {bad}")
    if rule.get("type") in _NO_SUPPLIER_SCOPE and scope.get("suppliers") is not None:
        p.append(f"scope.suppliers is ignored by {rule['type']}: list the products instead (e.g. the products the supplier offers)")
    for k, v in prm.items():
        if k in _NON_NEGATIVE and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
            p.append(f"params.{k} must be a number >= 0")
    if rule.get("type") == "surcharge" and isinstance(prm.get("amount"), (int, float)) and prm["amount"] <= 0:
        p.append("params.amount must be > 0 (a negative surcharge rewards buying more without limit)")
    return p


def _change_problems(changes: dict, data: dict | None) -> list[str]:
    """Unknown change kinds or fields were dropped silently by to_wire / ignored by the checker. With `data`,
    also catch a price / lead time / MOQ change on a lane that does not exist (checker.apply_changes -> KeyError)."""
    p = []
    for kind, items in changes.items():
        if kind not in CHANGE_KEYS:
            p.append(f"params.changes: unknown kind {kind!r} (known: {', '.join(CHANGE_KINDS)})")
            continue
        if items is None:
            continue
        for item in items:
            extra = set(item) - set(CHANGE_KEYS[kind])
            if extra:
                p.append(f"params.changes.{kind}: unknown fields {sorted(extra)}")
            if data is not None and kind in ("price", "price_pct", "lead_time", "min_order_quantity", "lead_time_delta") \
                    and item.get("product") is not None and (item.get("supplier"), item["product"]) not in data["lanes"]:
                p.append(f"params.changes.{kind}: supplier {item.get('supplier')} does not deliver product "
                         f"{item['product']} (use the 'lane' kind to add a new pair)")
    return p


# ---------------------------------------------------------------- scope.selector (v0.6)

# Country codes seen in or near the data ("TH" for Siamelle). The README calls a code instead of a name a data
# problem, and the fixtures accept reading TH as Thailand (ex-11), so the selector does the same.
COUNTRY_CODES = {"TH": "Thailand", "VN": "Vietnam", "DE": "Germany", "PL": "Poland", "ES": "Spain", "IT": "Italy",
                 "FR": "France", "NL": "Netherlands", "AT": "Austria", "CN": "China", "IN": "India"}


def _country(value) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    return COUNTRY_CODES.get(v.upper(), v).lower()


def _match(wanted: list, have: dict, what: str, problems: list) -> set:
    """Ids whose name (case ignored) is one of `wanted`; unknown names become problems."""
    by_name = {}
    for i, name in have.items():
        by_name.setdefault(str(name).lower(), set()).add(i)
    out = set()
    for w in wanted:
        hit = by_name.get(str(w).lower())
        if hit is None:
            problems.append(f"scope.selector: unknown {what} {w!r}")
        else:
            out |= hit
    return out


def _selected_products(sel: dict, data: dict, problems: list) -> set | None:
    products = data["products"]
    found = None

    def narrow(ids):
        nonlocal found
        found = set(ids) if found is None else found & set(ids)

    if sel.get("category"):
        cats = {}
        for i, p in products.items():
            cats.setdefault(p["category"], set()).add(i)
        chosen = _match(sel["category"], {c: c for c in cats}, "category", problems)  # category names
        narrow({i for c in chosen for i in cats[c]})
    if sel.get("product_names"):
        narrow(_match(sel["product_names"], {i: p["name"] for i, p in products.items()}, "product", problems))
    if sel.get("product_name_contains"):
        words = [str(w).lower() for w in sel["product_name_contains"]]
        narrow({i for i, p in products.items() if any(w in p["name"].lower() for w in words)})
    if sel.get("product_supplier_country"):
        countries = {_country(c) for c in sel["product_supplier_country"]}
        narrow({p for (s, p) in data["lanes"] if _country(data["suppliers"][s]["country"]) in countries})
    return found


def resolve_selector(selector: dict, data: dict) -> tuple[dict, list[str]]:
    """The ids a selector stands for: ({"products": [...] | None, "suppliers": ..., "warehouses": ...}, problems).
    None = the selector says nothing about that list. Pass data with the active data_change rules applied
    (apply_rule_changes), so that a country set later (ex-11: Mekoralis is in Vietnam) counts."""
    sel, problems = normalize_selector(selector) or {}, []
    products = _selected_products(sel, data, problems)
    if sel.get("exclude"):
        dropped = _selected_products(sel["exclude"], data, problems) or set()
        products = (set(data["products"]) if products is None else products) - dropped
    suppliers = None
    if sel.get("supplier_names"):
        suppliers = _match(sel["supplier_names"], {i: s["name"] for i, s in data["suppliers"].items()}, "supplier", problems)
    if sel.get("supplier_country"):
        countries = {_country(c) for c in sel["supplier_country"]}
        by_country = {i for i, s in data["suppliers"].items() if _country(s["country"]) in countries}
        suppliers = by_country if suppliers is None else suppliers & by_country
    warehouses = None
    if sel.get("warehouse_names"):
        warehouses = _match(sel["warehouse_names"], {i: w["name"] for i, w in data["warehouses"].items()}, "warehouse", problems)
    out = {k: (sorted(v) if v is not None else None) for k, v in
           (("products", products), ("suppliers", suppliers), ("warehouses", warehouses))}
    return out, problems


def normalize_selector(selector):
    """Drop null and empty keys (wire -> stored form); None when nothing is left. Non-dicts pass through so that
    validate_rule can report them."""
    if not isinstance(selector, dict):
        return selector
    out = {}
    for k, v in selector.items():
        if k == "exclude":
            v = normalize_selector(v)
        if v not in (None, [], {}):
            out[k] = v
    return out or None


def _selector_problems(rule: dict, data: dict | None) -> list[str]:
    sel = rule["scope"].get("selector")
    if sel is None:
        return []
    if not isinstance(sel, dict):
        return ["scope.selector must be null or an object"]
    p = []
    for k, v in sel.items():
        if k not in SELECTOR_KEYS:
            p.append(f"scope.selector: unknown key {k!r} (known: {', '.join(SELECTOR_KEYS)})")
        elif k == "exclude":
            if not isinstance(v, dict) or set(v) - set(SELECTOR_PRODUCT_KEYS):
                p.append(f"scope.selector.exclude must be an object with only {', '.join(SELECTOR_PRODUCT_KEYS)}")
            elif not all(isinstance(x, list) and all(isinstance(w, str) for w in x) for x in v.values()):
                p.append("scope.selector.exclude: every key is a list of names")
        elif not (isinstance(v, list) and all(isinstance(w, str) for w in v)):
            p.append(f"scope.selector.{k} must be a list of names")
    if p or data is None:
        return p
    resolved, problems = resolve_selector(sel, data)
    p += problems
    universe = {"products": data["products"], "suppliers": data["suppliers"], "warehouses": data["warehouses"]}
    for key, ids in resolved.items():
        if ids is None:
            continue
        stated = sorted(rule["scope"].get(key) or universe[key])
        if ids != stated:
            p.append(f"scope.selector gives {key} {ids}, but scope.{key} is {rule['scope'].get(key)}")
    return p


def selector_drift(rules: list[dict], data: dict) -> dict:
    """Rules whose selector now gives other ids than their scope, e.g. after a data fix (a country was set):
    {rule_id: {"products": [new ids], ...}}. The service or parser can propose replacing those rules."""
    out = {}
    for r in rules:
        sel = (r.get("scope") or {}).get("selector")
        if not sel:
            continue
        resolved, _ = resolve_selector(sel, data)
        universe = {"products": data["products"], "suppliers": data["suppliers"], "warehouses": data["warehouses"]}
        diff = {k: v for k, v in resolved.items() if v is not None and v != sorted(r["scope"].get(k) or universe[k])}
        if diff:
            out[r.get("id")] = diff
    return out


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
            # v0.5: a supplier-wide lead time ("product": null) skips lanes whose lead time is missing. Setting it
            # would fill a data gap nobody asked about (README: never guess); the planner names that lane to fix it.
            out[kind] = [dict(c, product=p) for c in out[kind]
                         for p in ([c["product"]] if c.get("product") is not None
                                   else [pp for (s, pp) in sorted(data["lanes"]) if s == c["supplier"]
                                         and not (kind == "lead_time" and data["lanes"][s, pp]["lead_time_weeks"] is None)])]
    for c in changes.get("lead_time_delta", []):
        # v0.5: "Brenkhof's lead times grow by one week" -> weeks_delta: 1. Lanes without a lead time are skipped
        # (a delta of a missing value is still missing: data_gap if the planner means that lane).
        for (s, p), lane in sorted(data["lanes"].items()):
            if s != c["supplier"] or (c.get("product") is not None and p != c["product"]) or lane["lead_time_weeks"] is None:
                continue
            out.setdefault("lead_time", []).append({"supplier": s, "product": p,
                                                    "lead_time_weeks": max(0, lane["lead_time_weeks"] + c["weeks_delta"])})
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


def _orderable_weeks(f: dict, data: dict) -> list[int]:
    """Order weeks of the filter in which at least one lane of its suppliers x products can deliver by week 13."""
    last = data["weeks"][-1]
    lts = [lane["lead_time_weeks"] for (s, p), lane in data["lanes"].items()
           if lane["lead_time_weeks"] is not None
           and (f.get("suppliers") is None or s in f["suppliers"]) and (f.get("products") is None or p in f["products"])]
    weeks = f.get("weeks") if f.get("weeks") is not None else data["weeks"]
    return [wk for wk in weeks if lts and wk + min(lts) <= last]


# ---------------------------------------------------------------- rule -> checker checks

def rule_to_checks(rule: dict, data: dict) -> list[dict]:
    """The checks tests/checker.py would grade this rule with. `data` must already have
    the active data_change rules applied (apply_rule_changes)."""
    rule = normalize_rule(rule)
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
        groups = _groups(s, prm.get("per") or [], data)
        if prm["op"] == ">=":
            # v0.5: a ">=" total only counts weeks in which an order of the selection can still arrive by week 13
            # (README: "Every order must arrive by week 13"). "Order from Brenkhof every week" then means weeks 1-11,
            # not an impossible rule. A group with no such week is dropped. Lines in the dropped weeks cannot exist,
            # so "<=" totals need no trimming.
            groups = [dict(f, weeks=wk) for f in groups for wk in [_orderable_weeks(f, data)] if wk]
        return [{"type": "sum", "measure": prm["measure"], **f, "op": prm["op"], "value": prm["value"],
                 "penalty": prm.get("penalty_per_unit")} for f in groups]
    if t == "cost_max":
        # v0.5: "the plan may cost at most X". checker.py compares it with the total cost (incl. penalties).
        return [{"type": "cost_max", "value": prm["max_cost"]}]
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
                # Compare on the weeks in which an order can actually arrive (">=" totals are trimmed to them, v0.5).
                c = dict(c, weeks=_orderable_weeks(c, data))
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


def suspect_values(data: dict, db_path: str | None = None) -> list[dict]:
    """v0.5: values that look missing or wrong, found by generic tests (not a hard-coded list), so the parser
    can answer data_gap when a rule touches one (README "Imperfect Data": say so, never guess).
    Each item: {"entity", "id", "field", "value", "why"}; a lane's id is [supplier, product].

    Tests: a missing (NULL) value; a country that is not a full name (2-3 letter code); a price more than 10x
    the cheapest other supplier of the same product; a shelf life of 0 days or less."""
    out = []
    for (s, p), lane in sorted(data["lanes"].items()):
        for field in ("price", "lead_time_weeks", "min_order_quantity"):
            if lane[field] is None:
                out.append({"entity": "lane", "id": [s, p], "field": field, "value": None, "why": "missing"})
        others = [ln["price"] for (s2, p2), ln in data["lanes"].items() if p2 == p and s2 != s and ln["price"]]
        if lane["price"] and others and lane["price"] > 10 * min(others):
            out.append({"entity": "lane", "id": [s, p], "field": "price", "value": lane["price"],
                        "why": f"more than 10x the cheapest other supplier ({min(others):g})"})
    con = sqlite3.connect(f"file:{db_path or DEFAULT_DB}?mode=ro", uri=True)
    for sid, country in con.execute("SELECT Id, Country FROM Supplier"):
        if country is None or not str(country).strip():
            out.append({"entity": "supplier", "id": [sid], "field": "country", "value": country, "why": "missing"})
        elif len(str(country).strip()) <= 3:
            out.append({"entity": "supplier", "id": [sid], "field": "country", "value": country,
                        "why": "a code, not a country name"})
    for pid, shelf in con.execute("SELECT Id, ShelfLifeDays FROM Product"):
        if shelf is None or shelf <= 0:
            out.append({"entity": "product", "id": [pid], "field": "shelf_life_days", "value": shelf,
                        "why": "missing" if shelf is None else "0 days or less"})
    con.close()
    return out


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


# ================================================================ v0.4: wire form, names, wording, ids, undo

# Every params key per type, as in shared/schema/rule.schema.json (shared/tools/validate_conversations.py checks
# that the two agree). The LLM returns the "wire form" (all keys, unused ones null, because OpenAI strict mode
# needs every key); the rule store keeps the "stored form" (no nulls). normalize_rule / to_wire convert.
PARAM_KEYS = {
    "stock_min": ("days", "units", "cover_weeks", "at"),
    "stock_max_on_arrival": ("days", "units"),
    "line_max": ("max_units", "unless_days_below", "week_basis"),
    "sum_limit": ("measure", "op", "value", "penalty_per_unit", "per"),
    "multiple_of": ("multiple",),
    "order_size_min": ("min_units",),
    "lost_sales_max": ("max_units", "max_share"),
    "stock_value_max": ("max_value", "unit_value"),
    "surcharge": ("measure", "amount", "above"),
    "cost_max": ("max_cost",),
    "data_change": ("changes",),
}
CHANGE_KINDS = ("price", "lead_time", "min_order_quantity", "capacity", "demand", "lane", "attribute") + RELATIVE_KINDS
CHANGE_KEYS = {
    "price": ("supplier", "product", "price", "weeks"),
    "lead_time": ("supplier", "product", "lead_time_weeks"),
    "min_order_quantity": ("supplier", "product", "min_order_quantity"),
    "capacity": ("warehouse", "week", "capacity"),
    "demand": ("product", "warehouse", "week", "quantity"),
    "lane": ("supplier", "product", "price", "lead_time_weeks", "min_order_quantity"),
    "attribute": ("entity", "id", "field", "value"),
    "price_pct": ("supplier", "product", "pct", "weeks"),
    "demand_pct": ("product", "warehouse", "retailer", "weeks", "pct"),
    "capacity_pct": ("warehouse", "weeks", "pct"),
    "lead_time_delta": ("supplier", "product", "weeks_delta"),
}
_KEEP_NULL = {("lead_time", "product"), ("min_order_quantity", "product"), ("lead_time_delta", "product")}  # null = every lane of the supplier


def normalize_rule(rule: dict) -> dict:
    """Wire form (LLM, all keys) -> stored form: scope has all four keys, null params and change fields dropped.
    Idempotent; validate_rule and rule_to_checks accept both forms through it."""
    r = copy.deepcopy(rule)
    sel = normalize_selector((r.get("scope") or {}).get("selector"))
    r["scope"] = {k: (r.get("scope") or {}).get(k) for k in SCOPE_KEYS}
    if sel is not None:
        r["scope"]["selector"] = sel
    prm = {k: v for k, v in (r.get("params") or {}).items() if v is not None}
    if r.get("type") == "data_change" and isinstance(prm.get("changes"), dict):
        prm["changes"] = {kind: [{f: v for f, v in item.items() if v is not None or (kind, f) in _KEEP_NULL} for item in items]
                          for kind, items in prm["changes"].items() if items}
    r["params"] = prm
    for k in ("id", "label", "source"):
        if r.get(k) is None:
            r.pop(k, None)
    return r


def to_wire(rule: dict) -> dict:
    """Stored form -> wire form (every key of the schema present): what shared/schema/*.json validates."""
    r = normalize_rule(rule)
    out = {"id": r.get("id"), "type": r["type"], "label": r.get("label"), "description": r.get("description", ""),
           "scope": {**{k: r["scope"][k] for k in SCOPE_KEYS}, "selector": _selector_wire(r["scope"].get("selector"))},
           "params": {k: r["params"].get(k) for k in PARAM_KEYS[r["type"]]},
           "source": r.get("source")}
    if out["source"] is not None:
        out["source"] = {k: out["source"].get(k) for k in ("kind", "text", "file", "quote", "evidence")}
        if out["source"]["evidence"] is not None:
            out["source"]["evidence"] = {k: out["source"]["evidence"].get(k) for k in ("rows_for", "rows_against", "note")}
    if r["type"] == "data_change":
        ch = r["params"]["changes"]
        out["params"]["changes"] = {kind: ([{f: item.get(f) for f in CHANGE_KEYS[kind]} for item in ch[kind]] if kind in ch else None)
                                    for kind in CHANGE_KINDS}
    return out


def _selector_wire(sel):
    if not isinstance(sel, dict):
        return sel
    out = {k: sel.get(k) for k in SELECTOR_KEYS}
    if isinstance(out["exclude"], dict):
        out["exclude"] = {k: out["exclude"].get(k) for k in SELECTOR_PRODUCT_KEYS}
    return out


# ---------------------------------------------------------------- names (shared/names.json)

_NAMES = None


def load_names() -> dict:
    """shared/names.json (generated by shared/tools/make_names.py from db.sqlite)."""
    global _NAMES
    if _NAMES is None:
        import json
        with open(os.path.join(os.path.dirname(__file__), "names.json")) as f:
            _NAMES = json.load(f)
    return _NAMES


def resolve_name(text: str, kinds: tuple = ("product", "category", "supplier", "warehouse", "retailer")) -> list[dict]:
    """Ids a planner's name can mean, best first: [{"kind", "id", "name", "exact"}].

    Exact alias (case, spaces, "_" and dashes ignored) first; otherwise close spellings (typos) with
    exact=False. More than one hit, or only inexact hits, means: say which one you understood, or ask.
    Groups the data does not name ("coconut products") are not resolved here: match product names.
    """
    import difflib
    names = load_names()
    key = " ".join(text.lower().replace("_", " ").replace("–", "-").split())
    index = names["alias_index"]
    hits = [(k, i, True) for k, i in index.get(key, [])]
    if not hits:
        for alias in difflib.get_close_matches(key, list(index), n=5, cutoff=0.8):
            hits += [(k, i, False) for k, i in index[alias] if (k, i, False) not in hits]
    return [{"kind": k, "id": i, "name": name_of(k, i), "exact": e} for k, i, e in hits if k in kinds]


def name_of(kind: str, ident) -> str:
    names = load_names()
    if kind == "category":
        return ident
    table = {"product": "products", "supplier": "suppliers", "warehouse": "warehouses", "retailer": "retailers"}[kind]
    return names[table][str(ident)]["name"]


# ---------------------------------------------------------------- wording: labels and explanation templates

def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _products_phrase(ids: list[int] | None, plural: bool = False) -> str:
    """'each drink' / 'drinks', 'Olive Oil 500 ml', 'each product except Drinks' / 'all products except Drinks'."""
    if plural:
        p = _products_phrase(ids)
        if p.startswith("each of these"):
            return p[len("each of "):]
        if p == "each product":
            return "all products"
        if p.startswith("each product"):
            return "all products" + p[len("each product"):]
        if p.startswith("each "):
            return p[5:] + "s"
        return p
    names = load_names()
    cats = names["categories"]
    if ids is None:
        return "each product"
    sel = set(ids)
    for cat, members in cats.items():
        if sel == set(members):
            return f"each {cat.lower()} product" if cat in ("Pantry", "Personal Care", "Household") else f"each {cat.lower().rstrip('s')}"
    whole = [c for c, m in cats.items() if set(m) <= sel]
    rest = sel - {p for c in whole for p in cats[c]}
    excluded = [c for c, m in cats.items() if not (set(m) & sel)]
    if not rest and len(excluded) == 1:
        return f"each product except {excluded[0]}"
    if not rest and whole:
        return "each product in " + _join(whole)
    listed = _join([name_of("product", p) for p in sorted(sel)])
    return listed if len(sel) <= 3 else f"each of these {len(sel)} products ({listed})"


def _verb(phrase: str, singular: str, plural: str) -> str:
    """'each drink has' / 'Jasmine Rice 1 kg and Red Curry Paste 200 g have'."""
    return singular if phrase.startswith("each") or " and " not in phrase else plural


def _weeks_phrase(weeks: list[int] | None, default: str = "") -> str:
    if weeks is None:
        return default
    ws = sorted(weeks)
    for m, mw in MONTH_WEEKS.items():
        if ws == mw:
            return " in " + ("January", "February", "March")[m - 1]
    if len(ws) == 1:
        return f" in week {ws[0]}"
    if len(ws) == 2:
        return f" in weeks {ws[0]} and {ws[1]}"
    if ws == list(range(ws[0], ws[-1] + 1)):
        return f" from week {ws[0]} on" if ws[-1] == 13 else f" in weeks {ws[0]} to {ws[-1]}"
    return " in weeks " + _join([str(w) for w in ws])


def _ids_phrase(kind: str, ids: list[int] | None) -> str:
    return "" if ids is None else _join([name_of(kind, i) for i in ids])


def _amount(prm: dict) -> str:
    if "days" in prm:
        return f"{prm['days']:g} days of stock"
    if "units" in prm:
        return f"{prm['units']:,} units"
    return "the forecast of the next week" if prm.get("cover_weeks") == 1 else f"the forecast of the next {prm['cover_weeks']} weeks"


def describe(rule: dict) -> str:
    """The fixed explanation sentence of a rule (CONTRACT.md v0.4, RULE_MANUAL.md section 5). Deterministic:
    the same rule always reads the same, in the proposal text, GET /rules and the approval explanation."""
    r = normalize_rule(rule)
    t, s, prm = r["type"], r["scope"], r["params"]
    where = f" in {_ids_phrase('warehouse', s['warehouses'])}" if s["warehouses"] else ""
    sup = _ids_phrase("supplier", s["suppliers"])
    prods = _products_phrase(s["products"])
    if t == "stock_min":
        return (f"{prods[0].upper() + prods[1:]}{where} {_verb(prods, 'has', 'have')} at least {_amount(prm)} at the "
                f"{'start' if prm.get('at') == 'start' else 'end'} of each week{_weeks_phrase(s['weeks'])}.")
    if t == "stock_max_on_arrival":
        return f"In a week in which a new order arrives, {prods}{where} {_verb(prods, 'has', 'have')} at most {_amount(prm)}{_weeks_phrase(s['weeks'])}."
    if t == "line_max":
        what = f"of {_products_phrase(s['products'], True)}" if s["products"] is not None else ""
        whom = f" to {sup}" if sup else ""
        when = _weeks_phrase(s["weeks"], " in any week")
        if prm.get("week_basis") == "arrival":
            where = where.replace(" in ", " for ")
            when = when.replace(" in week", " arrives in week").replace(" from week", " arrives from week")
        head = (f"No order {what}{whom}{where}{when}".replace("No order  ", "No order ") if prm["max_units"] == 0
                else f"Each order line {what}{whom}{where}{when} has at most {prm['max_units']:,} units")
        head = " ".join(head.split())
        if prm.get("unless_days_below") is not None:
            head += f", unless the product has less than {prm['unless_days_below']:g} days of stock at the start of that week"
        return head + "."
    if t in ("sum_limit", "surcharge"):
        sel = " ".join(x for x in (
            f"of {_products_phrase(s['products'], True)}" if s["products"] is not None else "",
            f"to {sup}" if sup else "", f"for {_ids_phrase('warehouse', s['warehouses'])}" if s["warehouses"] else "") if x)
        if t == "surcharge":
            unit = {"orders": "order", "quantity": "unit", "spend": "euro of purchases"}[prm["measure"]]
            return f"Each {unit} {sel}{_weeks_phrase(s['weeks'])} costs {prm['amount']:g} euros extra.".replace("  ", " ")
        per = f" per {' and '.join(prm['per'])}" if prm.get("per") else " in total"
        bound = "at most" if prm["op"] == "<=" else "at least"
        val = f"{prm['value']:,.2f}".rstrip("0").rstrip(".")
        unit = {"quantity": "unit", "spend": "euro", "orders": "order"}[prm["measure"]]
        soft = (f" (soft: each {unit} over the limit costs {prm['penalty_per_unit']:g} euros)"
                if prm.get("penalty_per_unit") is not None else "")
        weeks = _weeks_phrase(s["weeks"])
        if prm["measure"] == "orders":
            text = f"{bound.capitalize()} {val} orders go {sel or 'out'}{weeks}{per}{soft}."
        else:
            verb = "have" if prm["measure"] == "quantity" else "cost"
            noun = "units" if prm["measure"] == "quantity" else "euros"
            text = f"Orders {sel}{weeks} {verb} {bound} {val} {noun}{per}{soft}."
        return " ".join(text.split())
    if t == "multiple_of":
        return " ".join(f"Each order line {('of ' + prods) if s['products'] is not None else ''} {('to ' + sup) if sup else ''} is a multiple of {prm['multiple']:,} units.".split())
    if t == "order_size_min":
        return " ".join(f"Each order {('to ' + sup) if sup else ''}{where} has at least {prm['min_units']:,} units.".split())
    if t == "lost_sales_max":
        lim = f"{prm['max_units']:,} units" if "max_units" in prm else f"{prm['max_share'] * 100:g}% of the forecast"
        return f"Lost sales of {_products_phrase(s['products'], True)}{where}{_weeks_phrase(s['weeks'])} are at most {lim} in total."
    if t == "stock_value_max":
        return f"The stock{where or ' in each warehouse'} is worth at most {prm['max_value']:,.0f} euros at the end of each week{_weeks_phrase(s['weeks'])}."
    if t == "cost_max":
        return f"The whole plan costs at most {prm['max_cost']:,.0f} euros."
    if t == "data_change":
        return "Data change: " + "; ".join(_describe_change(k, c) for k, items in _merge_weeks(prm["changes"]).items() for c in items) + "."
    return t


def _merge_weeks(changes: dict) -> dict:
    """Per-week entries with the same value (capacity, demand) read as one: 'in weeks 7 to 10'."""
    out = {}
    for kind, items in changes.items():
        if kind not in ("capacity", "demand"):
            out[kind] = items
            continue
        groups = {}
        for c in items:
            key = tuple((k, v) for k, v in c.items() if k != "week")
            groups.setdefault(key, []).append(c["week"])
        out[kind] = [dict(k, weeks=sorted(w)) for k, w in groups.items()]
    return out


def _describe_change(kind: str, c: dict) -> str:
    lane = (lambda: f"{name_of('product', c['product'])} from {name_of('supplier', c['supplier'])}"
            if c.get("product") is not None else f"every product from {name_of('supplier', c['supplier'])}")
    weeks = _weeks_phrase(c.get("weeks"))
    if kind == "price":
        return f"{lane()} costs {c['price']:g} euros{weeks}"
    if kind == "price_pct":
        return f"{lane()} costs {abs(c['pct']):g}% {'more' if c['pct'] >= 0 else 'less'}{weeks}"
    if kind == "lead_time":
        return f"{lane()} has a lead time of {c['lead_time_weeks']} weeks"
    if kind == "lead_time_delta":
        return f"{lane()} has a lead time {abs(c['weeks_delta'])} week{'s' if abs(c['weeks_delta']) != 1 else ''} {'longer' if c['weeks_delta'] >= 0 else 'shorter'}"
    if kind == "min_order_quantity":
        return f"{lane()} has a minimum order quantity of {c['min_order_quantity']:,}"
    if kind == "lane":
        return (f"{name_of('supplier', c['supplier'])} delivers {name_of('product', c['product'])} at {c['price']:g} euros, "
                f"lead time {c['lead_time_weeks']} weeks, minimum {c['min_order_quantity']:,}")
    if kind == "capacity":
        return f"{name_of('warehouse', c['warehouse'])} holds at most {c['capacity']:,} units{weeks}"
    if kind == "capacity_pct":
        return f"{name_of('warehouse', c['warehouse'])} capacity {c['pct']:+g}%{weeks}"
    if kind == "demand":
        return f"forecast of {name_of('product', c['product'])} in {name_of('warehouse', c['warehouse'])} is {c['quantity']:,}{weeks}"
    if kind == "demand_pct":
        at = name_of("retailer", c["retailer"]) if c.get("retailer") else (name_of("warehouse", c["warehouse"]) if c.get("warehouse") else "both warehouses")
        return f"forecast of {name_of('product', c['product'])} at {at} {c['pct']:+g}%{weeks}"
    if kind == "attribute":
        return f"{c['entity']} {name_of(c['entity'], c['id'])}: {c['field']} is {c['value']}"
    return kind


def label_of(rule: dict, max_len: int = 60) -> str:
    """Short default label for lists and for finding a rule again ("drop the Castorella closure")."""
    r = normalize_rule(rule)
    if r.get("label"):
        return r["label"]
    d = describe(r)
    return d if len(d) <= max_len else d[: max_len - 1].rsplit(" ", 1)[0] + "…"


# ---------------------------------------------------------------- ids and undo

def next_rule_id(used_ids: list[str]) -> str:
    """R1, R2, ... never reused inside a conversation (until /reset), even after a rule is removed, so a
    rule id in the history always means the same rule."""
    nums = [int(i[1:]) for i in used_ids if isinstance(i, str) and i[1:].isdigit()]
    return f"R{max(nums, default=0) + 1}"


def invert_ops(entry: dict) -> list[dict]:
    """Ops that undo one approved proposal. `entry` is one item of the service's history:
    {"proposal": n, "ops": [...]} where each remove op also carries the removed rule ("rule": {...}).
    "Undo the last change" = invert_ops(history[-1]): remove what it added, add back what it removed
    (with its old id)."""
    out = [{"op": "remove", "rule_id": op["rule"]["id"]} for op in entry["ops"] if op["op"] == "add"]
    out += [{"op": "add", "rule": op["rule"]} for op in entry["ops"] if op["op"] == "remove"]
    return out
