"""Replay business-rule changes in order. Never feed expected answers to search."""

import argparse
import csv
import json
import os
from collections import defaultdict
from pathlib import Path
from statistics import mean
from time import monotonic
from unittest.mock import patch

from shared import rules as contract

from . import repair
from .solve import solve

ROOT = Path(__file__).resolve().parents[1]
DB = str(ROOT / "data/db.sqlite")


def turns(name):
    cases = json.loads(
        (ROOT / "shared/rules_fixtures.json").read_text(encoding="utf-8")
    )["cases"]
    active = {}
    for i, turn in enumerate(cases[name]["turns"], 1):
        if not turn.get("ops"):
            continue
        for op in turn["ops"]:
            if op["op"] == "remove":
                del active[op["rule_id"]]
            elif op["op"] == "add":
                active[op["rule"]["id"]] = op["rule"]
            else:
                raise ValueError(op)
        yield i, list(active.values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--case", default="ex-16")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.seconds <= 0 or args.repeats < 1:
        parser.error("Use positive limits")
    steps = list(turns(args.case))
    modes = ["cold", "hint", "progressive"]
    expected = json.loads(
        (ROOT / "examples/cases" / (args.case + ".json")).read_text(encoding="utf-8")
    )
    gaps = defaultdict(list)
    with args.out.open("x", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(
            [
                "case",
                "repeat",
                "turn",
                "mode",
                "seconds",
                "valid",
                "cost",
                "gap_pct",
                "winner",
                "trace",
            ]
        )
        for rep in range(args.repeats):
            # Share an identical starting plan across methods within each repeat.
            i, initial = steps[0]
            with patch.dict(os.environ, SOLVER_REPAIR="cold"):
                first = solve(initial, DB, args.seconds)
            if first["status"] != "ok":
                raise RuntimeError("No common first plan. Increase --seconds.")
            print("Common initial cost", round(first["cost"], 2), flush=True)
            index = rep % len(modes)
            for mode in modes[index:] + modes[:index]:
                repair.reset()
                repair.remember(
                    DB, [contract.normalize_rule(r) for r in initial], first["orders"]
                )
                with patch.dict(os.environ, SOLVER_REPAIR=mode):
                    for i, active in steps[1:]:
                        start = monotonic()
                        result = solve(active, DB, args.seconds)
                        elapsed = monotonic() - start
                        valid = False
                        gap = cost = None
                        if result["status"] == "ok":
                            a = expected["turns"][i - 1]["after_approval"]
                            check = contract.checker.check_plan(
                                contract.load_data(DB),
                                result["orders"],
                                a["rules"],
                                a.get("data_changes"),
                            )
                            valid = check["valid"] and check["all_rules_obeyed"]
                            if valid:
                                cost = check["cost"]
                                gap = 100 * (cost / a["reference_cost"] - 1)
                                gaps[mode].append(gap)
                        winner, trace = repair.diagnostics()
                        writer.writerow(
                            [
                                args.case,
                                rep + 1,
                                i,
                                mode,
                                round(elapsed, 3),
                                valid,
                                cost,
                                gap,
                                winner,
                                json.dumps(trace),
                            ]
                        )
                        output.flush()
                        print(
                            mode,
                            i,
                            winner,
                            f"{gap:+.2f}%"
                            if valid
                            else result["status"] + " UNVERIFIED",
                            flush=True,
                        )
    for mode in modes:
        entries = gaps[mode]
        print(
            mode,
            len(entries),
            "/",
            (len(steps) - 1) * args.repeats,
            "verified; mean gap",
            f"{mean(entries):+.2f}%" if entries else "n/a",
        )


if __name__ == "__main__":
    main()
