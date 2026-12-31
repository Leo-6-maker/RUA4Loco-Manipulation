"""Offline scientific counterexamples and checks of both timing conventions."""

import json
import math
import unittest
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from . import audit_contact, audit_grip, audit_sense, opportunities, rules, selection
from .audit_contact import ROOT, read


class Prefix(unittest.TestCase):
    def sample(self, x=0.015):
        return rules.Point(
            10, 6, 45, (0.0, 0.0), 14.9, 0, 4, tuple((i, i - 3, x, 0.0) for i in range(41, 46))
        )

    def test_bounds_and_strict_speed(self):
        for x, accepted, soft, abstain in (
            (0.013, "1", "1", "1"),
            (0.015, "1", "1", "?"),
            (0.016, "0", "1", "?"),
            (0.017, "0", "1", "?"),
            (0.01700001, "0", "0", "0"),
        ):
            q = self.sample(x)
            a = rules.predict(q)
            self.assertEqual((a["S15"], a["S17"], a["U"]), (accepted, soft, abstain))
            for bad in [replace(q, pads=1), replace(q, speed=15), replace(q, support=1)]:
                self.assertTrue(
                    all(rules.predict(bad)[m] == "0" for m in ("S15", "S17", "P15", "U"))
                )

    def test_cannot_use_repeats_future_or_crossing_target(self):
        q = self.sample()
        for invalid in [
            replace(q, version=39),
            replace(q, entered=42),
            replace(q, tick=44),
            replace(q, images=()),
            replace(q, speed=math.nan),
            replace(q, images=q.images[:-1] + ((45, 41, 0.0, 0.0),)),
            replace(q, images=q.images[:-1] + ((45, 46, 0.0, 0.0),)),
        ]:
            self.assertFalse(rules.predict(invalid))
        result = rules.predict(replace(q, images=q.images[-4:]))
        self.assertEqual((result["P15"], result["E15"], result["S15"]), ("NA", "NA", "1"))

    def test_median_is_not_a_proof(self):
        q = self.sample(0)
        corrupted = tuple((t, s, 0.022 if t >= 43 else x, y) for t, s, x, y in q.images)
        self.assertEqual(rules.predict(replace(q, images=corrupted))["P15"], "0")
        # With a late step, the older 3 frames dominate even when both newest disagree.
        moved = tuple((t, s, 0.022 if t >= 44 else x, y) for t, s, x, y in q.images)
        hints = rules.predict(replace(q, images=moved))
        self.assertEqual((hints["P15"], hints["E15"]), ("1", "0"))

    def test_real_exit_tampering(self):
        r = next(
            z
            for z in read(ROOT / "sense/verification.csv")
            if z["name"] == "V-10" and z["truth"] == "1" and z["S15"] == "0"
        )
        audit_sense.verify(r)
        for change in [
            dict(truth="0"),
            dict(tick="4200"),
            dict(pad_frames="1"),
            dict(actual="1"),
            dict(collect_ms="0"),
            dict(P15="0"),
        ]:
            with self.assertRaises(ValueError):
                audit_sense.verify({**r, **change})
        images = json.loads(r["images"])
        images[-1][1] = images[-2][1]
        with self.assertRaises(ValueError):
            audit_sense.verify(dict(r, images=json.dumps(images)))

    def test_hold_cannot_certify_transport(self):
        signals = [[i, 26.671, 15.935, 603.882, 0] for i in (1, 2, 3)]
        self.assertEqual(rules.hold_hints(signals), ("0", "1", "1"))
        self.assertEqual(rules.hold_hints(signals[::2])[-1], "NA")
        for tail in [
            [3, 16, 0.20, 600, 0],
            [3, 16, 15, 544, 0],
            [3, 16, 15, 600, 4],
            [3, 30.01, 15, 600, 0],
        ]:
            self.assertEqual(rules.hold_hints(signals[:-1] + [tail])[-1], "0")
        self.assertEqual(rules.hold_hints([]), ("NA",) * 3)


class ReceiptAndTiming(unittest.TestCase):
    def test_no_alarm_relabel_or_ghost_write(self):
        base = ROOT / "grip"
        stop = json.loads((base / "V17_stop.json").read_bytes())
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "V17_commands.csv").write_bytes((base / "V17_commands.csv").read_bytes())
            for change in [
                dict(last_state=8885),
                dict(post_alarm_writes=1),
                dict(collision_id=42),
                dict(active_arm=1010),
                dict(delivery=True),
            ]:
                (p / "V17_stop.json").write_text(json.dumps(dict(stop, **change)), encoding="utf-8")
                with self.assertRaises(ValueError):
                    audit_grip.audit(p)

    def test_reject_disjoint_steps_force_and_reset(self):
        p = ROOT / "contact"
        case = next(r for r in read(p / "population.csv") if r["name"] == "V-07")
        frames = [r for r in read(p / "force_steps.csv") if r["name"] == case["name"]]
        audit_contact.parse(frames, case)
        for mutation in [
            dict(k="0"),
            dict(fy_N="-1.24"),
            dict(y_mm="0"),
            dict(normal0_N="50"),
            dict(vy_m_s="nan"),
        ]:
            changed = [frames[0], dict(frames[1], **mutation), *frames[2:]]
            with self.assertRaises(ValueError):
                audit_contact.parse(changed, case)
        with self.assertRaises(ValueError):
            audit_contact.parse(frames[:-1], case)

    def test_one_tick_boundary_pending_and_no_outcome_input(self):
        v = {int(q["tick"]): q for q in read(ROOT / "visible.csv") if q["name"] == "D-14"}
        x = v[3618]
        a = opportunities.classify(x, 2, 0)
        self.assertEqual((a[1]["C2"], a[1]["C3"]), ("KEEP", "WAIT"))
        self.assertEqual(opportunities.classify(v[3619], 2, 1)[1]["C3"], "KEEP")
        self.assertEqual(opportunities.classify(x, 2, 18)[1]["C3"], "KEEP")
        self.assertEqual(a, opportunities.classify(dict(x, truth="0", at42="1", arm="C2"), 2, 0))
        for bad in [dict(source=3619), dict(active=-1), dict(age_ms=0)]:
            with self.assertRaises(ValueError):
                opportunities.classify(dict(x, **bad), 2, 0)
        h = dict(iters=2, wait_age=0, wait_count=0)
        self.assertEqual(
            selection.features(x, h), selection.features(dict(x, truth="1"), dict(h, at42="0"))
        )
        self.assertNotEqual(selection.features(x, h), selection.features(v[3619], h))


