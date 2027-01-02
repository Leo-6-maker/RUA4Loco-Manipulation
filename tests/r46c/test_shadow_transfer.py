import csv
import math
import unittest
from pathlib import Path

from research.r46c.coverage import summary
from research.r46c.reach import reach


class ShadowTransfer(unittest.TestCase):
    def test_reach_projection_and_boundary(self):
        rows = [[math.nan] * 52 for _ in range(6)]
        for r in rows:
            r[8] = 0.435
            r[15] = 0.0
        self.assertEqual(reach(rows), (0.435, "soft_start"))
        rows[0][8] = 0
        self.assertEqual(reach(rows), (0.435, "soft_start"))
        for r in rows:
            r[15] = 0.01
        self.assertEqual(reach(rows)[1], "unchanged")
        rows[-1][8] = math.inf
        self.assertEqual(reach(rows), (None, None))
        self.assertEqual(reach(rows[:5]), (None, None))

    def test_no_truth_or_scheduler_input(self):
        class Restricted:
            def __len__(self):
                return 52

            def __getitem__(self, i):
                return {8: 0.44, 15: 0.0}[i]

        self.assertEqual(reach([Restricted()] * 6), (0.44, "soft_start"))

    def test_published_counts(self):
        path = Path(__file__).resolve().parents[2] / "reports/r46c"
        with (path / "votes.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 280)
        with (path / "coverage.csv").open() as f:
            self.assertEqual(
                list(csv.DictReader(f)), [{k: str(v) for k, v in r.items()} for r in summary(rows)]
            )
        self.assertEqual(sum(r["vote"] == "soft_start" for r in rows), 0)
        self.assertTrue(
            all(
                r["state"] == "sent" and r["nonzero"] == "1"
                for r in rows
                if r["vote"] == "unchanged"
            )
        )
        with self.assertRaises(ValueError):
            summary([*rows, rows[0]])
