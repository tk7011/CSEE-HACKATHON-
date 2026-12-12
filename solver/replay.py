"""Feed stored business rules to solve(). Read expected checks only after each solve."""

import argparse
import json
from pathlib import Path
from time import monotonic

from shared import rules as contract

from .solve import solve

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--only", help="e.g. ex-01")
    args = parser.parse_args()
    db = str(ROOT / "data/db.sqlite")
    fixtures = json.loads(
        (ROOT / "shared/rules_fixtures.json").read_text(encoding="utf-8")
    )
    passed = total = 0
    for name, case in fixtures["cases"].items():
        if args.only and args.only != name:
            continue
        active = {}
        for i, turn in enumerate(case["turns"]):
            if not turn.get("ops"):
                continue
            for op in turn["ops"]:
                if op["op"] == "remove":
                    del active[op["rule_id"]]
                elif op["op"] == "add":
                    active[op["rule"]["id"]] = op["rule"]
                else:
                    raise ValueError(op)
            total += 1
            start = monotonic()
            result = solve(list(active.values()), db, args.seconds)
            elapsed = monotonic() - start
            label = f"{name} turn {i + 1} {elapsed:.2f}s"
            if result["status"] != "ok":
                print(label, result["status"], result["reason"], flush=True)
                continue
            path = ROOT / "examples/cases" / (name + ".json")
            expected = json.loads(path.read_text(encoding="utf-8"))["turns"][i][
                "after_approval"
            ]
            report = contract.checker.check_plan(
                contract.load_data(db),
                result["orders"],
                expected["rules"],
                expected.get("data_changes"),
            )
            valid = report["valid"] and report["all_rules_obeyed"]
            passed += int(valid)
            gap = 100 * (report["cost"] / expected["reference_cost"] - 1)
            print(
                label,
                "PASS" if valid else "FAIL",
                f"cost {report['cost']:.2f} gap {gap:+.2f}%",
                flush=True,
            )
    print(f"{passed}/{total} plans valid and compliant. Cost gaps reported separately.")
    if not total or passed != total:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
