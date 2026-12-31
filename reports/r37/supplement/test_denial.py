"""Synthetic denials only. No launches, clients, controller imports or harness."""

import ast
import inspect
import unittest
from copy import deepcopy

from . import selection
from .audit_contact import ROOT, read


class InertPayload:
    def __getattribute__(self, attr):
        raise AssertionError("The offline refusal must not read a capability or callback")


class NoAuthority(unittest.TestCase):
    def test_no_approval_path(self):
        node = ast.parse(inspect.getsource(selection.deny_launch)).body[0]
        self.assertEqual([type(s) for s in node.body], [ast.Expr, ast.Raise])
        self.assertIsInstance(node.body[0].value, ast.Constant)
        self.assertIsInstance(node.body[1].exc, ast.Call)
        self.assertEqual(node.body[1].exc.func.id, "PermissionError")
        self.assertIsInstance(node.body[1].exc.args[0], ast.Constant)

    def test_all_historical_points_rejected(self):
        for row in read(ROOT / "r38/points.csv") + read(ROOT / "r38/history.csv"):
            self.assertEqual(row["can_launch"], "0")
            self.assertEqual(row["alternative_outcome"], "NA")
            self.assertEqual(row["scope"], "HISTORICAL_ONLY")
            with self.assertRaisesRegex(PermissionError, "GLOBAL_STOP"):
                selection.deny_launch(row)

    def test_forged_future_authority_and_reuse(self):
        for stage in ["D", "V", "J1", "R38", "R38_A", "R38_B", ""]:
            original = dict(
                stage=stage,
                approved=True,
                STOP=False,
                can_launch=1,
                isolation=True,
                spent=False,
                seed=7,
                evidence={"complete": True, "valid_until": "2099-12-31"},
                world="simulation",
            )
            for change in [
                {},
                {"spent": True},
                {"world": "hardware"},
                {"STOP": True},
                {"can_launch": 0},
                {"action": "resume"},
                {"action": "fork"},
                {"action": "retry"},
                {"action": "smoke"},
                {"action": "reintegrate"},
                {"action": "observe_only"},
                {"evidence": None},
            ]:
                payload = {**original, **change}
                previous = deepcopy(payload)
                for _ in range(2):
                    with self.assertRaisesRegex(PermissionError, "GLOBAL_STOP"):
                        selection.deny_launch(payload)
                self.assertEqual(previous, payload)

    def test_opaque_and_missing_payload_never_evaluated(self):
        for v in [None, InertPayload(), {"plant": InertPayload()}, True, {}, [], b"", float("nan")]:
            with self.assertRaisesRegex(PermissionError, "GLOBAL_STOP"):
                selection.deny_launch(v)

    def test_unselected_do_not_appear(self):
        decisions = read(ROOT / "r38/coverage.csv")
        self.assertEqual(len(decisions), 128)
        self.assertEqual(sum(d["why"] == "not_started" for d in decisions), 79)
        self.assertEqual(next(d["why"] for d in decisions if d["name"] == "V-17"), "no_placement")
        actual = {z["name"] for z in read(ROOT / "r38/points.csv")}
        self.assertEqual({d["name"] for d in decisions if d["why"] == "indexed"}, actual)


if __name__ == "__main__":
    unittest.main()
