from collections import Counter
from unittest import TestCase

from research.r46c_onset.enrich import apply, calibrate
from research.r46c_onset.kinematics import cached, invert
from research.r46c_onset.recount import OUT, migration, rows


class Holdout(TestCase):
    def test_zero_joint_closure(self):
        # Independent sum along the zero-angle chain to site x5_ee.
        pt, yaw = cached((0.29010, 0.0, 0.2566057), (0.0, 0.0, 0.0, 1.0), [0.0] * 6)
        for actual, expected in zip(pt, (-0.02557, 0, 0.04232), strict=True):
            self.assertAlmostEqual(actual, expected)
        self.assertAlmostEqual(yaw, 0.0)

    def test_lift(self):
        self.assertAlmostEqual(invert((-0.018, 0.0, 0.029), 0.0, 0.605)[0], 500**0.5)
        self.assertEqual(invert((0.14, 0.0, 0.0), 0.0, 0.620)[1], "lower")
        with self.assertRaises(ValueError):
            invert((-0.018, 0.0, 0.029), 0.0, 0.625)

    def test_no_m_calibration(self):
        db = [dict(dock=i, block=f"g{i}", fk_bias=4, clip=23) for i in range(2)]
        m = dict(dock=1, block="m", fk_bias=5000, clip=-5, fk_forward=580.0)
        fixed = calibrate(db + [m], {"g0", "g1"})
        self.assertEqual(apply(m, fixed)["corrected"], 16)
        self.assertEqual(apply(m, fixed)["simple"], 23)
        self.assertEqual(fixed, calibrate(db, {"g0", "g1"}))

    def test_m_and_draft(self):
        data = migration()
        self.assertEqual(
            Counter(r["s1"] for r in data), dict(soft_start=34, unchanged=60, outside=2)
        )
        self.assertEqual(
            [r["block"] for r in data if r["early"] and r["s1"] == "unchanged"],
            ["R45_M_005", "R45_M_079"],
        )
        draft = rows(OUT / "C7_DRAFT.csv")
        self.assertEqual(len(draft), 32)
        self.assertEqual(
            Counter(r["source"] for r in draft),
            {r["block"]: 2 for r in rows(OUT / "prefix_check.csv")},
        )
        self.assertEqual(Counter(r["action"] for r in draft if r["s1_uses"] == "1"), dict(F=8, V=8))
        self.assertEqual(Counter(r["action"] for r in draft[::2]), dict(V=8, F=8))
        self.assertTrue(
            all(
                r["launches"] == "0" and r["authorization"] == "NONE" and r["result"] == "NOT_RUN"
                for r in draft
            )
        )
