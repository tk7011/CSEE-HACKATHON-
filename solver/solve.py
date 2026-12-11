"""Solver: active rules + data -> plan (Contract 2 in CONTRACT.md).

STUB: it ignores the rules and returns the basic plan. The Solver role replaces
the two TODOs below; the signature and the return shape stay as they are.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "planner"))
import planner  # noqa: E402  (the kit's planning program)


def solve(rules: list[dict], db_path: str) -> dict:
    """Return {"orders": [...], "explanation": "..."} with every active rule applied.

    Order of work:
    1. load the data,
    2. apply the rules that change data (price, lead time, capacity) to it,
    3. build the CP-SAT model,
    4. add one constraint per rule that limits the plan,
    5. solve.
    Raises nothing on purpose: the service turns any exception into a safe answer.
    """
    data = planner.load_data(db_path)
    # TODO (Solver): apply data-changing rules to `data` here, before the model is built.
    model = planner.build_model(data)
    # TODO (Solver): add one constraint per plan-limiting rule here. Rules are data: no code per single rule.
    result = planner.solve(model)
    if result is None:
        raise RuntimeError("the solver found no plan")
    return {"orders": result["orders"], "explanation": f"Plan with {len(rules)} active rules (stub: rules are not applied yet)."}
