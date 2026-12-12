"""Small integration check for the team's subprocess interface. No parser or API key."""

import json
from time import monotonic

from service.solve_worker import SolverProcess

from shared import rules

from .bench_extended import CASES, DB, ROOT, snapshots


def main():
    worker = SolverProcess(str(ROOT))
    try:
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
