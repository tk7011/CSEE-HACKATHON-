"""Use the existing solver contract tests without changing the service."""
import unittest
from unittest.mock import patch

from . import test_contract
from .milp import solve_milp


class MilpTests(unittest.TestCase):
    def test_all_types(self):
        with patch.object(test_contract, "solve", solve_milp):
            test_contract.ContractTests("test_all_types").test_all_types()

    def test_impossible(self):
        with patch.object(test_contract, "solve", solve_milp):
            test_contract.ContractTests("test_impossible").test_impossible()

    def test_deadline(self):
        self.assertEqual(solve_milp([], test_contract.DB, 0)["status"], "timeout")
