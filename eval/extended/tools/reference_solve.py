"""Reference solver for our own test cases (evaluation only, NOT the team's solver).

It answers one question: "what does a near-optimal plan cost when the plan must pass exactly these checker
checks with exactly these data changes?" That is how the organisers' reference_cost is defined
(INTERFACE.md section 4), so we compute ours the same way instead of guessing it.

How:
1. Load the data with tests/checker.py (load_data + apply_changes), so the data changes are applied by the
   very code that grades the plan (per-week prices and capacities included).
2. Build the kit planner's CP-SAT model (planner/planner.py) on that data. Two things the kit planner cannot
   express are added here: a price that differs by order week, and a capacity that differs by week.
3. Turn every check of the case into a constraint (same translation as docs/contract-review/scratch_solve.py),
   check by check, so the solver enforces exactly what the checker grades.
4. Solve with the planner's fixed settings, then grade the plan with tests/checker.py. The cost we store is
   the checker's cost, never the solver's.

Calibration against the 17 kit cases: see eval/extended/README.md ("How reliable are the reference costs").

    python eval/extended/tools/reference_solve.py examples/cases/ex-03.json --time 60
"""

import argparse
import json
import math
import os
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path[:0] = [os.path.join(REPO, "planner"), os.path.join(REPO, "tests")]
import checker  # noqa: E402
import planner  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402

S = planner.MONEY_SCALE
DB = os.path.join(REPO, "data", "db.sqlite")
_BASE = None


def base_data() -> dict:
    global _BASE
    if _BASE is None:
        _BASE = checker.load_data(DB)
    return _BASE


def planner_data(cdata: dict) -> planner.Data:
    """The checker's data dict (changes applied) as the planner's Data. Lanes without lead time are skipped,
    exactly like planner.load_data does."""
    last = cdata["weeks"][-1]
    lanes, skipped, lowest = {}, [], {}
    for (s, p), lane in cdata["lanes"].items():
        # checker.plan_cost: remaining stock is valued at the lowest price in the LAST week, over all lanes.
        price_last = checker.price_in_week(lane, last)
        lowest[p] = min(price_last, lowest.get(p, price_last))
        if lane["lead_time_weeks"] is None:
            skipped.append({"SupplierId": s, "ProductId": p, "reason": "lead time is missing"})
            continue
        lanes[s, p] = dict(lane)
    return planner.Data(
        cdata["weeks"], cdata["planning_start"], cdata["products"], cdata["suppliers"], lanes,
        cdata["warehouses"], cdata["demand"], cdata["stock"], cdata["open_arrivals"], lowest, skipped)


def build(cdata: dict):
    data = planner_data(cdata)
    # The kit model bounds end stock by the base capacity; with a capacity change that is still a valid
    # upper bound only if the change lowers capacity. Raise the bound first if a week gets more.
    top = {w: max([wh["capacity"]] + list(wh["capacity_by_week"].values())) for w, wh in cdata["warehouses"].items()}
    data.warehouses = {w: {"name": wh["name"], "capacity": top[w]} for w, wh in cdata["warehouses"].items()}
    m = planner.build_model(data)
    cm = m.cp_model
    # Per-week capacity (checker.capacity_in_week).
    for w, wh in cdata["warehouses"].items():
        for wk, cap in wh["capacity_by_week"].items():
            cm.add(sum(m.end_stock[p, w, wk] for p in data.products) <= cap)
        if top[w] != wh["capacity"]:
            for wk in data.weeks:
                if wk not in wh["capacity_by_week"]:
                    cm.add(sum(m.end_stock[p, w, wk] for p in data.products) <= wh["capacity"])
    # Per-week price (checker.price_in_week): correct the purchase cost term of those lines.
    for key, var in m.quantity.items():
        lane = cdata["lanes"][key[0], key[1]]
        if key[3] in lane["price_by_week"]:
            delta = round(lane["price_by_week"][key[3]] * S) - round(lane["price"] * S)
            if delta:
                m.cost_terms.append(delta * var)
    return data, m


def week_price(cdata, key):
    return checker.price_in_week(cdata["lanes"][key[0], key[1]], key[3])


