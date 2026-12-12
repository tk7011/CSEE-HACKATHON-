"""Optional progressive repair. No mutable model survives a solve."""

import copy
import os
import threading
from pathlib import Path
from time import monotonic

from ortools.sat.python import cp_model

from shared import rules as contract

from .engine import matches

_memory = threading.local()
DIMS = ("suppliers", "products", "warehouses", "weeks")


def diagnostics():
    return getattr(_memory, "diag", ("cold", []))


def set_source(source):
    _memory.source = source


def source():
    return getattr(_memory, "source", "cold")


def reset():
    set_source("cold")
    _memory.last = None
    _memory.diag = ("cold", [])


def identity(path):
    path = Path(path).resolve()
    stat = path.stat()
    return path, stat.st_ino, stat.st_mtime_ns, stat.st_size


def remember(path, active, orders):
    _memory.last = identity(path), copy.deepcopy(active), copy.deepcopy(orders)


def previous(path, active):
    last = getattr(_memory, "last", None)
    if last and last[0] == identity(path) and any(r in last[1] for r in active):
        return last[1:]
    return None


def quantities(orders):
    return {
        (o["SupplierId"], o["ProductId"], o["WarehouseId"], o["OrderWeek"]): o[
            "Quantity"
        ]
        for o in orders
    }


def neighborhoods(model, old, active, prior):
    """Expand via inventory chains, then shared order fees and nearby weeks."""
    keys = set(model.quantity)
    changed = [r for r in old if r not in active] + [r for r in active if r not in old]
    if not changed or any(r["type"] in ("data_change", "cost_max") for r in changed):
        return []
    # For one new hard spending cap, resize existing purchases or defer
    # them to the first week outside the cap. Global search still follows.
    if os.getenv("SOLVER_BUDGET_REPAIR", "1") == "1" and len(changed) == 1 and prior:
        rule = changed[0]
        params = rule["params"]
        if (
            rule in active
            and rule["type"] == "sum_limit"
            and params.get("measure") == "spend"
            and params.get("op") == "<="
            and not params.get("per")
            and params.get("penalty_per_unit") is None
        ):
            scoped = matches(prior, rule["scope"], DIMS)
            weeks = rule["scope"].get("weeks")
            if (
                weeks
                and scoped
                and all(k in keys for k in prior)
                and sum(prior[k] * model.price(k) for k in scoped) > params["value"]
            ):
                after = max(weeks) + 1
                lanes = {k[:3] for k in scoped}
                free = {
                    k for k in keys if k[:3] in lanes and (k in prior or k[3] == after)
                }
                if len(free) < len(keys):
                    return [("budget", free, 0.30)]
    direct = set()
    for r in changed:
        scope = dict(r["scope"])
        if r["type"].startswith("stock") or r["params"].get("week_basis") == "arrival":
            scope["weeks"] = None
        direct.update(matches(keys, scope, DIMS))
    # Include previously zero alternatives. A closure can force a different supplier.
    stocked = {(p, w) for _, p, w, _ in direct}
    local = {k for k in keys if k[1:3] in stocked}
    if not local or local == keys:
        return []
    linked = {
        (s, w, t + offset)
        for s, p, w, t in local
        if (s, p, w, t) in prior
        for offset in (-1, 0, 1)
    }
    expanded = local | {k for k in keys if (k[0], k[2], k[3]) in linked}
    regions = [("local", local, 0.18)]
    if len(local) < len(expanded) < len(keys):
        regions.append(("expanded", expanded, 0.40))
    return regions


def search(model, active, path, history, deadline, trace=None, *, demand_mode=None):
    """Restricted infeasibility proves nothing globally. Rank by verified cost only."""
    trace = [] if trace is None else trace
    old, orders = history if history else ([], [])
    prior = quantities(orders)
    best = None
    if history:
        report = contract.check_plan(path, orders, active)
        if report["valid"] and report["all_rules_obeyed"]:
            best = (report["cost"], orders, "previous")
    start = monotonic()
    regions = neighborhoods(model, old, active, prior) if history else []
    hints = prior
    if history and demand_mode:
        from .demand import prepare

        previous_data = contract.apply_rule_changes(contract.load_data(path), old)
        hints, custom = prepare(model, previous_data, prior, demand_mode)
        if custom is not None:
            regions = custom
    if os.getenv("SOLVER_REPAIR") == "hint":
        regions = []
    full_hint = None
    proved = False
    for name, free, share in regions + [("global", None, 1.0)]:
        cutoff = start + share * (deadline - start)
        if cutoff - monotonic() < 0.20 and free is not None:
            continue
        cp = model.cp_model.clone() if free is not None else model.cp_model
        if full_hint is not None:
            for i, value in enumerate(full_hint):
                cp.add_hint(cp.get_int_var_from_proto_index(i), value)
        for key, var in model.quantity.items():
            value = hints.get(key, 0)
            if free is not None and key not in free:
                cp.add(var == prior.get(key, 0))
            elif (
                full_hint is None
                and history
                and value
                and value <= max(var.proto.domain)
            ):
                cp.add_hint(var, value)
        engine = cp_model.CpSolver()
        engine.parameters.num_workers = 4
        engine.parameters.random_seed = 1
        left = cutoff - monotonic() - 0.08
        if left <= 0:
            continue
        engine.parameters.max_time_in_seconds = left
        status = engine.solve(cp)
        if status == cp_model.MODEL_INVALID:
            raise ValueError(cp.validate())
        if free is None and status == cp_model.INFEASIBLE:
            proved = True
        cost = None
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            candidate = [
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
            report = contract.check_plan(path, candidate, active)
            if report["valid"] and report["all_rules_obeyed"]:
                cost = report["cost"]
                if best is None or cost <= best[0]:
                    best = cost, candidate, name
                    full_hint = list(engine.response_proto.solution)
        if trace is not None:
            trace.append(
                (
                    name,
                    len(free) if free is not None else len(model.quantity),
                    engine.status_name(status),
                    cost,
                )
            )
    _memory.diag = (best[2] if best else "none", trace)
    return best, proved
