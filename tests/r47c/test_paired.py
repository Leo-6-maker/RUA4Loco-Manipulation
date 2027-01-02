"""Offline arithmetic fixtures only. All task identifiers and outcomes are synthetic."""

import unittest
from dataclasses import replace
from itertools import product

from research.r47c.paired import ALERTS, Trial, analyze, schedule


def example():
    """F2 and F3 rescues, with an explicit F1 regression."""
    rows = []
    for (block, arm), family in schedule().items():
        ok = {
            "V": family not in {"F2", "F3"},
            "A": block not in {"R47_P02", "R47_P05", "R47_P08", "R47_P09"},
            "AC": block != "R47_P01",
        }[arm]
        rows.append(
            Trial(
                block,
                arm,
                f"fixture-{block}/{arm}",
                "synthetic",
                started=True,
                at42=ok,
                measured_exit42=ok,
                full_acceptance=ok,
                evidence_complete=True,
                floor_drop=False,
                start_drop=False,
                b_recovery=False,
                fallback=False,
                model_covered=(family != "SL") if arm == "AC" else None,
                stable_delivery_ms={"V": 30000, "A": 31000, "AC": 32000}[arm] if ok else None,
                action_count=3,
                **dict.fromkeys(ALERTS, False),
            )
        )
    return rows


class TestP(unittest.TestCase):
    def test_paired_and_interval(self):
        out = analyze(example())
        self.assertTrue(all(out["checks"].values()))
        self.assertFalse(out["eligible_for_review"])
        self.assertEqual(out["positive_families"], ["F2", "F3"])
        data = out["overall"]
        self.assertEqual(data["arms"]["AC"]["model_covered"]["yes"], 20)
        self.assertEqual(data["arms"]["V"]["at42"]["yes"], 16)
        ac = data["pairs"]["AC-V"]
        primary = ac["at42"]
        self.assertEqual((primary["wins"], primary["ties"], primary["losses"]), (8, 15, 1))
        self.assertEqual(primary["regressed"], ["R47_P01"])
        self.assertEqual(primary["mcnemar_p"], 20 / 512)
        self.assertEqual(primary["full_bounds_pp"], [700 / 24] * 2)
        # Direct enumeration: F1 is the only stratum with variable AC-V differences.
        dist = sorted(100 * (8 + sum(a)) / 24 for a in product([-1, 0, 0, 0], repeat=4))
        self.assertEqual(primary["bootstrap95_pp"], [dist[6], dist[249]])
        self.assertEqual(ac["delivery_s"], dict(n=15, mean=2))
        self.assertEqual(ac["cost42_s"], dict(n=24, mean=(30 - 80 + 12) / 24))
        self.assertEqual(data["pairs"]["AC-A"]["J"]["net_known"], 3)
        self.assertEqual(data["pairs"]["A-V"]["at42"]["net_known"], 4)

    def test_missing_preserves_partial_information(self):
        rows = example()
        # AC failed P01. V not started. V failed P02. No AC record.
        rows[0] = Trial("R47_P01", "V", "unstarted", "synthetic", started=False)
        del rows[3]
        out = analyze(rows)
        self.assertEqual(out["missing_slots"], ["R47_P02/AC"])
        self.assertEqual(out["overall"]["arms"]["V"]["started"]["no"], 1)
        self.assertEqual(out["overall"]["arms"]["AC"]["started"]["unknown"], 1)
        primary = out["overall"]["pairs"]["AC-V"]["at42"]
        self.assertEqual(primary["known"], 22)
        self.assertEqual(primary["full_bounds_pp"], [600 / 24, 800 / 24])
        self.assertIsNone(primary["bootstrap95_pp"])
        self.assertFalse(out["checks"]["complete"])
        absent = analyze([])["overall"]["pairs"]["AC-V"]["at42"]
        self.assertEqual(absent["full_bounds_pp"], [-100, 100])
        self.assertIsNone(absent["known_pp"])
        self.assertIsNone(absent["mcnemar_p"])

    def test_j_only_is_not_delivery_gain(self):
        rows = [
            replace(
                r,
                at42=True,
                measured_exit42=True,
                full_acceptance=r.arm == "AC",
                stable_delivery_ms=42000,
            )
            for r in example()
        ]
        out = analyze(rows)
        pair = out["overall"]["pairs"]["AC-V"]
        self.assertEqual(pair["at42"]["mcnemar_p"], 1)
        self.assertEqual(pair["J"]["wins"], 24)
        self.assertFalse(out["checks"]["net_gain_both"])
        self.assertFalse(out["checks"]["multiple_families"])
        self.assertIsNone(replace(rows[-1], full_acceptance=None).J)
        self.assertFalse(replace(rows[-1], measured_exit42=False, full_acceptance=None).J)

    def test_primary_insufficient(self):
        rows = [replace(r, measured_exit42=False) if r.arm == "AC" else r for r in example()]
        rows[0] = replace(rows[0], unauthorized=True)
        out = analyze(rows)
        self.assertEqual(out["alerts"]["unauthorized"], ["R47_P01/V"])
        self.assertFalse(out["checks"]["no_alerts"])
        self.assertTrue(out["checks"]["net_gain_both"])
        self.assertFalse(out["checks"]["exit_nonloss_both"])

    def test_design_and_rejections(self):
        rows = example()
        a, b = rows[:2]
        for bad in (
            [b, a],
            [a, a],
            [a, replace(b, task_id=a.task_id)],
            [replace(a, block="other")],
            [replace(a, evidence_kind="historical")],
            [replace(a, evidence_kind="R47-D")],
        ):
            with self.assertRaises(ValueError):
                analyze(bad)
        for kwargs in (
            dict(at42=1),
            dict(started=False),
            dict(stable_delivery_ms=42001),
            dict(stable_delivery_ms=float("nan")),
        ):
            with self.assertRaises(ValueError):
                replace(a, **kwargs)
