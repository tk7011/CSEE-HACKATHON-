"""Solver: active rules + data -> plan (section 4 of CONTRACT.md).

STUB: it ignores the rules and returns the kit's basic plan (cached after the first
run). The Solver role replaces the TODOs; the signature and the return shape
(SolveResult) stay as they are.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "planner"))
import planner  # noqa: E402  (the kit's planning program)

_basic_plans: dict[str, dict] = {}


def solve(rules: list[dict], db_path: str, time_limit_s: float = 120.0) -> dict:
    """Return {"status", "orders", "cost", "reason", "rule_effects"} with every rule applied.

    rules:        ALL rules the plan must obey (the active ones + the proposal's adds - its removes)
    db_path:      the ORIGINAL data; data_change rules are applied in memory (rules.apply_rule_changes)
    time_limit_s: wall-clock budget; the whole call must stay well under 5 minutes on 4 CPUs

    Order of work: load the data, apply the data_change rules, build the CP-SAT model,
    add one constraint block per rule (rules.rule_to_checks gives exactly what is graded), solve.
    """
    # TODO (Solver): apply data_change rules and add the constraints. Rules are data: no code per single rule.
    if db_path not in _basic_plans:
        result = planner.solve(planner.build_model(planner.load_data(db_path)))
        if result is None:
            return {"status": "infeasible", "orders": [], "cost": None, "reason": "the solver found no plan",
                    "rule_effects": {}}
        _basic_plans[db_path] = result
    plan = _basic_plans[db_path]
    return {"status": "ok", "orders": plan["orders"], "cost": plan["cost"], "reason": None,
            "rule_effects": {}}  # TODO (Solver): rule id -> one sentence on what it changed, for the explanation
