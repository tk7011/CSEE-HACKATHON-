"""Check which order lines the optional first phase may change."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from .repair import neighborhoods


@patch.dict(os.environ, {"SOLVER_BUDGET_REPAIR": "1"})
class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.keys = [(1, 1, 1, t) for t in range(1, 6)] + [(1, 2, 1, 1)]
        self.model = SimpleNamespace(
            quantity=dict.fromkeys(self.keys), price=lambda k: 3
        )
        self.rule = dict(
            type="sum_limit",
            scope=dict(products=[1], weeks=[1, 2]),
            params=dict(measure="spend", op="<=", value=25),
        )
        self.prior = {self.keys[0]: 10, self.keys[4]: 9, self.keys[5]: 99}

    def stages(self):
        return neighborhoods(self.model, [], [self.rule], self.prior)

    def test_existing_lines_and_first_later_week(self):
        self.assertEqual(
            self.stages(), [("budget", {self.keys[i] for i in [0, 2, 4]}, 0.30)]
        )

    def test_other_limits_use_normal_repair(self):
        for changes in (
            dict(value=30),
            dict(per=["week"]),
            dict(op=">="),
            dict(penalty_per_unit=1),
            dict(measure="quantity"),
        ):
            with patch.dict(self.rule["params"], changes):
                self.assertNotIn("budget", [s[0] for s in self.stages()])

    def test_disabled_and_removed(self):
        self.assertNotIn(
            "budget",
            [s[0] for s in neighborhoods(self.model, [self.rule], [], self.prior)],
        )
        with patch.dict(os.environ, {"SOLVER_BUDGET_REPAIR": "0"}):
            self.assertNotIn("budget", [s[0] for s in self.stages()])