def add_check(m, data, cdata, c):
    """One checker check -> CP-SAT constraints. Mirrors checker.check_violations branch by branch."""
    cm, t = m.cp_model, c["type"]
    if t in ("end_stock_min", "start_stock_min"):
        src = m.end_stock if t == "end_stock_min" else m.start_stock
        for p, w, wk, u in c["items"]:
            cm.add(src[p, w, wk] >= u)
    elif t == "start_stock_max_on_arrival":
        for p, w, wk, u in c["items"]:
            for k in m.quantity:
                if k[1] == p and k[2] == w and k[3] + data.lanes[k[0], p]["lead_time_weeks"] == wk:
                    cm.add(m.start_stock[p, w, wk] <= u).only_enforce_if(m.line_ordered[k])
    elif t == "line_max":
        for s, p, w, wk, mx, below in c["items"]:
            k = (s, p, w, wk)
            if k not in m.quantity:
                continue
            if below is None:
                cm.add(m.quantity[k] <= mx)
                continue
            low = cm.new_bool_var("")
            cm.add(m.start_stock[p, w, wk] <= below - 1).only_enforce_if(low)
            cm.add(m.start_stock[p, w, wk] >= below).only_enforce_if(low.Not())
            cm.add(m.quantity[k] <= mx).only_enforce_if(low.Not())
    elif t in ("sum", "order_size_min", "multiple"):
        f = [c.get("suppliers"), c.get("products"), c.get("warehouses"), c.get("weeks")]
        sel = [k for k in m.quantity if all(a is None or k[i] in a for i, a in enumerate(f))]
        if t == "multiple":
            for k in sel:
                n = cm.new_int_var(0, 10**7, "")
                cm.add(m.quantity[k] == c["multiple"] * n)
            return
        orders = {}
        for k in sel:
            orders.setdefault((k[0], k[2], k[3]), []).append(k)
        ys = {}
        for o, ks in orders.items():
            y = cm.new_bool_var("")
            for k in ks:
                cm.add(m.line_ordered[k] <= y)
            cm.add(y <= sum(m.line_ordered[k] for k in ks))
            ys[o] = y
        if t == "order_size_min":
            for o, ks in orders.items():
                cm.add(sum(m.quantity[k] for k in ks) >= c["value"] * ys[o])
            return
        meas = c["measure"]
        if meas == "quantity":
            tot, scale = sum(m.quantity[k] for k in sel), 1
        elif meas == "spend":
            tot, scale = sum(round(week_price(cdata, k) * S) * m.quantity[k] for k in sel), S
        else:
            tot, scale = sum(ys.values()), 1
        val = round(c["value"] * scale)
        if c.get("penalty") is not None:
            over = cm.new_int_var(0, 10**10, "")  # coef (<= 1e6 per unit) x bound stays far below int64
            if c["op"] == "<=":
                cm.add(over >= tot - val)
            else:
                cm.add(over >= val - tot)
            m.cost_terms.append(round(c["penalty"] * S / scale) * over)
        elif c["op"] == "<=":
            cm.add(tot <= val)
        else:
            cm.add(tot >= val)
    elif t == "lost_sales_max":
        f = [c.get("products"), c.get("warehouses"), c.get("weeks")]
        cm.add(sum(v for k, v in m.lost_sales.items() if all(a is None or k[i] in a for i, a in enumerate(f))) <= c["value"])
    elif t == "stock_value_max":
        for w, wk, mx in c["items"]:
            cm.add(sum(round(u * S) * m.end_stock[int(p), w, wk] for p, u in c["unit_values"].items()) <= round(mx * S))
    elif t == "cost_max":
        m.cost_max.append(c["value"])
    else:
        raise ValueError(t)


def solve(rules: list, data_changes: dict | None, det_time: float = 60.0, workers: int = 8) -> dict:
    """rules: [{"rule","checks"}] as in a case file. Returns status, checker cost, validity and the plan."""
    cdata = checker.apply_changes(base_data(), data_changes or {})
    data, m = build(cdata)
    m.cost_max = []
    for r in rules:
        for c in r["checks"]:
            add_check(m, data, cdata, c)
    for v in m.cost_max:  # the objective terms are exactly the plan cost (+ penalties)
        m.cp_model.add(sum(m.cost_terms) <= round(v * S))
    t0 = time.time()
    m.cp_model.minimize(sum(m.cost_terms))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = 1
    solver.parameters.interleave_search = True
    solver.parameters.max_deterministic_time = det_time
    status = solver.solve(m.cp_model)
    secs = round(time.time() - t0, 1)
    if status == cp_model.INFEASIBLE:
        return {"status": "INFEASIBLE", "secs": secs}
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"status": solver.status_name(status), "secs": secs}
    orders = [{"SupplierId": k[0], "ProductId": k[1], "WarehouseId": k[2], "OrderWeek": k[3], "Quantity": solver.value(v)}
              for k, v in sorted(m.quantity.items()) if solver.value(v) > 0]
    res = checker.check_plan(base_data(), orders, rules, data_changes)
    return {
        "status": solver.status_name(status), "secs": secs,
        "cost": round(res["cost"], 2), "solver_cost": round(solver.objective_value / S, 2),
        "bound": round(solver.best_objective_bound / S, 2),
        "valid": res["valid"], "all_rules_obeyed": res["all_rules_obeyed"],
        "broken": {k: v["violations"][:2] for k, v in res["rules"].items() if not v["obeyed"]},
        "basic_violations": res["basic_violations"], "orders": orders,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("case")
    ap.add_argument("--time", type=float, default=60.0)
    a = ap.parse_args()
    case = json.load(open(a.case))
    for i, turn in enumerate(case["turns"]):
        aa = turn.get("after_approval")
        if not aa:
            continue
        r = solve(aa["rules"], aa["data_changes"], a.time)
        r.pop("orders", None)
        print(case["id"], "turn", i + 1, "kit/ours reference:", aa["reference_cost"], json.dumps(r), flush=True)


if __name__ == "__main__":
    main()
