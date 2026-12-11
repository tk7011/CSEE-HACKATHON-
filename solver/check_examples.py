"""Offline diagnostic only. Never import in production. Uses published checks as inputs."""
import json
import runpy
from pathlib import Path
from ortools.sat.python import cp_model
from .solve import planner
from . import constraints as ops

root = Path(__file__).resolve().parents[1]


def apply(model, data, check):
    kind = check["type"]
    if kind == "end_stock_min":
        for p, w, t, minimum in check["items"]:
            model.cp_model.add(model.end_stock[p, w, t] >= minimum)
    elif kind in ("line_max", "start_stock_max_on_arrival"):
        for row in check["items"]:
            if kind == "line_max":
                ops.line_limit(model, *row)
            else:
                ops.arrival_limit(model, data, *row)
    elif kind in ("multiple", "sum"):
        filters = [check.get(f) for f in ("suppliers","products","warehouses","weeks")]
        keys = [k for k in model.quantity if all(ids is None or v in ids for v, ids in zip(k, filters))]
        if kind == "multiple":
            ops.pack_size(model, keys, check["multiple"])
        else:
            assert check["measure"] in ("quantity", "spend") and check.get("penalty") is None
            price = lambda k: data.lanes[k[:2]]["price"]
            ops.total_limit(model, keys, check["op"], check["value"],
                            price if check["measure"] == "spend" else None)
    else:
        raise ValueError(kind)


def run():
    checker = runpy.run_path(str(root / "tests/checker.py"))
    db = str(root / "data/db.sqlite")
    data = planner.load_data(db)
    original = checker["load_data"](db)
    count = failures = 0
    for path in sorted((root / "examples/cases").glob("ex-*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        for index, turn in enumerate(case["turns"], 1):
            a = turn.get("after_approval")
            if not a:
                continue
            count += 1
            m = planner.build_model(data)
            changes = a.get("data_changes") or {}
            assert set(changes) <= {"capacity"}
            for c in changes.get("capacity", []):
                ops.capacity_limit(m, data, c["warehouse"], c["week"], c["capacity"])
            for rule in a["rules"]:
                for check in rule["checks"]:
                    apply(m, data, check)
            s = cp_model.CpSolver()
            s.parameters.num_workers = 4
            s.parameters.max_time_in_seconds = 8
            m.cp_model.minimize(sum(m.cost_terms))
            s.parameters.stop_after_first_solution = True
            status = s.solve(m.cp_model)
            ok = False
            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                orders = [dict(SupplierId=i, ProductId=p, WarehouseId=w, OrderWeek=t,
                               Quantity=s.value(q)) for (i,p,w,t), q in m.quantity.items() if s.value(q)]
                report = checker["check_plan"](original, orders, a["rules"], changes)
                ok = report["valid"] and report["all_rules_obeyed"]
            failures += int(not ok)
            print(path.stem, index, s.status_name(status), "PASS" if ok else "FAIL", flush=True)
    print(f"{count-failures}/{count} approval snapshots feasible and verified. No cost scoring.")
    if failures or not count:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
