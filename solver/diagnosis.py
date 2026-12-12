"""Explain inventory infeasibility without changing the requested plan or solver history."""

from collections import defaultdict
from copy import deepcopy
from math import ceil
from time import monotonic

from ortools.sat.python import cp_model

from shared import rules

from .engine import PurchaseModel


def capacity_conflict(data, checks):
    """Propagate a lower bound. Open arrivals cannot be cancelled. Capacity is measured after sales."""
    start, end = defaultdict(int), defaultdict(int)
    for check in checks:
        if check["type"] not in ("start_stock_min", "end_stock_min"):
            continue
        floors = start if check["type"] == "start_stock_min" else end
        for p, w, t, minimum in check["items"]:
            floors[p, w, t] = max(floors[p, w, t], minimum)
    for w, wh in data["warehouses"].items():
        stock = {p: data["stock"].get((p, w), 0) for p in data["products"]}
        for t in data["weeks"]:
            for p, prior in stock.items():
                key = p, w, t
                incoming = prior + data["open_arrivals"].get(key, 0)
                stock[p] = max(
                    end[key], max(incoming, start[key]) - data["demand"][key]
                )
            need = sum(stock.values())
            room = wh["capacity_by_week"].get(t, wh["capacity"])
            if need > room:
                return (
                    f"{wh['name']} needs at least {need} units in storage at the end of week {t}. "
                    f"Warehouse capacity is {room} units, so at least {need - room} units would not fit"
                )
    return None


def alternative(data, active, path, deadline):
    """Change one minimum only. No evaluation thresholds, reference plans or implicit approval."""
    if deadline - monotonic() < 0.35:
        return None
    targets = [i for i, r in enumerate(active) if r["type"] == "stock_min"]
    if not targets:
        return None
    index = targets[-1]
    rule = active[index]
    kind = next(k for k in ("days", "units", "cover_weeks") if k in rule["params"])
    requested = rule["params"][kind]
    if requested <= 1:
        return None
    # Maximize a positive whole-number alternative within the same time budget.
    limit = min(deadline, monotonic() + 2.0)
    model = PurchaseModel(data)
    cp = model.cp_model
    upper = min(ceil(requested) - 1, 1000000000)
    if kind == "cover_weeks":
        upper = min(upper, len(data["weeks"]))
    value = cp.new_int_var(1, upper, "alternative")
    for i, r in enumerate(active):
        for check in rules.rule_to_checks(r, data):
            if i != index:
                model.enforce(check)
                continue
            stocks = (
                model.start_stock
                if check["type"] == "start_stock_min"
                else model.end_stock
            )
            for p, w, t, _ in check["items"]:
                stock = stocks[p, w, t]
                if kind == "days":
                    cp.add(
                        stock * (7 * len(data["weeks"]))
                        >= value * rules.forecast_total(data, p, w)
                    )
                elif kind == "units":
                    cp.add(stock >= value)
                else:
                    totals = [0]
                    for offset in range(1, upper + 1):
                        totals.append(
                            totals[-1] + data["demand"].get((p, w, t + offset), 0)
                        )
                    floor = cp.new_int_var(0, max(totals), "forecast_floor")
                    cp.add_element(value, totals, floor)
                    cp.add(stock >= floor)
    model.finish()  # keep every cost cap, including surcharges
    cp.maximize(value)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 4
    solver.parameters.random_seed = 1
    remaining = limit - monotonic() - 0.15
    if remaining <= 0:
        return None
    solver.parameters.max_time_in_seconds = remaining
    status = solver.solve(cp)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE) or monotonic() >= deadline:
        return None
    number = solver.value(value)
    orders = [
        {
            "SupplierId": s,
            "ProductId": p,
            "WarehouseId": w,
            "OrderWeek": t,
            "Quantity": q,
        }
        for (s, p, w, t), var in model.quantity.items()
        if (q := solver.value(var))
    ]
    revised = deepcopy(active)
    revised[index]["params"][kind] = number
    if rules.validate_rule(revised[index]):
        return None
    report = rules.check_plan(path, orders, revised)
    if not report["valid"] or not report["all_rules_obeyed"] or monotonic() > deadline:
        return None
    label = rule.get("id") or f"rule {index + 1}"
    unit = {"units": "units", "days": "days", "cover_weeks": "weeks of forecast cover"}[
        kind
    ]
    return (
        f"A verified plan fits if you lower the stock minimum for {label} "
        f"from {requested} to {number} {unit} and keep all other rules unchanged"
    )


def explain(reason, data, active, path, deadline):
    try:
        suggestion = alternative(data, active, path, deadline)
    except (ValueError, TypeError, KeyError, OverflowError, RuntimeError, IndexError):
        # Optional advice must never invalidate a proven diagnosis.
        suggestion = None
    return reason.rstrip(".") + (". " + suggestion if suggestion else "")
