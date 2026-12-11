"""Stub of the solver (track 1). Same signature as the real one; ignores the rules and returns
the basic plan of planner/planner.py (cached after the first run, ~1 min).

The real solve() extends planner.build_model(): apply data_change rules to the data first, then add
one constraint block per rule type, using rules.days_to_units / first_arrival_week for thresholds.
"""
from __future__ import annotations

import os
import sys

_KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(_KIT, "planner"))
import planner  # noqa: E402

_cache: dict[str, dict] = {}


def solve(rules: list[dict], db_path: str, time_limit_s: float = 120.0) -> dict:
    """
    rules        : ALL rules that should be active in the plan (active + the proposal's adds - removes)
    db_path      : path of the ORIGINAL db.sqlite (data_change rules are applied in memory)
    time_limit_s : wall-clock budget; must stay well below the 5-minute call limit

    returns SolveResult (see CONTRACTS.md section 4)
    """
    if db_path not in _cache:
        result = planner.solve(planner.build_model(planner.load_data(db_path)))
        _cache[db_path] = result
    r = _cache[db_path]
    return {
        "status": "ok",
        "orders": r["orders"],
        "cost": r["cost"],
        "reason": None,
        "rule_effects": {},  # stub: real solver fills rule_id -> short sentence for the explanation
    }
