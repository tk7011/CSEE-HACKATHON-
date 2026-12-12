"""Public solver path including realistic cache and state transitions."""

import os
import unittest
from unittest.mock import patch

from service import basic_plan
from shared import rules

from . import repair, solve
from .solve import cached_history
from .test_contract import DB, rule


class ProductionTests(unittest.TestCase):
    def setUp(self):
        repair.reset()
        self.addCleanup(repair.reset)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SOLVER_REPAIR", None)

    def test_bad_cache(self):
        with patch.object(
            basic_plan, "load", return_value={"status": "ok", "orders": [{}]}
        ):
            self.assertIsNone(cached_history(DB))

    def test_no_cache_falls_back_to_global(self):
        with patch.object(basic_plan, "load", return_value=None):
            result = solve([], DB, 3)
        self.assertEqual(repair.source(), "cold")
        self.assertEqual(result["status"], "ok")
        self.assertTrue(rules.check_plan(DB, result["orders"], [])["valid"])

    def test_tiny_budget(self):
        result = solve([], DB, 1e-8)
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["orders"], [])

    def test_cache_then_candidate_revalidated(self):
        first = rule("cost_max", {"max_cost": 2000000})
        first["id"] = "R1"
        result = solve([first], DB, 1)
        self.assertEqual(repair.source(), "cache")
        self.assertEqual(result["status"], "ok")
        cap = rule("cost_max", {"max_cost": 1})
        cap["id"] = "R2"
        result = solve([first, cap], DB, 2)
        self.assertEqual(repair.source(), "previous")
        self.assertIn(result["status"], ("infeasible", "timeout"))
        self.assertEqual(result["orders"], [])

    def test_rollback(self):
        with (
            patch.dict(os.environ, SOLVER_REPAIR="cold"),
            patch.object(basic_plan, "load") as reader,
        ):
            solve([], DB, 0.2)
            reader.assert_not_called()
