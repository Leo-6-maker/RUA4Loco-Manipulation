import unittest
from collections import Counter
from pathlib import Path

from research.r46c.pilot import design, exact, paired
from research.r46c.recount import read


class Pilot(unittest.TestCase):
    def test_design_balance(self):
        rows = design()
        self.assertEqual(len(rows), 72)
        self.assertEqual(
            read(Path(__file__).resolve().parents[2] / "reports/r46c", "PILOT_DRAFT"),
            [{k: str(v) for k, v in r.items()} for r in rows],
        )
        orders = Counter("".join(x["arm"] for x in rows[i : i + 3]) for i in range(0, 72, 3))
        self.assertEqual(len(orders), 6)
        self.assertEqual(set(orders.values()), {4})
        self.assertEqual(
            len({(x["delay"], x["relative"], x["position"], x["arm"]) for x in rows}), 72
        )

    def test_missing_and_truncation(self):
        rows = [dict(r, at42="0", J="0") for r in design()]
        rows[0]["at42"] = "NA"
        rows[2]["at42"] = "1"
        result = paired(rows, True)[0]
        self.assertEqual(result["known"], 23)
        self.assertEqual(result["lower_pp"], 0)
        self.assertAlmostEqual(result["upper_pp"], 100 / 24)
        self.assertIsNone(result["exact_two_sided"])
        with self.assertRaises(ValueError):
            paired(rows[1:], True)

    def test_mcnemar(self):
        self.assertEqual(exact(0, 0), 1)
        self.assertEqual(exact(6, 0), 0.03125)
        self.assertEqual(exact(5, 1), 14 / 64)
