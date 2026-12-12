"""Matched cold starts for SCIP and CP-SAT. Example answers are only used after solve."""

import argparse
import csv
import json
import os
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from shared import rules as contract

from .bench_repair import DB, ROOT, turns
from .solve import solve


def run(label, backend, seconds):
    case, turn = label.split(":")
    active = dict(turns(case))[int(turn)]
    if backend == "scip":
        from .milp import solve_milp as optimize
    else:
        optimize = solve
    with patch.dict(os.environ, SOLVER_REPAIR="cold"):
        start = monotonic()
        result = optimize(active, DB, seconds)
        elapsed = monotonic() - start
    expected = json.loads(
        (ROOT / "examples/cases" / (case + ".json")).read_text(encoding="utf-8")
    )
    a = expected["turns"][int(turn) - 1]["after_approval"]
    ref = a["reference_cost"]
    status = result["status"]
    cost = gap = None
    if status == "ok":
        report = contract.checker.check_plan(
            contract.load_data(DB), result["orders"], a["rules"], a.get("data_changes")
        )
        if report["valid"] and report["all_rules_obeyed"]:
            cost = report["cost"]
            gap = 100 * (cost / ref - 1)
        else:
            status = "invalid"
    return [label, backend, status, round(elapsed, 3), cost, ref, gap]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="ex-01:1,ex-10:1,ex-15:1,ex-16:8")
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--backend", choices=["both", "cp", "scip"], default="both")
    args = parser.parse_args()
    if args.seconds <= 0 or args.repeats < 1:
        parser.error("Use positive limits")
    labels = args.cases.split(",")
    if args.cases == "all":
        fixtures = json.loads(
            (ROOT / "shared/rules_fixtures.json").read_text(encoding="utf-8")
        )
        labels = [f"{name}:{i}" for name in fixtures["cases"] for i, _ in turns(name)]
    with args.out.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "repeat",
                "case",
                "engine",
                "status",
                "elapsed_s",
                "cost",
                "reference",
                "gap_pct",
            ]
        )
        for rep in range(args.repeats):
            for j, label in enumerate(labels):
                methods = ["cp", "scip"] if args.backend == "both" else [args.backend]
                if (rep + j) % 2:
                    methods.reverse()
                for backend in methods:
                    row = run(label, backend, args.seconds)
                    writer.writerow([rep + 1, *row])
                    out.flush()
                    print(
                        rep + 1,
                        *row[:4],
                        f"EUR {row[4]:.2f} {row[6]:+.2f}%"
                        if row[4] is not None
                        else "NO VERIFIED PLAN",
                        flush=True,
                    )


if __name__ == "__main__":
    main()
