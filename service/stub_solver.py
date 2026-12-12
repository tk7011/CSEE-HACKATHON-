"""Placeholder solver, kept by the Service so SOLVER=stub works after solver/ holds the real solver.

A copy of the stub that main's solver/solve.py held before the real solver (see service/solver_loader.py).
It IGNORES the rules: every plan is the kit planner's basic plan. So it only keeps the service answering
(and the plan valid against the basic constraints); every rule check that needs a change of plan fails.
Same signature and return shape as CONTRACT.md section 4.

Faster than the original copy: the basic plan comes from service/cache/ when the data matches (the same file
/health uses), so a stub solve is instant instead of a ~1-3 minute kit-planner run.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import basic_plan  # noqa: E402  (service/basic_plan.py: the stored basic plan)

_basic_plans: dict[str, dict] = {}


def _kit_basic_plan(db_path: str) -> dict | None:
    sys.path.insert(0, str(REPO / "planner"))
    import planner  # the kit's planning program; imported only when no stored plan fits
    return planner.solve(planner.build_model(planner.load_data(db_path)))


def solve(rules: list[dict], db_path: str, time_limit_s: float = 120.0) -> dict:
    """The basic plan, whatever the rules: {"status", "orders", "cost", "reason", "rule_effects"}."""
    if db_path not in _basic_plans:
        plan = basic_plan.load(db_path) or _kit_basic_plan(db_path)
        if plan is None:
            return {"status": "infeasible", "orders": [], "cost": None, "reason": "the solver found no plan",
                    "rule_effects": {}}
        _basic_plans[db_path] = plan
    plan = _basic_plans[db_path]
    return {"status": "ok", "orders": plan["orders"], "cost": plan["cost"], "reason": None, "rule_effects": {}}
