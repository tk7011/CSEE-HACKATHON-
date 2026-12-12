"""Offline v0.5 strategy comparison. Run as python -m solver.compare."""

import argparse
import csv
import json
from pathlib import Path
from statistics import median
from time import monotonic

from ortools.sat.python import cp_model

from shared import rules as contract

from .engine import PurchaseModel

ROOT = Path(__file__).resolve().parents[1]
DB = str(ROOT / "data/db.sqlite")
METHODS = ("default", "lp", "lns", "hybrid")


def optimize(active, method, seconds, seed=1):
    """Use one common deadline including building, hint transfer and validation."""
    start = monotonic()
    data = contract.apply_rule_changes(contract.load_data(DB), active)
    model = PurchaseModel(data)
    for rule in active:
        for check in contract.rule_to_checks(rule, data):
            model.enforce(check)
    model.finish()
    cp = model.cp_model
    best, winner = None, None
    phases = [("lp", 0.55), ("lns", 1.0)] if method == "hybrid" else [(method, 1.0)]
    for strategy, fraction in phases:
        search = cp_model.CpSolver()
        p = search.parameters
        p.num_workers = 4
        p.random_seed = seed
        if strategy == "lp":
            p.subsolvers.extend(["max_lp", "reduced_costs", "default_lp"])
        elif strategy == "lns":
            p.use_lns_only = True
        elif strategy != "default":
            raise ValueError(strategy)
        remaining = start + seconds * fraction - monotonic() - 0.1
        if remaining <= 0:
            continue
        p.max_time_in_seconds = remaining
        status = search.solve(cp)
        if status == cp_model.MODEL_INVALID:
            raise ValueError(search.solution_info())
        if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            continue
        orders = [
            {
                "SupplierId": s,
                "ProductId": prod,
                "WarehouseId": w,
                "OrderWeek": t,
                "Quantity": q,
            }
            for (s, prod, w, t), var in sorted(model.quantity.items())
            if (q := search.value(var))
        ]
        checked = contract.check_plan(DB, orders, active)
        if not checked["valid"] or not checked["all_rules_obeyed"]:
            raise RuntimeError(f"Rejected plan from {strategy}")
        if best is None or checked["cost"] < best["cost"]:
            best = {"orders": orders, "cost": checked["cost"]}
            winner = strategy
        if status == cp_model.OPTIMAL:
            break
        if fraction < 1:
            # Give LNS a complete feasible solution. It may improve or retain it.
            for i, value in enumerate(search.response_proto.solution):
                cp.add_hint(cp.get_int_var_from_proto_index(i), value)
    return best, winner, monotonic() - start


def snapshots():
    fixtures = json.loads(
        (ROOT / "shared/rules_fixtures.json").read_text(encoding="utf-8")
    )
    for name, case in fixtures["cases"].items():
        active = {}
        for i, turn in enumerate(case["turns"], 1):
            if not turn.get("ops"):
                continue
            for op in turn["ops"]:
                if op["op"] == "add":
                    active[op["rule"]["id"]] = op["rule"]
                elif op["op"] == "remove":
                    del active[op["rule_id"]]
                else:
                    raise ValueError(op)
            yield f"{name}:{i}", list(active.values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="ex-01:1,ex-10:1,ex-16:8")
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--out", type=Path, default=ROOT / ".venv" / "comparison.csv")
    args = parser.parse_args()
    cases = dict(snapshots())
    chosen = list(cases) if args.cases == "all" else args.cases.split(",")
    if set(chosen) - cases.keys() or args.seconds <= 0 or args.repeats < 1:
        parser.error("Use positive limits and case:turn IDs, or all.")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    scores = {m: [] for m in METHODS}
    with args.out.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "case",
                "seed",
                "method",
                "plan_from",
                "elapsed_s",
                "valid",
                "cost",
                "reference",
                "gap_pct",
            ]
        )
        for rep in range(args.repeats):
            for j, label in enumerate(chosen):
                offset = (rep + j) % len(METHODS)
                for method in METHODS[offset:] + METHODS[:offset]:
                    plan, source, elapsed = optimize(
                        cases[label], method, args.seconds, rep + 1
                    )
                    name, turn = label.split(":")
                    path = ROOT / "examples/cases" / (name + ".json")
                    a = json.loads(path.read_text(encoding="utf-8"))["turns"][
                        int(turn) - 1
                    ]["after_approval"]
                    ref = a["reference_cost"]
                    cost = gap = None
                    if plan is not None:
                        report = contract.checker.check_plan(
                            contract.load_data(DB),
                            plan["orders"],
                            a["rules"],
                            a.get("data_changes"),
                        )
                        if report["valid"] and report["all_rules_obeyed"]:
                            cost = report["cost"]
                            gap = 100 * (cost / ref - 1)
                            scores[method].append(gap)
                    writer.writerow(
                        [
                            label,
                            rep + 1,
                            method,
                            source,
                            round(elapsed, 3),
                            cost is not None,
                            cost,
                            ref,
                            gap,
                        ]
                    )
                    out.flush()
                    summary = (
                        "NO VERIFIED PLAN"
                        if cost is None
                        else f"EUR {cost:.2f} {gap:+.2f}%"
                    )
                    print(
                        label,
                        rep + 1,
                        method,
                        source,
                        f"{elapsed:.2f}s",
                        summary,
                        flush=True,
                    )
    for method, gaps in scores.items():
        print(
            method,
            len(gaps),
            "/",
            len(chosen) * args.repeats,
            "valid; median gap",
            round(median(gaps), 2) if gaps else "-",
        )
    print(args.out)


if __name__ == "__main__":
    main()