class Alignment(unittest.TestCase):
    def test_window_truth_and_limits(self):
        baseline = {
            (r["name"], r["tick"]): r
            for r in read(ROOT / "sense/verification.csv")
            if r["mode"] == "published"
        }
        alt = read(ROOT / "alignment/preceding.csv")
        self.assertEqual(len(baseline), len(alt))
        self.assertEqual(sum(r["cohort"] == "eligible" for r in alt), 215)
        for r in alt:
            b = baseline.pop((r["name"], r["tick"]))
            self.assertEqual(
                (r["step_local"], r["step_no_B"], r["step_pads"]),
                (b["truth"], b["missing_B_frames"], b["pad_frames"]),
            )
        terminals = read(ROOT / "alignment/terminal.csv")
        self.assertEqual(len(terminals), 71)
        self.assertEqual(Counter(r["step_window"] for r in terminals), {"NA": 18, "1": 53})
        self.assertEqual(
            Counter(r["original_at42"] for r in terminals), {"NA": 16, "1": 53, "0": 2}
        )
        for r in terminals:
            for key in ("chain", "window", "local", "pads", "no_B", "valid_releases"):
                self.assertEqual(r["row_" + key], r["step_" + key])
            if r["step_window"] == "NA":
                self.assertLess(int(r["available_rows"]), 21000)
            else:
                self.assertGreater(int(r["available_rows"]), 21000)
                self.assertEqual(r["original_at42"], r["step_window"])

    def test_visible_label_changes(self):
        pts = read(ROOT / "alignment/points.csv")
        self.assertEqual(len(pts), 975)
        self.assertEqual(sum(x["branch_loss"] == "1" for x in pts), 42)
        changes = Counter(
            (r["context"], r["row_label"], r["step_label"])
            for r in pts
            if r["row_label"] != r["step_label"]
        )
        self.assertEqual(
            changes,
            {("detector", "supported", "strict"): 8, ("placement", "dual", "loaded_pad"): 5},
        )
        self.assertTrue(
            all(r["choice"] == "KEEP" for r in pts if r["row_surface"] != r["step_surface"])
        )
        seg = read(ROOT / "alignment/segments.csv")
        self.assertEqual(len(seg), 272)
        self.assertEqual(sum(r["unobserved_final_steps"] == "1" for r in seg), 20)
        n = 0
        for r in seg:
            self.assertEqual(r["step_first_loss_ms"] == "NA", r["row_first_loss_ms"] == "NA")
            if r["step_first_loss_ms"] != "NA":
                n += 1
                for k in ("detach_ms", "first_loss_ms", "confirmed_loss_ms"):
                    self.assertEqual(int(r["row_" + k]) - int(r["step_" + k]), 2)
        self.assertEqual(n, 36)

    def test_changed_ticks_linked_once_and_incomplete(self):
        altered = read(ROOT / "alignment/changed_ticks.csv")
        grouped = defaultdict(dict)
        for r in altered:
            self.assertNotEqual(r["step_label"], r["row_label"])
            group = grouped[r["name"], r["close_ms"]]
            self.assertNotIn(int(r["tick"]), group)
            group[int(r["tick"])] = r
            if r["step_label"] in ("supported", "strict", "unheld_air"):
                self.assertFalse(any(r[k] == "1" for k in ("H26", "W30", "T3")))
        self.assertEqual(len(altered), 949)
        self.assertEqual(sum(r["step_label"] == "NA" for r in altered), 1)
        for seq in read(ROOT / "sense/hold_spans.csv"):
            group = grouped[seq["name"], seq["close_ms"]]
            if group:
                for t in range(int(seq["start_tick"]), int(seq["until_tick"])):
                    if t in group:
                        r = group.pop(t)
                        self.assertEqual(seq["published"], "1")
                        self.assertEqual(r["row_label"], seq["state"])
                        for k in ("selected", "H26", "W30", "T3", "after_suspended"):
                            self.assertEqual(seq[k], r[k])
        self.assertFalse(any(grouped.values()))


if __name__ == "__main__":
    unittest.main()
