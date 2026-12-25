"""Synthetic regression checks for R29 geometry metrics. No robot or service."""

import math
import unittest

from score_r29_pose import summarize


def trace(n=205):
    return dict(
        schema="rua.r29.pose.v1",
        frame="world",
        unit="m",
        step_ns=10_000_000,
        reset_xyzw=[0.0, 0.0, 0.4, 0.0, 0.0, 0.0, 1.0],
        active_end_step=500,
        hold_request_step=501,
        ticks=[[400 + i, 0.008, 0.0, 0.4, 0.0, 0.0, 0.0, 1.0] for i in range(n)],
    )


class PoseTests(unittest.TestCase):
    def test_position_only(self):
        d = trace()
        for r in d["ticks"]:
            r[-2:] = [math.sin(math.pi / 12), math.cos(math.pi / 12)]
        result = summarize(d)
        self.assertTrue(result["tail_position_ok"])
        self.assertFalse(result["tail_pose_5deg_ok"])
        self.assertAlmostEqual(result["active_final_deg"], 30.0)

    def test_quaternion_sign(self):
        d = trace()
        d["ticks"][10][-1] = -1.0
        self.assertTrue(summarize(d)["tail_pose_5deg_ok"])

    def test_early_excursion(self):
        d = trace()
        d["ticks"][104][3] = 0.35
        h = summarize(d)["hold"]
        self.assertAlmostEqual(h["max_tcp_excursion_from_request_mm"], 50)
        self.assertEqual(h["first_outside_ms"], 30)
        self.assertFalse(h["position_1s"])
        self.assertAlmostEqual(h["final_observed_error_mm"], 8)

    def test_censored(self):
        self.assertIsNone(summarize(trace(103))["hold"]["position_1s"])
        d = trace(103)
        d["ticks"][102][1] = 0.021
        self.assertFalse(summarize(d)["hold"]["position_1s"])

    def test_outside_at_request(self):
        d = trace()
        d["ticks"][101][1] = 0.012
        self.assertTrue(summarize(d)["hold"]["outside_at_request"])

    def test_time_windows(self):
        d = trace()
        d["ticks"][0][1] = 0.011
        result = summarize(d)
        self.assertFalse(result["tail_position_ok"])
        self.assertAlmostEqual(result["in_band_tail_span_s"], 0.99)
        self.assertTrue(result["hold"]["position_1s"])

    def test_threshold(self):
        d = trace()
        d["ticks"][66][1] = 0.010
        self.assertTrue(summarize(d)["tail_position_ok"])
        d["ticks"][66][1] = 0.01001
        self.assertFalse(summarize(d)["tail_position_ok"])

    def test_no_release(self):
        d = trace(101)
        del d["hold_request_step"]
        self.assertIsNone(summarize(d)["hold"])

    def test_invalid_samples(self):
        for column, value in ((0, 416), (1, float("nan")), (-1, 0)):
            d = trace()
            d["ticks"][15][column] = value
            with self.assertRaises(ValueError):
                summarize(d)

    def test_invalid_window(self):
        for key, value in (
            ("frame", "mount"),
            ("unit", "mm"),
            ("active_end_step", 499),
            ("hold_request_step", 499),
            ("step_ns", True),
        ):
            with self.assertRaises(ValueError):
                summarize({**trace(), key: value})


if __name__ == "__main__":
    unittest.main()
