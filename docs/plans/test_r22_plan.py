"""Synthetic disposition tests. No process control or application imports."""

import copy
import unittest

from r22_clock import summarize
from r22_next import NATIVE, ORDER, advise, read, validate

PLAN = "a" * 40
CAMPAIGN = "test"
Q = read("QUEUE")
M = read("MATRIX")


class Ledger(unittest.TestCase):
    def setUp(self):
        self.events = [
            dict(event="HEADER", campaign=CAMPAIGN, plan=PLAN, base=Q["application_base"])
        ]

    def result(self):
        return advise(Q, self.events, PLAN, CAMPAIGN)

    def add(self, event, stage, **kwargs):
        self.events.append(dict(event=event, stage=stage, evidence="mock", **kwargs))

    def walk(self, fail=(), trip=None, until=None):
        for _ in ORDER:
            result = self.result()
            if not result["frontier"]:
                break
            stage, action, _ = result["frontier"][0]
            if stage == until:
                return result
            if action == "CLOSE":
                self.add("END", stage, status="BLOCKED", reason="dependency")
                continue
            self.add("BEGIN", stage)
            if stage == trip:
                self.add("TRIP", stage, reason="mock latch")
            status = "FAIL" if stage in fail or stage == trip else "PASS"
            self.add("END", stage, status=status, reason="fixture", shared_stop=stage == trip)
        return self.result()

    def test_design(self):
        validate(Q, M)
        self.assertEqual((len(ORDER), len(M["rows"])), (26, 22))
        q = copy.deepcopy(Q)
        q["limits"]["native_max"] = 11
        with self.assertRaises(ValueError):
            validate(q, M)

    def test_widened_path(self):
        q = copy.deepcopy(Q)
        q["stages"][ORDER.index("I1")]["requires"] = []
        with self.assertRaises(ValueError):
            validate(q, M)

    def test_all(self):
        result = self.walk()
        self.assertEqual(result["slots_used"], NATIVE)
        self.assertTrue(result["sealed"])
        self.assertFalse(result["permission"])
        self.assertEqual(result["frontier"], [])

    def test_no_sync(self):
        result = self.walk(fail={"SYNC"})
        self.assertEqual(result["slots_used"], [])
        for stage in ("OWNER", "BENCH", "CLEAR", "SCORE", "Z"):
            self.assertEqual(result["terminal"][stage], "PASS")

    def test_only_n1(self):
        result = self.walk(fail={"OWNER", "N_MORE"})
        self.assertEqual(result["slots_used"], ["N1"])
        self.assertTrue(result["sealed"])

    def test_natural_only(self):
        result = self.walk(fail={"I_READY"})
        self.assertEqual(result["slots_used"], "N1 N2 N3 H1 C1 C2 H2".split())

    def test_treatment_only(self):
        self.assertEqual(self.walk(fail={"QUAL_N"})["slots_used"], NATIVE)

    def test_no_route(self):
        self.assertEqual(self.walk(fail={"QUAL_N", "QUAL_I"})["slots_used"], NATIVE[:6])

    def test_failed_c1(self):
        result = self.walk(fail={"C1"})
        self.assertNotIn("C2", result["slots_used"])
        self.assertIn("H2", result["slots_used"])

    def test_trip_at_every_slot(self):
        for index, slot in enumerate(NATIVE):
            result = self.walk(trip=slot)
            self.assertEqual(result["slots_used"], NATIVE[: index + 1])
            self.assertTrue(result["native_closed"] and result["sealed"])
            self.setUp()

    def test_incomplete(self):
        self.walk(until="I1")
        self.add("BEGIN", "I1")
        result = self.result()
        self.assertEqual(result["frontier"], [])
        self.assertEqual(result["reconcile_only"], "I1")
        self.assertEqual(result["slots_used"], ["N1", "I1"])
        self.add("BEGIN", "I1")
        with self.assertRaises(ValueError):
            self.result()

    def test_trip_not_recorded(self):
        self.walk(until="N1")
        self.add("BEGIN", "N1")
        self.add("END", "N1", status="FAIL", reason="mock", shared_stop=True)
        with self.assertRaises(ValueError):
            self.result()

    def test_early_start(self):
        self.add("BEGIN", "I1")
        with self.assertRaises(ValueError):
            self.result()

    def test_wrong_header_or_blank_evidence(self):
        with self.assertRaises(ValueError):
            advise(Q, self.events, PLAN, "other")
        self.events.append({"event": "BEGIN", "stage": "BASE", "evidence": ""})
        with self.assertRaises(ValueError):
            self.result()

    def test_seal_failure(self):
        self.assertFalse(self.walk(fail={"Z"})["sealed"])
        self.add("BEGIN", "BASE")
        with self.assertRaises(ValueError):
            self.result()


class Clock(unittest.TestCase):
    @staticmethod
    def row(a, r, b):
        return dict(m0_ns=a, real_ns=r, m1_ns=b)

    def test_step(self):
        result = summarize([self.row(1, 10**10 + 1, 1), self.row(11, 10**10 + 11 - 616056000, 11)])
        self.assertEqual(result["largest_adjacent_backward_lower_ns"], 616056000)
        self.assertEqual(result["span_lower_ns"], 10)

    def test_uncertainty(self):
        result = summarize([self.row(0, 100, 4), self.row(10, 107, 13), self.row(20, 130, 23)])
        self.assertEqual(result["largest_adjacent_backward_lower_ns"], 0)
        self.assertEqual(result["largest_adjacent_forward_lower_ns"], 10)
        self.assertEqual(result["max_read_gap_upper_ns"], 13)

    def test_bad_rows(self):
        for rows in (
            [],
            [self.row(2, 1, 1)],
            [self.row(0, 1, 3), self.row(2, 4, 4)],
            [self.row(0, 1.0, 0)],
        ):
            with self.assertRaises(ValueError):
                summarize(rows)


if __name__ == "__main__":
    unittest.main()
