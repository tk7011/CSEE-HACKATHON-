"""Small integration check for the team's subprocess interface. No parser or API key."""

import json
import sys
from time import monotonic

from service.solve_worker import SolverProcess

from shared import rules

from .bench_extended import CASES, DB, ROOT, snapshots


def main():
    # Match the server launch paths for the worker's top-level imports.
    for folder in ("service", "shared"):
        location = str(ROOT / folder)
        if location not in sys.path:
            sys.path.append(location)
    worker = SolverProcess(str(ROOT))
    try:
        request = {
            "type": "stock_min",
            "id": "R1",
            "description": "Keep 90 days of safety stock for every product.",
            "scope": {},
            "params": {"days": 90},
        }
        rejected = worker.solve([request], DB, 5, 35)
        if (
            rejected["status"] != "infeasible"
            or rejected["orders"]
            or "verified plan" not in rejected["reason"]
        ):
            raise RuntimeError(
                ("stock diagnosis", rejected["status"], rejected.get("reason"))
            )
        print("Capacity check PASS", rejected["reason"], flush=True)
        for name, seconds in [("x-310", 3), ("x-503", 3), ("x-506", 10)]:
            case = next(c for c in CASES if c["id"] == name)
            turn, active = next(snapshots(case))
            start = monotonic()
            result = worker.solve(active, DB, seconds, seconds + 30)
            elapsed = monotonic() - start
            if result["status"] != "ok":
                raise RuntimeError((name, result["status"], result["reason"]))
            path = ROOT / "eval" / "extended" / "cases" / (name + ".json")
            expected = json.loads(path.read_text(encoding="utf-8"))["turns"][turn - 1][
                "after_approval"
            ]
            report = rules.checker.check_plan(
                rules.load_data(DB),
                result["orders"],
                expected["rules"],
                expected.get("data_changes"),
            )
            if not (report["valid"] and report["all_rules_obeyed"]):
                raise RuntimeError((name, report["basic_violations"], report["rules"]))
            print(
                name, "PASS", f"{elapsed:.2f}s", f"EUR {report['cost']:.2f}", flush=True
            )
    finally:
        worker.stop()


if __name__ == "__main__":
    main()
