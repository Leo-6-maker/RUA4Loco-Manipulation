import unittest
from copy import deepcopy
from types import SimpleNamespace

from research.r46c_onset.recount import OUT, link, rows
from research.r46c_onset.witness import check_wire, payload, verify_exit


class Observed(unittest.TestCase):
    def test_earlier_correct_does_not_excuse_later(self):
        p = [
            (5.0, 101.0, 1.0, 0.1, -0.2, 0.24, 0.28, 0.0, 0.0, 0.0, 0.0, 0.0),
            (2.0, 102.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        ]
        packets = [(a, dict(send_ns=15)) for a in p]
        events = [
            dict(
                id=101,
                event="walk",
                epoch=1,
                tick=1,
                step=5,
                sim_time=0.01,
                mono_ns=16,
                dx=0.1,
                dy=-0.2,
                dz=0.24,
                dur=0.28,
                grip=0.0,
            ),
            dict(
                id=102,
                event="cancel",
                epoch=2,
                tick=2,
                step=10,
                sim_time=0.02,
                mono_ns=17,
                dx=0,
                dy=0,
                dz=0,
                dur=0,
                grip=0,
            ),
        ]
        # grip target of a WALK is inherited. Include the actual grip action.
        packets.insert(
            0, ((3.0, 100.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), dict(send_ns=9))
        )
        events.insert(
            0,
            dict(events[1], id=100, event="grip", epoch=1, tick=0, step=0, sim_time=0, mono_ns=10),
        )
        check_wire(packets, events, 0)
        for edit in [
            dict(dx=0.0001),
            dict(epoch=1),
            dict(id=101),
            dict(step=11),
            dict(mono_ns=14),
            dict(event="release"),
            dict(grip=0.044),
        ]:
            bad = deepcopy(events)
            bad[-1].update(edit)
            with self.assertRaises(ValueError):
                check_wire(packets, bad, 0)
        for bad in [events[:-1], events + [events[-1]], list(reversed(events))]:
            with self.assertRaises(ValueError):
                check_wire(packets, bad, 0)

    def test_exit(self):
        t = dict(exit_code=0, summary=dict(exit_code=0))
        s = SimpleNamespace(
            task_id="a",
            session_id="b",
            terminal_cause="EOFError",
            terminal_ns=15,
            visibility_ns=[12],
        )
        r = dict(
            export_ns=20,
            terminal=dict(
                kind="eof", task_id="a", session_id="b", cause="EOFError", terminal_ns=15
            ),
        )
        m = ["END,80,simulation_end"]
        verify_exit(t, s, r, m)
        for args in [
            (dict(t, exit_code=1), s, r, m),
            (t, s, r, m + m),
            (t, s, r, ["END,1,timeout"]),
            (t, s, dict(r, export_ns=7), m),
            (t, SimpleNamespace(**dict(vars(s), terminal_cause="Timeout")), r, m),
        ]:
            with self.assertRaises(ValueError):
                verify_exit(*args)

    def test_packets(self):
        db = link(rows(OUT / "prefix_check.csv"), rows(OUT / "v_clock.csv"))
        self.assertEqual(len(db), 16)
        pairs = rows(OUT / "candidate_mapping.csv")
        for r in db:
            v, f = [p for p in pairs if p["block"] == r["block"]]
            for p in [v, f]:
                wire = tuple(
                    float(p[k])
                    for k in ("op", "cid", "epoch", "vx", "vy", "yaw_rate", "duration", "grip")
                ) + (0.0, 0.0, 0.0, 0.0)
                self.assertEqual(payload(wire)["struct_sha256"], p["struct_sha256"])
            self.assertEqual(v["struct_sha256"], r["packet_sha256"])
            self.assertEqual(float(f["vx"]), float(v["vx"]) * 0.75)
            self.assertEqual(float(f["vy"]), float(v["vy"]) * 0.75)
            for name in ("duration", "grip", "epoch", "cid", "yaw_rate", "op", "r0", "r1", "r2"):
                self.assertEqual(v[name], f[name])
