"""Tests of the SOLVER switch and the fallback after a failed solve (service/solver_loader.py), offline.

    python eval/test_solver_switch.py

- SOLVER=stub loads the service's stub (service/stub_solver.py), which answers the stored basic plan at once;
- a `solver` package that fails to import falls back to the stub, and the service still gets plans;
- an unknown SOLVER value means `real`;
- a solver that hangs (killed at the hard deadline), crashes, answers "timeout", garbage or an empty plan, or an
  "ok" plan that fails the check: the proposal
  keeps a plan we already have when it follows every rule (checked with shared/rules.py check_plan), and says so;
  otherwise the answer is a decline. An "infeasible" answer is never replaced.
Needs no ortools and no key (the stub reads service/cache/).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import textwrap
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in (REPO, REPO / "shared", REPO / "service"):
    sys.path.insert(0, str(p))

import basic_plan  # noqa: E402
import server  # noqa: E402
import solver_loader  # noqa: E402
from solve_worker import SolverProcess  # noqa: E402

FAILED = []
BASIC = basic_plan.load(str(REPO / "data" / "db.sqlite"))

# Supplier 1 delivers in the basic plan: a cap of 10 million units per line holds, a ban (0) does not.
LOOSE = {"type": "line_max", "description": "loose",
         "scope": {"suppliers": [1], "products": None, "warehouses": None, "weeks": None},
         "params": {"max_units": 10_000_000, "unless_days_below": None}}
BAN = dict(LOOSE, description="ban", params={"max_units": 0, "unless_days_below": None})

FAKE_SOLVER = textwrap.dedent('''
    import os, time
    def solve(rules, db_path, time_limit_s=120.0):
        mode = rules[-1].get("description", "").split(":")[0]  # "<mode>:loose" (the child's env is fixed at start)
        if mode == "hang":
            time.sleep(3600)
        if mode == "crash":
            raise RuntimeError("boom")
        if mode == "timeout":
            return {"status": "timeout", "orders": [], "cost": None, "reason": "no plan in time"}
        if mode == "garbage":
            return {"status": "maybe"}
        if mode == "empty":
            return {"status": "ok", "orders": [], "cost": 0.0, "reason": None, "rule_effects": {}}
        if mode == "wrong":  # "ok", but the plan orders nothing from supplier 1 in week 1 only: breaks demand
            return {"status": "ok", "orders": [{"SupplierId": 2, "ProductId": 13, "WarehouseId": 1,
                    "OrderWeek": 1, "Quantity": 1}], "cost": 1.0, "reason": None, "rule_effects": {}}
        return {"status": "infeasible", "orders": [], "cost": None, "reason": "too much"}
''')


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name} {'' if ok else detail}")
    if not ok:
        FAILED.append(name)


def fake_repo(solver_code: str) -> Path:
    tmp = Path(tempfile.mkdtemp())
    (tmp / "solver").mkdir()
    (tmp / "solver" / "__init__.py").write_text("from .solve import solve\n")
    (tmp / "solver" / "solve.py").write_text(solver_code)
    return tmp


def loader_tests() -> None:
    os.environ["SOLVER"] = "nonsense"
    check("unknown SOLVER value -> real", solver_loader.choice() == "real")
    os.environ.pop("SOLVER")
    check("default -> real", solver_loader.choice() == "real")

    db = str(REPO / "data" / "db.sqlite")
    stub = SolverProcess(str(REPO), which="stub")
    label = stub.describe(wait_s=60)
    started = time.monotonic()
    result = stub.solve([LOOSE], db, 5, 30)
    took = time.monotonic() - started
    check("SOLVER=stub -> stub", "stub (SOLVER=stub)" in label, label)
    check("stub answers the stored basic plan fast", result.get("status") == "ok" and took < 10
          and result["orders"] == BASIC["orders"], f"{took:.1f} s {str(result)[:120]}")
    stub.stop()

    broken = fake_repo("import this_module_does_not_exist\n")
    process = SolverProcess(str(broken), which="real")
    label = process.describe(wait_s=60)
    result = process.solve([LOOSE], db, 5, 30)
    check("broken solver import -> stub", "failed to import" in label, label)
    check("broken import still gives a plan", result.get("status") == "ok" and len(result["orders"]) > 0)
    process.stop()


def fallback_tests() -> None:
    tmp = fake_repo(FAKE_SOLVER)
    shutil.copyfile(REPO / "data" / "db.sqlite", tmp / "db.sqlite")
    server.DB_PATH = tmp / "db.sqlite"
    server.ORIGINAL_DB = server.original_db_path()
    server.SOLVE_TIME_LIMIT_S = 1
    server.SOLVE_GRACE_S = 2
    state = server.State()
    state.basic = dict(BASIC)
    state.solver = SolverProcess(str(tmp), which="real")
    state.reset()
    fake = types.ModuleType("parsing")
    sys.modules["parsing"] = fake

    def propose(rule, mode):
        rule = dict(rule, description=f"{mode}:{rule['description']}")
        fake.parse = lambda *a, **k: {"type": "proposal", "text": "I understood.",
                                      "ops": [{"op": "add", "rule": rule}]}
        started = time.monotonic()
        return server.handle_message(state, "a rule", []), time.monotonic() - started

    for mode in ("hang", "crash", "timeout", "garbage", "empty", "wrong"):
        answer, took = propose(LOOSE, mode)
        check(f"{mode}: plan that follows the rule -> proposal", answer["type"] == "proposal"
              and "so I kept" in answer["text"] and took < 20, f"({took:.1f} s) {answer}")
        check(f"{mode}: kept plan = basic plan", state.proposal is not None
              and state.proposal["solution"]["orders"] == BASIC["orders"])
        if mode == "wrong":
            continue  # no plan passes: the solver's own plan is kept (checked below)
        answer, took = propose(BAN, mode)
        check(f"{mode}: plan that breaks the rule -> decline", answer["type"] == "decline" and took < 20,
              f"({took:.1f} s) {answer}")
    answer, _ = propose(LOOSE, "infeasible")
    check("infeasible is never replaced -> decline", answer["type"] == "decline", str(answer))
    answer, _ = propose(BAN, "wrong")
    check("ok plan failing the check, no better plan -> honest decline (never a wrong plan as if correct)",
          answer["type"] == "decline" and "still breaks" in answer["text"] and state.proposal is None,
          str(answer))
    real_check = server.solver_loader.plan_check
    server.solver_loader.plan_check = lambda *a, **k: (None, None, [])  # the check itself fails: unknown
    answer, _ = propose(BAN, "wrong")
    server.solver_loader.plan_check = real_check
    check("ok plan, check could not run -> solver's plan kept", answer["type"] == "proposal"
          and "so I kept" not in answer["text"], str(answer))

    propose(LOOSE, "crash")
    plan = server.handle_approve(state)
    check("approve the kept plan", len(state.rules) == 1 and plan["orders"] == BASIC["orders"]
          and "Not re-optimised" in plan["explanation"], str(plan)[:300])
    state.solver.stop()


def main() -> None:
    if BASIC is None:
        print("No stored basic plan in service/cache/ for data/db.sqlite: run python service/basic_plan.py")
        sys.exit(1)
    loader_tests()
    fallback_tests()
    print(f"\n{len(FAILED)} failed")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
