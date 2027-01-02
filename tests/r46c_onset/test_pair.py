from dataclasses import replace
from unittest import TestCase

from research.r46c_onset.mechanism import local, scale
from research.r46c_onset.pair import Match, attribution, commands, compare, ledger, score


def synthetic(n=1001):
    out = []
    for i in range(n):
        r = [0.0] * 64
        r[0], r[1] = i, 0.002 * i
        r[7] = 4 if 1 <= i < 210 else 1 if 210 <= i < 245 else 0
        r[11] = r[52] = 1.0
        r[49] = 0.42 - 0.0002 * i
        r[51] = 0.615
        r[56] = -0.10
        r[59] = 3 if i < 65 else 0
        r[61] = 1 if i >= 120 else 0
        out.append(r)
    return out


def fake_pair():
    packet = (5.0, 10.0, 2.0, -0.145, 0.01, 0.2, 0.28, 0.0, 0.0, 0.0, 0.0, 0.0)
    keys = dict(
        source="fixture",
        prefix="p",
        proposal_tick=1,
        gate_step=6,
        write_step=7,
        rx_step=10,
        origin=0,
        drive=4,
        phase=0,
        packet=packet,
        target=tuple(range(9)),
        bind_step=15,
        inference_index=8,
    )
    v = Match(**keys, command_seen=commands(packet), until_step=60)
    rep = packet[:3] + tuple(0.75 * x for x in packet[3:5]) + packet[5:]
    return v, replace(v, packet=rep, command_seen=commands(rep)), keys


class C7(TestCase):
    def test_contact(self):
        r = synthetic()
        data = local(r)
        self.assertEqual(
            (data["tap_ms"], data["off_ms"], data["tap_mx"], data["off_vx"]), (240, 130, 6, -100)
        )
        self.assertEqual(data["residual"], 0)
        self.assertLess(data["near_tip"], 0)
        self.assertEqual(scale([data])[1]["pair_limit"], 0.4)
        r[90][59] = 1
        self.assertNotIn("residual", local(r))
        r[90][0] = 91
        with self.assertRaises(ValueError):
            local(r)

    def test_missing(self):
        r = synthetic(55)
        self.assertIsNone(local(r)["tap_ms"])
        self.assertNotIn("off_vx", local(r))
        self.assertEqual(local(r)["off_status"], "censored_off")
        self.assertEqual(score([], r, 0, 0, None)["alignment"], "no_sl")
        self.assertIsNone(score([], r, 0, 0, None)["J"])
        r[3][7] = 0
        with self.assertRaises(ValueError):
            local(r)

    def test_inverted(self):
        r = synthetic()
        r[12][61] = 1
        self.assertEqual(local(r)["ordered"], 0)
        self.assertNotIn("residual", local(r))
        r[0][59] = 1
        with self.assertRaises(ValueError):
            local(r)

    def test_anchored(self):
        r = synthetic()
        for i, x in enumerate(r):
            x[59] = 1 if i < 3 else x[59]
            x[7] = 4 if 4 <= i < 213 else 1 if 213 <= i < 248 else 0
        a = score([], r, 0, 0, 3)
        self.assertEqual(a["alignment"], "offset")
        self.assertEqual(a["walk"]["off_ms"] - a["sl"]["off_ms"], 6)

    def test_attribution(self):
        v, f, k = fake_pair()
        self.assertEqual(attribution(v, f, k, 23), 22)
        self.assertNotEqual(f.command_seen, f.packet[3:6])
        for bad in (
            replace(f, gate_step=8),
            replace(f, rx_step=15),
            replace(f, command_seen=v.command_seen),
            replace(f, prefix="z"),
            replace(f, target=(0.0,) * 9),
            replace(f, packet=v.packet),
            replace(f, phase=1),
            replace(f, until_step=20),
        ):
            with self.assertRaises(ValueError):
                attribution(v, bad, k, 23)
        with self.assertRaises(ValueError):
            attribution(v, f, k, 22)
        with self.assertRaises(ValueError):
            attribution(v, f, dict(k, source="other"), 30)

    def test_pair_limit_and_missing(self):
        v = dict(at42=0, off_vx=-100.0, vx_step=2, vx_mid=0, vx_fd_err=1)
        f = dict(v, at42=1, off_vx=-96.0)
        for offset, expected in [(4, 0), (4.1, 1), (-4.1, -1)]:
            r = compare(v, dict(f, off_vx=-100 + offset), dict(vx=1), aligned=True, changed=True)
            self.assertEqual(r["resolved_off_vx"], expected)
            self.assertIsNone(r["delta_tap_mx"])
        r = compare(v, f, dict(vx=1), aligned=False, changed=True)
        self.assertIsNone(r["resolved_off_vx"])
        self.assertEqual(r["at42"], 1)
        self.assertEqual(r["eligible"], 0)
        self.assertIsNone(r["joint_exit"])

    def test_wire_observer(self):
        p = (3.0, 10.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.044, 0.0, 0.0, 0.0, 0.0)
        e = dict(
            id=10,
            event="grip",
            epoch=1,
            step=5,
            tick=1,
            sim_time=0.01,
            mono_ns=5,
            dx=0,
            dy=0,
            dz=0,
            dur=0,
            grip=0.044,
        )
        kw = dict(exit_code=0, terminal="simulation_end", completed=True, stop=False)

        def check(q, ns, **edits):
            ledger([(p, dict(send_ns=1, end_ns=3))], [(q, ns)], [e], 0, **(kw | edits))

        check(p, 2)
        for args in [
            dict(stop=True),
            dict(terminal="eof_missing"),
            dict(completed=False),
            dict(exit_code=2),
        ]:
            with self.assertRaises(ValueError):
                check(p, 2, **args)
        with self.assertRaises(ValueError):
            check(p[:7] + (0.0,) * 5, 2)
        with self.assertRaises(ValueError):
            check(p, 4)
