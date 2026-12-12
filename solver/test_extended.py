"""Structural checks only. No optimization or reference plan lookup."""

import json
import unittest
from unittest.mock import patch

from . import bench_extended as b


class ExtendedTests(unittest.TestCase):
    def test_split(self):
        ids = {c["id"] for c in b.CASES}
        self.assertEqual(len(ids), 52)
        self.assertFalse(b.HOLDOUT & b.SMOKE)
        self.assertTrue(b.HOLDOUT | b.SMOKE <= ids)
        self.assertEqual(
            sum(1 for c in b.CASES if c["id"] in b.HOLDOUT for _ in b.snapshots(c)), 21
        )

    def test_replay_alignment(self):
        db = b.rules.load_data(b.DB)
        count = 0
        for c in b.CASES:
            path = b.ROOT / "eval" / "extended" / "cases" / (c["id"] + ".json")
            turns = json.loads(path.read_text(encoding="utf-8"))["turns"]
            states = dict(b.snapshots(c))
            self.assertEqual(
                list(states),
                [i for i, t in enumerate(turns, 1) if "after_approval" in t],
            )
            for i, active in states.items():
                count += 1
                expected = turns[i - 1]["after_approval"]
                self.assertEqual(
                    b.rules.absolute_changes(db, active),
                    expected.get("data_changes", {}),
                )
                data = b.rules.apply_rule_changes(db, active)
                actual = {r["id"]: r for r in active if r["id"].startswith("R")}
                self.assertEqual(list(actual), [r["rule"] for r in expected["rules"]])
                for r in expected["rules"]:
                    checks = b.rules.rule_to_checks(actual[r["rule"]], data)
                    self.assertEqual(
                        json.loads(json.dumps(checks)), r["checks"][: len(checks)]
                    )
        self.assertEqual(count, 74)

    def test_cache(self):
        self.assertTrue(b.cached_orders())
        with (
            patch.object(b.basic_plan, "load", return_value=None),
            self.assertRaises(ValueError),
        ):
            b.cached_orders()

    def test_no_carry_after_failure(self):
        case = next(c for c in b.CASES if c["id"] == "x-208")
        with patch.object(b, "attempt", return_value=("timeout", [])) as attempt:
            rows = list(b.run_case(case, "baseline", 1, 1))
            self.assertEqual(len(rows), 2)
            self.assertTrue(
                all(call.args[-1] is None for call in attempt.call_args_list)
            )
            self.assertTrue(all(r["gap_pct"] is None for r in rows))
