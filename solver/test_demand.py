"""Structural tests without timing-sensitive optimality expectations."""

import copy
import unittest

from shared import rules

from .bench_extended import DB, cached_orders
from .demand import prepare
from .engine import PurchaseModel
from .repair import quantities


class DemandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = rules.load_data(DB)
        cls.prior = quantities(cached_orders())
        cls.data = copy.deepcopy(cls.base)
        cls.data["demand"][11, 2, 7] += 1000
        cls.model = PurchaseModel(cls.data)

    def test_no_increase(self):
        self.assertEqual(
            prepare(self.model, self.data, self.prior, "demand"), (self.prior, None)
        )

    def test_targeted_is_local(self):
        hint, regions = prepare(self.model, self.base, self.prior, "targeted")
        self.assertEqual(hint, self.prior)
        self.assertEqual(
            regions[0][1], {k for k in self.model.quantity if k[1:3] == (11, 2)}
        )
        self.assertTrue(regions[0][1] < regions[1][1] < set(self.model.quantity))

    def test_adjusted_hint(self):
        before = self.prior.copy()
        hint, regions = prepare(self.model, self.base, self.prior, "adjusted")
        self.assertEqual(self.prior, before)
        self.assertEqual(regions, [])
        changed = [k for k, v in hint.items() if v != self.prior.get(k)]
        self.assertTrue(changed)
        for k in changed:
            self.assertEqual(k[1:3], (11, 2))
            self.assertGreaterEqual(
                hint[k], self.data["lanes"][k[:2]]["min_order_quantity"]
            )

        def losses(lines):
            return sum(
                v
                for k, v in rules.checker.simulate(self.data, lines)[
                    "lost_sales"
                ].items()
                if k[:2] == (11, 2)
            )

        self.assertLess(losses(hint), losses(before))

    def test_combined(self):
        hints, regions = prepare(self.model, self.base, self.prior, "demand")
        self.assertEqual(
            hints, prepare(self.model, self.base, self.prior, "adjusted")[0]
        )
        self.assertEqual(
            regions, prepare(self.model, self.base, self.prior, "targeted")[1]
        )
