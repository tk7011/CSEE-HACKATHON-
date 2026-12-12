"""Capacity explanations and independent verification of suggested revisions."""

import unittest
from copy import deepcopy
from time import monotonic
from unittest.mock import patch

from shared import rules

from . import diagnosis, repair, solve
from .test_contract import DB, rule


class DiagnosisTests(unittest.TestCase):
    def tearDown(self):
        repair.reset()

    def test_checked_revision_never_becomes_a_proposal(self):
        original = [
            dict(
                rule("line_max", {"max_units": 0}, suppliers=[1], weeks=[12]), id="R1"
            ),
            dict(rule("stock_min", {"days": 90}), id="R2"),
        ]
        before = deepcopy(original)
        with patch.object(rules, "check_plan", wraps=rules.check_plan) as grader:
            result = solve(original, DB, 5)
        self.assertEqual(original, before)
        self.assertEqual(result["status"], "infeasible")
        self.assertEqual(result["orders"], [])
        self.assertIsNone(result["cost"])
        self.assertIn("capacity", result["reason"])
        self.assertIn("verified plan", result["reason"])
        _, orders, revised = grader.call_args.args
        self.assertEqual(revised[0], rules.normalize_rule(original[0]))
        days = revised[1]["params"]["days"]
        self.assertTrue(0 < days < 90)
        self.assertIn(f"from 90 to {days} days", result["reason"])
        report = rules.check_plan(DB, orders, revised)
        self.assertTrue(report["valid"] and report["all_rules_obeyed"])

    def test_rejected_plan_never_suggested(self):
        with patch.object(
            rules, "check_plan", return_value={"valid": True, "all_rules_obeyed": False}
        ) as grader:
            result = solve([rule("stock_min", {"days": 90})], DB, 4)
        self.assertTrue(grader.called)
        self.assertEqual(result["status"], "infeasible")
        self.assertNotIn("verified plan", result["reason"])

    def test_start_stock_after_sales_and_duplicate_floors(self):
        data = {
            "warehouses": {
                1: {"name": "Sample", "capacity_by_week": {1: 7}, "capacity": 50}
            },
            "stock": {},
            "open_arrivals": {},
            "weeks": [1],
            "products": [1],
            "demand": {(1, 1, 1): 5},
        }
        checks = [{"type": "start_stock_min", "items": [[1, 1, 1, 12], [1, 1, 1, 11]]}]
        self.assertIsNone(diagnosis.capacity_conflict(data, checks))
        checks.append({"type": "end_stock_min", "items": [[1, 1, 1, 9]]})
        self.assertIn("at least 2 units", diagnosis.capacity_conflict(data, checks))

    def test_expired_budget(self):
        with patch.object(diagnosis, "PurchaseModel") as model:
            self.assertEqual(
                diagnosis.explain(
                    "Capacity exceeded",
                    {},
                    [rule("stock_min", {"days": 90})],
                    DB,
                    monotonic() - 1,
                ),
                "Capacity exceeded",
            )
            model.assert_not_called()

    def test_no_relaxation_if_two_rules_independently_impossible(self):
        result = solve(
            [rule("stock_min", {"days": 100}), rule("stock_min", {"days": 95})], DB, 3
        )
        self.assertEqual(result["status"], "infeasible")
        self.assertNotIn("verified plan", result["reason"])

    def test_no_mutation_when_time_expires(self):
        self.assertEqual(
            solve([rule("stock_min", {"days": 90})], DB, 0)["status"], "timeout"
        )
