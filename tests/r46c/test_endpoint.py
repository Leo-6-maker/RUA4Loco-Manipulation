from collections import Counter
from pathlib import Path
from unittest import TestCase

from research.r46c.finish import measure_sl
from research.r46c.motion import terms
from research.r46c.recount import joined, paired, read, strata, timing
from research.r46c.targets import mapped


def fixture(start, extra=None):
    s = [0.0] * 64
    s[10], s[4], s[11] = 0.33, 15.0, 1.0
    s[49:52] = [0.425, 1.12, 0.59]
    s[59] = 3.0
    z = list(s)
    z[59], z[61] = 0.0, 4.0
    return measure_sl(
        (s if i < start else z for i in range(21000)), {0: 0.0, start - 1: 0.04, **(extra or {})}
    )


class Endpoints(TestCase):
    def test_final_window_and_last_close(self):
        self.assertEqual(fixture(20900)["first_ms"], 42000)
        self.assertEqual(fixture(20900)["at42"], 1)
        self.assertEqual(fixture(20901)["at42"], 0)
        self.assertEqual(fixture(20000, {20998: 0.0})["at42"], 0)

    def test_clipping_uses_imu_site(self):
        s = [0.0] * 64
        s[11] = 1
        xyz, x, y = mapped(s, s, [0.60, 0, 0.62])
        self.assertAlmostEqual(xyz[0], 0.56 - 0.02557)
        self.assertAlmostEqual(x, 0.06557)
        self.assertEqual(y, 0)

    def test_rigid_change(self):
        a = [0.0] * 64
        a[11], a[15] = 1.0, 0.4
        b = a.copy()
        b[11:15] = [2**-0.5, 0, 0, 2**-0.5]
        b[8], b[15], b[16] = 0.01, 0.01, 0.4
        diff = terms(a, b, a, b)
        self.assertAlmostEqual(diff["rotation"], -0.4)
        self.assertAlmostEqual(diff["arm"], 0)

    def test_public_cross_checks(self):
        p = Path(__file__).resolve().parents[2] / "reports/r46c"
        cells = joined(p)
        self.assertEqual(Counter(a["status"] for a in cells)["aligned"], 713)
        self.assertEqual(sum(a["stage_loss"] == "unknown" for a in cells), 1)
        for f in (timing, strata, paired):
            saved = read(p, f.__name__)
            computed = list(f(cells))
            self.assertEqual(saved, [{k: str(r.get(k, "")) for k in saved[0]} for r in computed])
