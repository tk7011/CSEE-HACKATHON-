"""Direct solver tests. No parser, service, example checks or API key needed."""

import unittest
from pathlib import Path

from shared import rules as contract

from .engine import PurchaseModel
from .solve import solve

DB = str(Path(__file__).resolve().parents[1] / "data/db.sqlite")


def rule(kind, params, **scope):
    return {"type": kind, "params": params, "scope": scope}


class ContractTests(unittest.TestCase):
    def test_deadline(self):
        self.assertEqual(solve([], DB, 0)["status"], "timeout")

    def test_impossible(self):
        impossible = rule("stock_min", {"units": 10**7}, products=[7])
        self.assertEqual(solve([impossible], DB, 5)["status"], "infeasible")

    def test_combined_capacity_conflict(self):
        floor = rule("stock_min", {"days": 30}, products=[7, 8, 9, 10, 11, 12])
        change = rule(
            "data_change",
            {
                "changes": {
                    "capacity_pct": [{"warehouse": 1, "weeks": [7, 8], "pct": -60}]
                }
            },
        )
        result = solve([floor, change], DB, 5)
        self.assertEqual(result["status"], "infeasible")
        self.assertIn("2430 units", result["reason"])

    def test_all_types(self):
        # Exercise all eleven types in one fresh request. Cost cap precedes the surcharge.
        rules = [
            rule("cost_max", {"max_cost": 2000000}),
            rule("stock_min", {"days": 30}, products=[7, 8, 9, 10, 11, 12]),
            rule("stock_max_on_arrival", {"units": 50000}, products=[1]),
            rule("line_max", {"max_units": 0}, suppliers=[5], weeks=[4, 5, 6]),
            rule("multiple_of", {"multiple": 100}, suppliers=[4]),
            rule("order_size_min", {"min_units": 500}, suppliers=[2]),
            rule("sum_limit", {"measure": "orders", "op": ">=", "value": 1}, weeks=[1]),
            rule("surcharge", {"measure": "spend", "above": 0, "amount": 0.025}),
            rule("stock_value_max", {"max_value": 500000}, warehouses=[1]),
            rule("lost_sales_max", {"max_units": 50000}),
            rule(
                "data_change",
                {
                    "changes": {
                        "capacity_pct": [{"warehouse": 1, "weeks": [7, 8], "pct": -10}],
                        "price_pct": [{"supplier": 2, "weeks": [1, 2], "pct": 10}],
                        "lead_time_delta": [{"supplier": 2, "weeks_delta": 1}],
                    }
                },
            ),
        ]
        self.assertEqual({r["type"] for r in rules}, set(contract.RULE_TYPES))
        for i, r in enumerate(rules):
            r["id"] = f"R{i + 1}"
        result = solve(rules, DB, 8)
        self.assertEqual(result["status"], "ok", result["reason"])
        report = contract.check_plan(DB, result["orders"], rules)
        self.assertTrue(report["valid"] and report["all_rules_obeyed"])
        self.assertGreater(report["cost_parts"]["penalties"], 0)
        self.assertAlmostEqual(result["cost"], report["cost"])

    def test_temporary_changes(self):
        base = contract.load_data(DB)
        s, p = next(
            k for k, l in base["lanes"].items() if l["lead_time_weeks"] is not None
        )
        change = rule(
            "data_change",
            {
                "changes": {
                    "price": [
                        {"supplier": s, "product": p, "weeks": [1], "price": 123.456789}
                    ],
                    "capacity": [{"warehouse": 1, "week": 3, "capacity": 99999}],
                    "lead_time": [{"supplier": s, "product": p, "lead_time_weeks": 1}],
                }
            },
        )
        model = PurchaseModel(contract.apply_rule_changes(base, [change]))
        self.assertEqual(model.price((s, p, 1, 1)), 123.456789)
        self.assertEqual(model.price((s, p, 1, 2)), base["lanes"][s, p]["price"])
        self.assertEqual(model.capacity(1, 3), 99999)
        self.assertIn((s, p, 1, 1), model.incoming[p, 1, 2])
        self.assertEqual(base, contract.load_data(DB))


if __name__ == "__main__":
    unittest.main()
