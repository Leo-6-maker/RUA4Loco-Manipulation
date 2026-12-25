"""Synthetic geometry fixtures for the R27 offline helper. No application dependencies."""

import unittest

from score_r27_pair import score


def fixture():
    def run(name, active, offset):
        rows = []
        for i in range(451):
            dz = 0.005 * min(1.0, i / 100)
            if active:
                dz -= 0.003 * max(0.0, min(1.0, (i - 250) / 100))
            rows.append([offset + i, 0.2, -0.1, 0.41 + dz])
        return {"id": name, "ticks": rows}

    return {
        "schema": "rua.r27.fixed_pair.v1",
        "frame": "world",
        "unit": "m",
        "dt_ns": 10_000_000,
        "a_end": 200,
        "b_start": 250,
        "b_end": 450,
        "active": run("act", True, 201),
        "silent": run("ctrl", False, 763),
    }


class Geometry(unittest.TestCase):
    def test_nominal(self):
        s = score(fixture())
        self.assertTrue(s["geometry_contrast"])
        self.assertAlmostEqual(s["active"]["net_z_mm"], 2)
        self.assertAlmostEqual(s["extra_down_mm"], 3)
        self.assertFalse(s["silent"]["b_geometry_ok"])
        self.assertEqual(s["gap_sim_ms"], 500)
        self.assertEqual(s["tail_points"], 101)
        self.assertEqual(s["scope"], "geometry_only")

    def test_drift_into_target_is_not_evidence(self):
        p = fixture()
        p["silent"]["ticks"] = p["active"]["ticks"]
        self.assertFalse(score(p)["geometry_contrast"])

    def test_first_window_matters(self):
        p = fixture()
        p["silent"]["ticks"][121][2] += 0.0006
        self.assertFalse(score(p)["geometry_contrast"])

    def test_lateral_peak_even_with_perfect_endpoint(self):
        p = fixture()
        p["active"]["ticks"][350][1] += 0.0007
        s = score(p)
        self.assertAlmostEqual(s["active"]["b_final_error_mm"], 0)
        self.assertFalse(s["active"]["b_geometry_ok"])

    def test_exact_boundary(self):
        p = fixture()
        p["active"]["ticks"][450][1] += 0.0005
        self.assertTrue(score(p)["geometry_contrast"])
        p["active"]["ticks"][450][1] += 0.00001
        self.assertFalse(score(p)["geometry_contrast"])

    def test_directional_contrast(self):
        p = fixture()
        p["active"]["ticks"][250][3] -= 0.002
        s = score(p)
        self.assertTrue(s["active"]["b_geometry_ok"])
        self.assertAlmostEqual(s["active"]["gap_drift_mm"], 2)
        self.assertFalse(s["geometry_contrast"])

    def test_no_reanchor(self):
        p = fixture()
        for row in p["active"]["ticks"][250:]:
            row[3] += 0.001
        self.assertAlmostEqual(score(p)["active"]["b_peak_mm"], 1)

    def test_units_time(self):
        for field, value in (
            ("frame", "base"),
            ("unit", "mm"),
            ("dt_ns", False),
            ("a_end", 99),
            ("b_start", 100),
            ("b_end", 320),
            ("b_end", 451),
            ("dt_ns", 0),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                score({**fixture(), field: value})

    def test_gaps_and_duplicates(self):
        for shift in (1, -1):
            p = fixture()
            p["active"]["ticks"][360][0] += shift
            with self.assertRaises(ValueError):
                score(p)

    def test_nonfinite(self):
        p = fixture()
        p["silent"]["ticks"][17][3] = float("nan")
        with self.assertRaises(ValueError):
            score(p)

    def test_run_identity(self):
        p = fixture()
        p["silent"]["id"] = "act"
        with self.assertRaises(ValueError):
            score(p)


if __name__ == "__main__":
    unittest.main()
