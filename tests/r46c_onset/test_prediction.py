import math
import re
from unittest import TestCase
from xml.etree import ElementTree

from research.r46c_onset.contrast import compare
from research.r46c_onset.recount import OUT, migration, rows
from research.r46c_onset.transport import estimate, fit, transform


class Transfer(TestCase):
    def test_transform(self):
        start = ((0.0, 0.0, 0.3), 0.0)
        end = ((0.1, 0.2, 0.3), math.pi / 2)
        xy = transform(start, end, (0.75, 0.45))
        self.assertAlmostEqual(xy[0], -0.12)
        self.assertAlmostEqual(xy[1], 0.76)
        pose = (0.29010, 0.0, 0.2566057, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        base = [(pose, 0)] * 7
        with self.assertRaises(ValueError):
            estimate(base + [(pose, 1), (pose, 0), (pose, 1), (pose, 0)], [], (0.45, 0.225))
        with self.assertRaises(ValueError):
            fit([dict(block="R45_M_001")] * 123)

    def test_results(self):
        h = rows(OUT / "lift_v.csv")
        self.assertEqual(len(h), 234)
        for r in h:
            self.assertLess(float(r["imu_error_nm"]), 1.0)
            self.assertAlmostEqual(
                sum(
                    float(r[n]) for n in ("predecessor", "pre_dx", "desc_dx", "lift_dx", "other_dx")
                ),
                float(r["signed_true"]),
                places=7,
            )
            self.assertEqual(r["previous_bound"], "exact")
            self.assertGreater(float(r["previous_err_mm"]), 14)
        metrics = compare(migration())
        self.assertEqual([r["n"] for r in metrics if r["strata"] == "full"], [42] * 4)

    def test_display(self):
        text = (OUT / "onset.html").read_text()
        figures = re.findall(r"<svg.*?</svg>", text)
        self.assertEqual(len(figures), 32)
        for i, fig in enumerate(figures):
            root = ElementTree.fromstring(fig)
            self.assertEqual(len(root.findall("polyline")), 1 if i % 2 else 4)
        self.assertNotIn("<script", text)
