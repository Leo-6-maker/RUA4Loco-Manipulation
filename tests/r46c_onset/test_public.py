import json
from unittest import TestCase

from research.r46c_onset.audit import verify
from research.r46c_onset.recount import OUT


class Public(TestCase):
    def test_recount(self):
        result = verify()
        expected = json.loads((OUT / "recount.json").read_text(encoding="utf-8"))
        errors = result.pop("mae")
        for name, value in expected.pop("mae").items():
            self.assertAlmostEqual(errors[name], value, places=10)
        self.assertEqual(result, expected)
        self.assertEqual((result["sealed"], result["entered"], len(result["late"])), (847, 815, 8))
        self.assertEqual(result["first_excess"], {"pre": 234})
        self.assertEqual(result["panel"], dict(n=16, at42=11, joint_exit=8, J=8))
        self.assertEqual(result["m"], dict(n=96, at42=63, joint_exit=50, J=41))
