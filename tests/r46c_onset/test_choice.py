import math
from types import SimpleNamespace as NS
from unittest import TestCase

from research.r46c_onset.choice import Opportunity


def frame(t):
    row = [0.0] * 52
    row[0], row[4], row[5], row[8], row[28], row[45] = t, 2, 2, 0.435, 15, 100
    return NS(
        tick=t,
        protected=False,
        gap=0,
        row=row,
        arrival_ns=t + 1,
        visible_ns=t + 2,
        source_visible_ns=t - 1,
        source_tick=t - 3,
        vision_age_ms=30.0,
    )


def action():
    a = Opportunity()
    a.offer(NS(tick=10, reason="walk:carry_a_to_b=execute_walk", packet=[0.0] * 12), [], 5)
    p = NS(
        tick=11,
        reason="walk",
        epoch=2,
        cid=101,
        packet=[5, 101, 2, -0.14, 0.02, 0.2, 0.28, 0.0, 0.0, 0.0, 0.0, 0.0],
    )
    return a, p, [frame(i) for i in range(6, 12)]


class Selection(TestCase):
    def test_reach_same_first_opportunity(self):
        for x, choice in ((0.435, "F"), (0.434999, "V")):
            a, p, v = action()
            for r in v:
                r.row[8] = x
                for j in (30, 31, 32, 36, 37, 44):
                    r.row[j] = math.nan
            d = a.offer(p, v, 13)
            self.assertEqual(d.action("S1"), d.action(choice))
            self.assertEqual(d.f, d.v[:3] + (d.v[3] * 0.75, d.v[4] * 0.75) + d.v[5:])
            self.assertEqual(a.offer(p, v, 13), None)

    def test_spent_even_when_not_written(self):
        for reason in (
            "gap",
            "future",
            "turn",
            "missing",
            "stale",
            "expired",
            "invalid",
            "unknown_x",
            "other_epoch",
            "protected",
        ):
            a, p, v = action()
            if reason == "gap":
                v[-2].gap = 1
            elif reason == "future":
                v[-1].visible_ns = 14
            elif reason == "turn":
                p.packet[3:5] = [0.0, 0.0]
            elif reason == "missing":
                v.pop(0)
            elif reason == "stale":
                v[1].vision_age_ms = 91
            elif reason == "expired":
                v[-1].source_visible_ns = None
            elif reason == "invalid":
                p.packet[8] = 1
            elif reason == "unknown_x":
                v[-1].row[8] = math.nan
            elif reason == "other_epoch":
                v[-1].row[5] = 1
            else:
                v[-1].protected = True
            decision = a.offer(p, v, 13)
            self.assertIsNone(decision.action("S1"), reason)
            _, q, w = action()
            self.assertIsNone(a.offer(q, w, 13), reason)

    def test_no_corridor_entry(self):
        a, p, v = action()
        p.reason = "walk:return_to_table_a=execute_walk"
        self.assertIsNone(a.offer(p, v, 13))
