"""No host archives or launch permissions required."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from research.r46c import ledger, onset, shadow


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.rows = ledger.read_rows("r42bC")

    def test_sealed_main_cohort(self):
        s = ledger.summarize(self.rows, 64, {"B", "V"})
        self.assertEqual(s["blocks"]["even"]["any_midgap"], 9)
        self.assertEqual(s["blocks"]["odd"]["any_midgap"], 1)
        self.assertEqual(s["outcomes"]["V_odd"], [1, 2, 9, 12, 8, 0])

    def test_unknown_kept_in_denominator(self):
        self.rows[0].update(at42="NA", integrity_fault="1")
        s = ledger.summarize(self.rows, 64, {"B", "V"})
        self.assertEqual(s["cells"], 128)
        self.assertEqual(s["blocks"]["odd"]["complete"], 31)
        self.assertEqual(s["outcomes"]["V_odd"][-1], 1)

    def test_late_floor_drop(self):
        late = dict(
            self.rows[0],
            at42="0",
            J="0",
            floor_drop="1",
            first_settled_ms="31434",
            abort_reason="unrecoverable_floor_drop",
        )
        self.assertEqual(ledger.outcome(late), "settled_then_failed")

    def test_wrong_pair(self):
        for key in ("vision_seed", "phase", "delay_ms", "shift", "origin_step"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                ledger.summarize(
                    [dict(self.rows[0], **{key: "-999"}), *self.rows[1:]], 64, {"B", "V"}
                )

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            ledger.summarize(self.rows + [self.rows[0]], 64, {"B", "V"})


def fixture(path, *, wrong_counter=False, wrong_slip=False):
    rx = 2300
    k = onset.step(rx)
    (path / "events.csv").write_text(
        f"tick,step,event,id,dx,dy\n0,{k},walk,42,0.1,0.2\n", encoding="utf-8"
    )
    with (path / "ticks.bin").open("wb") as f:
        f.seek((rx - 1) * onset.TICK.size)
        for drive in range(rx - 1, rx + 5):
            r = [0.0] * 24
            r[0], r[1] = onset.step(drive), drive
            r[4] = drive // 4 + int(wrong_counter and drive == rx)
            f.write(onset.TICK.pack(*r))
    with (path / "states.bin").open("wb") as f:
        f.seek(k * onset.STATE.size)
        for j in range(246):
            r = [0.0] * 64
            r[0], r[4], r[51], r[59] = k + j, 15 if j < 4 else 12, 0.59, 3 if j < 20 else 0
            r[7] = 4 if 1 <= j < 210 or (wrong_slip and j == 0) else int(210 <= j < 245)
            f.write(onset.STATE.pack(*r))


class TestClock(unittest.TestCase):
    def test_old_velocity_on_coincident_tick(self):
        for rx in range(2260, 2342, 2):
            times = []
            for offset in range(4):
                d = onset.next_inference((rx + offset) % 4, rx)
                times.append((onset.step(d) - onset.step(rx)) * 2)
            self.assertEqual(times, [20, 4, 10, 14])

    def test_odd_receive_rejected(self):
        with self.assertRaises(ValueError):
            onset.next_inference(2, 2301)

    def test_binary_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            fixture(p)
            result = onset.inspect_run(p, 0, 0)
            self.assertEqual(result["eligible_delay_ms"], 20)
            self.assertEqual(result["first_feet_change_ms"], 8)
            self.assertEqual(result["first_not_dual_pad_ms"], 40)
            self.assertIsNone(result["leg_drive_step"])
            self.assertEqual(result["slip_steps"], 209)

    def test_malformed_traces(self):
        for key in ("wrong_counter", "wrong_slip"):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                fixture(Path(tmp), **{key: True})
                onset.inspect_run(Path(tmp), 0, 0)

    def test_override_before_inference(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            with (folder / "events.csv").open("a", encoding="utf-8") as f:
                f.write("1,5755,cancel,43,0,0\n")
            result = onset.inspect_run(folder, 0, 0)
            self.assertEqual(result["status"], "ambiguous_or_zero_walk")
            self.assertNotIn("eligible_delay_ms", result)

    def test_no_carry_walk(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            (folder / "events.csv").write_text("event\ngrip\n", encoding="utf-8")
            self.assertEqual(onset.inspect_run(folder, 0, 0)["status"], "no_qualifying_walk")


class TestShadow(unittest.TestCase):
    def setUp(self):
        self.frames = []
        self.proposal = dict(decision_ns=20, epoch=7, tick=15, tag="carry_a_to_b", op=5, first=True)
        for t in range(10, 16):
            row = [0.0] * 52
            row[0], row[5], row[28], row[45] = t, 7, 15, 70
            self.frames.append(
                SimpleNamespace(
                    row=row,
                    tick=t,
                    protected=False,
                    gap=0,
                    visible_ns=t,
                    source_visible_ns=t - 3,
                    arrival_ns=t,
                    source_tick=t - 3,
                    vision_age_ms=30,
                )
            )

    def vote(self, **changes):
        return shadow.shadow(self.frames, **(self.proposal | changes)).label

    def test_feature_boundary(self):
        self.assertEqual(self.vote(), "unchanged")
        for i in [30, 31, 32, 36, 37, 44, 46]:
            self.frames[-1].row[i] = 999
        self.assertEqual(self.vote(), "unchanged")
        self.frames[-1].row[10] = 0.003
        self.assertEqual(self.vote(), "soft_start")

    def test_missing_or_future(self):
        self.assertEqual(self.vote(epoch=8), "unknown")
        self.assertEqual(self.vote(decision_ns=14), "unknown")
        self.frames[-1].source_tick = 14
        self.assertEqual(self.vote(), "unknown")

    def test_wrong_stage(self):
        self.assertEqual(self.vote(first=False), "outside")
        self.assertEqual(self.vote(op=0), "outside")
        self.assertEqual(self.vote(tag="reposition_b"), "outside")

    def test_protected(self):
        self.frames[-1].protected = True
        self.assertEqual(self.vote(), "unknown")
