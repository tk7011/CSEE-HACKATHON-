"""Contract v0.6.1 solver. The service owns the previous approved plan."""

import os
from collections import defaultdict
from time import monotonic

from ortools.sat.python import cp_model

from planner import planner  # noqa: F401 - retained for demo_stock and check_examples
from shared import rules as contract

from . import repair
from .engine import PurchaseModel


def failure(status, reason):
    return {
        "status": status,
        "reason": reason,
        "orders": [],
        "cost": None,
        "rule_effects": {},
    }


def capacity_conflict(data, checks):
    """Lower bound with no new deliveries, plus mandatory end-of-week floors."""
    floors = defaultdict(int)
    for check in checks:
        if check["type"] == "end_stock_min":
            for p, w, t, minimum in check["items"]:
                floors[p, w, t] = max(floors[p, w, t], minimum)
    for w, wh in data["warehouses"].items():
        stock = {p: data["stock"].get((p, w), 0) for p in data["products"]}
        for t in data["weeks"]:
            for p, prior in stock.items():
                key = p, w, t
                stock[p] = max(
                    floors[key],
                    prior + data["open_arrivals"].get(key, 0) - data["demand"][key],
                )
            required = sum(stock.values())
            room = wh["capacity_by_week"].get(t, wh["capacity"])
            if required > room:
                return (
                    f"{wh['name']} week {t}: minimum inventory {required} exceeds "
                    f"capacity {room} by {required - room} units."
                )
    return None


def cached_history(db_path):
    """The service cache is optional. Its stored cost is never trusted."""
    try:
        from service import basic_plan

        plan = basic_plan.load(db_path)
        if plan and contract.check_plan(db_path, plan["orders"], [])["valid"]:
            return [], plan["orders"]
    except (
        ImportError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        AttributeError,
    ):
        # A corrupt optional cache cannot be allowed to break the cold path.
        return None
    return None


def solve(rules: list[dict], db_path: str, time_limit_s: float = 120.0) -> dict:
    deadline = monotonic() + time_limit_s
    timeout = failure("timeout", "No verified plan within the solve budget.")
    if time_limit_s <= 0:
        return timeout
    mode = os.getenv("SOLVER_REPAIR", "targeted")
    repair.set_source("cold")
    active = [contract.normalize_rule(r) for r in rules]
    base = contract.load_data(db_path)
    for r in active:
        problems = contract.validate_rule(r)
        if problems:
            raise ValueError(", ".join(problems))
    data = contract.apply_rule_changes(base, active)
    checks = []
    effects = {}
    for i, rule in enumerate(active, 1):
        checks.extend(contract.rule_to_checks(rule, data))
        effects[rule.get("id", f"R{i}")] = rule.get("description") or contract.describe(
            rule
        )
    conflict = capacity_conflict(data, checks)
    if conflict:
        return failure("infeasible", conflict)
    if monotonic() >= deadline:
        return timeout
    model = PurchaseModel(data)
    for check in checks:
        model.enforce(check)
    model.finish()
    if monotonic() >= deadline:
        return timeout
    if mode in ("targeted", "progressive", "hint"):
        history = repair.previous(db_path, active)
        if history:
            repair.set_source("previous")
        elif mode == "targeted":
            history = cached_history(db_path)
            if history:
                repair.set_source("cache")
        best, proved = repair.search(
            model,
            active,
            db_path,
            history,
            deadline,
            demand_mode="targeted" if mode == "targeted" else None,
        )
        if best is None:
            if proved:
                return failure(
                    "infeasible",
                    "No plan satisfies the active rules and base constraints.",
                )
            return timeout
        cost, orders, _ = best
        repair.remember(db_path, active, orders)
        return verified_result(data, active, orders, cost, effects)
    engine = cp_model.CpSolver()
    engine.parameters.num_workers = 4
    engine.parameters.random_seed = 1
    remaining = deadline - monotonic() - 0.1
    if remaining <= 0:
        return timeout
    engine.parameters.max_time_in_seconds = remaining
    status = engine.solve(model.cp_model)
    if status == cp_model.INFEASIBLE:
        return failure(
            "infeasible",
            "No plan satisfies the base requirements and "
            + (", ".join(effects) or "the supplied data")
            + ".",
        )
    if status == cp_model.MODEL_INVALID:
        raise ValueError(model.cp_model.validate())
    if status == cp_model.UNKNOWN:
        return timeout
    orders = [
        {
            "SupplierId": s,
            "ProductId": p,
            "WarehouseId": w,
            "OrderWeek": t,
            "Quantity": q,
        }
        for (s, p, w, t), var in sorted(model.quantity.items())
        if (q := engine.value(var))
    ]
    report = contract.check_plan(db_path, orders, active)
    if not report["valid"] or not report["all_rules_obeyed"]:
        raise RuntimeError(
            f"Plan failed validation: {report['basic_violations']} {report['rules']}"
        )
    return verified_result(data, active, orders, report["cost"], effects)


def verified_result(data, active, orders, cost, effects):
    """Report the winning plan, which may come from any phase or the prior turn."""
    lines = repair.quantities(orders)
    simulation = contract.checker.simulate(data, lines)
    for i, rule in enumerate(active, 1):
        rid = rule.get("id", f"R{i}")
        if rule["type"] in ("multiple_of", "sum_limit", "order_size_min", "surcharge"):
            from .engine import matches

            keys = matches(
                lines,
                rule["scope"],
                ("suppliers", "products", "warehouses", "weeks"),
            )
            placed = keys
            units = sum(lines[k] for k in placed)
            effects[rid] += f" In scope: {units} units on {len(placed)} order lines."
        elif rule["type"] == "stock_min":
            check_items = [
                item for c in contract.rule_to_checks(rule, data) for item in c["items"]
            ]
            source = (
                simulation["start_stock"]
                if rule["params"].get("at") == "start"
                else simulation["end_stock"]
            )
            tight = sum(source[p, w, t] == floor for p, w, t, floor in check_items)
            effects[rid] += (
                f" At the minimum in {tight} of {len(check_items)} stock checks."
            )
    return {
        "status": "ok",
        "reason": None,
        "orders": orders,
        "cost": cost,
        "rule_effects": effects,
    }
