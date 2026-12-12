"""Small deterministic tests of neighborhood and incumbent safeguards."""

import os
import unittest
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch

from ortools.sat.python import cp_model

from shared import rules as contract

from . import repair


def closure():
    return contract.normalize_rule(
        {
            "id": "C",
            "type": "line_max",
            "scope": {"suppliers": [1], "weeks": [2]},
            "params": {"max_units": 0},
        }
    )


class RepairTests(unittest.TestCase):
    def tearDown(self):
        repair.reset()

    def test_supplier_and_order_neighbors(self):
        a, b, c, d = (1, 1, 1, 2), (2, 1, 1, 1), (1, 3, 1, 3), (4, 4, 2, 5)
        model = SimpleNamespace(quantity=dict.fromkeys([a, b, c, d]))
        for old, new in [([], [closure()]), ([closure()], [])]:
            stages = repair.neighborhoods(model, old, new, {a: 1})
            self.assertEqual(stages[0][1], {a, b})
            self.assertEqual(stages[1][1], {a, b, c})

    def test_no_history_for_unrelated_candidate(self):
        repair.remember(__file__, [closure()], [])
        self.assertIsNone(repair.previous(__file__, [{"id": "other"}]))
        self.assertIsNotNone(repair.previous(__file__, [closure()]))
        repair.reset()
        self.assertIsNone(repair.previous(__file__, [closure()]))

    def test_repair_failure_is_not_global_failure(self):
        cp = cp_model.CpModel()
        a, b = cp.new_bool_var("a"), cp.new_bool_var("b")
        cp.add(a == 0)
        cp.add(a + b == 1)
        model = SimpleNamespace(
            quantity={(1, 1, 1, 2): a, (2, 2, 1, 2): b}, cp_model=cp
        )
        old = [
            {
                "SupplierId": 1,
                "ProductId": 1,
                "WarehouseId": 1,
                "OrderWeek": 2,
                "Quantity": 1,
            }
        ]

        def check(db, orders, rules):
            return {
                "valid": True,
                "all_rules_obeyed": orders[0]["SupplierId"] == 2,
                "cost": 2,
            }

        with (
            patch.object(contract, "check_plan", side_effect=check),
            patch.dict(os.environ, SOLVER_REPAIR="progressive"),
        ):
            trace = []
            best, proved = repair.search(
                model, [closure()], "unused", ([], old), monotonic() + 3, trace
            )
        self.assertEqual(trace[0][2], "INFEASIBLE")
        self.assertFalse(proved)
        self.assertEqual(best[2], "global")
        self.assertEqual(best[1][0]["SupplierId"], 2)

    def test_expired_budget_rejects_bad_incumbent(self):
        m = SimpleNamespace(quantity={}, cp_model=cp_model.CpModel())
        for valid in (False, True):
            with patch.object(
                contract,
                "check_plan",
                return_value={"valid": True, "all_rules_obeyed": valid, "cost": 1},
            ):
                best, proved = repair.search(m, [], "unused", ([], []), monotonic() - 1)
                self.assertEqual(best is not None, valid)
                self.assertFalse(proved)
