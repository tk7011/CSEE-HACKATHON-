"""Which solve() the service calls, and what it does when that solve() fails: one switch, like parser_loader.py.

    SOLVER=real   (default) the `solver` package at the repo root, whatever its version on this branch:
                  on main that is the placeholder until the Solver role merges the real solver, then the real one.
    SOLVER=stub   the placeholder (service/stub_solver.py): the basic plan, whatever the rules.
                  The escape hatch if the real solver misbehaves on the day: set it, no code change.

The contract (CONTRACT.md section 4) is the only thing the service relies on:
    solve(rules, db_path, time_limit_s) -> SolveResult dict

solve() runs in the worker process (solve_worker.py), so the import happens there: load() is called in the
child, and the child tells the server which solver it loaded (the startup log shows it).

Safety, two layers:
1. Import: if `solver` cannot be imported (syntax error, missing ortools, ...), the child loads the stub
   instead and says so. Every later solve is the basic plan: the service keeps answering.
2. Each solve: if the real solver crashes, returns garbage, runs out of time (its own "timeout" answer, or
   killed at the hard deadline), the service does NOT decline straight away. It checks, with the contract's
   own grader (shared/rules.py check_plan), whether a plan it already has follows every rule of the
   candidate: first the last approved plan, then the basic plan. The first one that passes is used as the
   proposal (the reply says so). Only when neither passes is the answer a decline.
   Why not "the stub's plan, whatever the rules": the stub ignores rules, so its plan would break the very
   rule we say we applied. A checked plan is correct by the grader's own definition, and costs almost no
   time (the check is a simulation in Python, well under a second), which matters most after a timeout:
   the call has already spent the solve budget.
   An "infeasible" answer is never replaced: that is the solver's real verdict (decline or clash question).
"""

from __future__ import annotations

import importlib
import os
import sys
import traceback

CHOICES = ("real", "stub")


def choice() -> str:
    value = os.environ.get("SOLVER", "real").strip().lower() or "real"
    if value not in CHOICES:
        print(f"SOLVER={value!r} is not one of {CHOICES}: using 'real'.", flush=True)
        return "real"
    return value


def load(which: str, repo: str, service_dir: str):
    """In the worker process: (solve function, one-line label for the log). Never raises."""
    sys.path.insert(0, repo)
    sys.path.insert(0, service_dir)
    if which == "real":
        try:
            module = importlib.import_module("solver")
            where = getattr(module, "__file__", "?")
            if "_basic_plans" in vars(importlib.import_module("solver.solve")):
                return module.solve, f"real slot, but solver/ is still the placeholder on this branch -> {where}"
            return module.solve, f"real -> {where}"
        except Exception:
            print("SOLVER: importing the `solver` package failed; the stub answers from now on:", flush=True)
            traceback.print_exc()
            import stub_solver
            return stub_solver.solve, "stub (fallback: `solver` failed to import, see above)"
    import stub_solver
    return stub_solver.solve, "stub (SOLVER=stub)"


def plan_check(db_path: str, orders: list, rules_now: list[dict]) -> tuple[bool | None, float | None, list[str]]:
    """Grade `orders` with shared/rules.py check_plan (the kit checker on our rule JSON).
    Returns (verdict, cost, broken): verdict True = passes the basic constraints and every rule in `rules_now`,
    False = the check ran and the plan breaks something (`broken` names it: "basic constraints" and/or rule ids),
    None = the check itself failed, so we do not know. Never raises."""
    if not orders:
        return False, None, ["empty plan"]
    try:
        import rules  # shared/rules.py (on sys.path in the server)
        result = rules.check_plan(db_path, orders, rules_now)
    except Exception:
        traceback.print_exc()
        return None, None, []
    broken = [] if result.get("valid") else ["basic constraints"]
    broken += [rid for rid, r in (result.get("rules") or {}).items() if not r.get("obeyed", True)]
    ok = bool(result.get("valid") and result.get("all_rules_obeyed", True))
    return ok, result.get("cost"), ([] if ok else broken or ["a rule"])


def plan_follows(db_path: str, orders: list, rules_now: list[dict]) -> tuple[bool, float | None]:
    """(True, cost) when `orders` passes the basic constraints and every rule in `rules_now`. An error means no."""
    verdict, cost, _ = plan_check(db_path, orders, rules_now)
    return verdict is True, cost


def fallback(db_path: str, candidate: list[dict], plans: list[tuple[str, list]], failure: dict) -> dict:
    """After a failed solve: the first plan in `plans` ((name, orders) pairs) that follows every candidate
    rule, as an "ok" SolveResult with a "fallback" note, else `failure` unchanged."""
    for name, orders in plans:
        ok, cost = plan_follows(db_path, orders, candidate)
        if ok:
            print(f"solve fallback: {name} already follows all {len(candidate)} rules, using it", flush=True)
            return {"status": "ok", "orders": [dict(o) for o in orders], "cost": cost, "reason": None,
                    "rule_effects": {}, "fallback": name, "failure": failure.get("reason")}
    print(f"solve fallback: no plan we have follows the rules; {failure.get('status')}", flush=True)
    return failure
