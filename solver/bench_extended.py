"""Offline extended benchmark. Run from repo root with python -m solver.bench_extended."""

import argparse
import csv
import json
import os
from collections import defaultdict
from pathlib import Path
from statistics import mean, median
from time import monotonic
from unittest.mock import patch

from eval.extended.tools.specs import CASES
from service import basic_plan
from shared import rules

from . import repair
from .compare import DB, ROOT, optimize
from .engine import PurchaseModel
from .milp import solve_milp
from .solve import solve

DEMAND = ("adjusted", "targeted", "demand")
CACHED = ("baseline", *DEMAND)
METHODS = ("cp", "lp", "lns", "progressive", "scip", "baseline")
# Two per numbered level and one complete long conversation. Never tune on these.
HOLDOUT = {
    "x-103",
    "x-108",
    "x-204",
    "x-209",
    "x-304",
    "x-309",
    "x-402",
    "x-408",
    "x-502",
    "x-507",
    "x-L02",
}
SMOKE = {"x-101", "x-208", "x-311", "x-506"}


def snapshots(case):
    active, fixes = {}, []
    next_id = 1
    for i, t in enumerate(case["turns"], 1):
        if t.get("expect", ["proposal"])[0] != "proposal":
            continue
        for rid in t.get("remove", []):
            del active[rid]
        for rule in t.get("add", []):
            rid = f"R{next_id}"
            active[rid] = dict(rule, id=rid)
            next_id += 1
        if t.get("fix"):
            fixes.append(
                {
                    "type": "data_change",
                    "description": "data fix",
                    "scope": {},
                    "params": {"changes": t["fix"]},
                    "id": f"fix{len(fixes) + 1}",
                }
            )
        yield i, [rules.normalize_rule(r) for r in fixes + list(active.values())]


def cached_orders():
    plan = basic_plan.load(DB)
    if not plan or not rules.check_plan(DB, plan["orders"], [])["valid"]:
        raise ValueError("Missing or invalid basic plan for this database")
    return plan["orders"]


def attempt(method, active, seconds, history):
    if method == "production":
        # Exercise the public entry point and its real default, without injecting history.
        with patch.dict(os.environ):
            os.environ.pop("SOLVER_REPAIR", None)
            result = solve(active, DB, seconds)
        return result["status"], result["orders"]
    if method in ("lp", "lns"):
        best, _, _ = optimize(active, method, seconds)
        return ("ok", best["orders"]) if best else ("timeout", [])
    if method in ("progressive", *CACHED) and (history or method in CACHED):
        deadline = monotonic() + seconds
        if not history:
            history = ([], cached_orders())
        data = rules.apply_rule_changes(rules.load_data(DB), active)
        model = PurchaseModel(data)
        for rule in active:
            for check in rules.rule_to_checks(rule, data):
                model.enforce(check)
        model.finish()
        best, proved = repair.search(
            model,
            active,
            DB,
            history,
            deadline,
            demand_mode=method if method in DEMAND else None,
        )
        if best:
            return "ok", best[1]
        return ("infeasible" if proved else "timeout"), []
    backend = solve_milp if method == "scip" else solve
    result = backend(active, DB, seconds)
    return result["status"], result["orders"]


def run_case(case, method, seconds, rep):
    repair.reset()
    history = None
    for turn, active in snapshots(case):
        source = "cold"
        if method in ("progressive", *CACHED):
            source = (
                "previous" if history else ("cache" if method in CACHED else "cold")
            )
        start = monotonic()
        status, orders = attempt(method, active, seconds, history)
        elapsed = monotonic() - start
        if method == "production":
            source = repair.source()
        # The optimizer sees only business rules. Grade independently after solving.
        path = ROOT / "eval" / "extended" / "cases" / (case["id"] + ".json")
        expected = json.loads(path.read_text(encoding="utf-8"))["turns"][turn - 1][
            "after_approval"
        ]
        ref = expected["reference_cost"]
        cost = gap = None
        detail = ""
        if status == "ok":
            report = rules.checker.check_plan(
                rules.load_data(DB),
                orders,
                expected["rules"],
                expected.get("data_changes"),
            )
            if report["valid"] and report["all_rules_obeyed"]:
                cost = report["cost"]
                gap = 100 * (cost / ref - 1)
                history = (active, orders)
            else:
                status = "invalid"
                cost = report.get("cost")
                detail = json.dumps(
                    {
                        "base": report["basic_violations"],
                        "failed": {
                            k: v["violations"][:2]
                            for k, v in report["rules"].items()
                            if not v["obeyed"]
                        },
                    },
                    ensure_ascii=False,
                )
        yield {
            "case": case["id"],
            "turn": turn,
            "repeat": rep,
            "method": method,
            "source": source,
            "status": status,
            "seconds": round(elapsed, 4),
            "budget": seconds,
            "cost": cost,
            "reference": ref,
            "gap_pct": gap,
            "detail": detail,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", choices=["smoke", "dev", "holdout", "forecast"], default="smoke"
    )
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument(
        "--methods",
        nargs="+",
        choices=METHODS + DEMAND + ("production",),
        default=list(METHODS),
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if (
        not 0 < args.seconds <= 120
        or args.repeats < 1
        or len(set(args.methods)) != len(args.methods)
    ):
        parser.error("Use 0 < seconds <= 120, positive repeats and unique methods")
    ids = {c["id"] for c in CASES}
    chosen = {
        "forecast": {"x-310", "x-503"},
        "smoke": SMOKE,
        "dev": ids - HOLDOUT,
        "holdout": HOLDOUT,
    }[args.split]
    cases = [c for c in CASES if c["id"] in chosen]
    count = sum(1 for c in cases for _ in snapshots(c))
    print(
        len(cases),
        "cases,",
        count,
        "plans per method per repeat, estimated minutes",
        round(count * args.seconds * args.repeats * len(args.methods) / 60, 1),
        flush=True,
    )
    rows = defaultdict(list)
    if set(args.methods).intersection(CACHED):
        cached_orders()
    with (
        args.out.open("x", encoding="utf-8", newline="") as f,
        patch.dict(os.environ, {"SOLVER_REPAIR": "off"}),
    ):
        writer = None
        for rep in range(1, args.repeats + 1):
            for index, case in enumerate(cases):
                offset = (rep - 1 + index) % len(args.methods)
                for method in args.methods[offset:] + args.methods[:offset]:
                    for row in run_case(case, method, args.seconds, rep):
                        if writer is None:
                            writer = csv.DictWriter(f, fieldnames=list(row))
                            writer.writeheader()
                        writer.writerow(row)
                        f.flush()
                        rows[method].append(row)
                        gap = row["gap_pct"]
                        print(
                            rep,
                            case["id"],
                            row["turn"],
                            method,
                            row["source"],
                            row["status"],
                            row["seconds"],
                            f"{gap:+.2f}%" if gap is not None else "-",
                            flush=True,
                        )
    for method, results in rows.items():
        gaps = [r["gap_pct"] for r in results if r["status"] == "ok"]
        stats = (
            f"mean {mean(gaps):+.2f}% median {median(gaps):+.2f}% worst {max(gaps):+.2f}%"
            if gaps
            else "no valid plans"
        )
        print(
            method,
            f"{len(gaps)}/{len(results)} valid, <=1%: {sum(g <= 1 for g in gaps)}/{len(results)}",
            stats,
            "mean seconds",
            round(mean(r["seconds"] for r in results), 3),
        )
    if any(r["status"] != "ok" for group in rows.values() for r in group):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
