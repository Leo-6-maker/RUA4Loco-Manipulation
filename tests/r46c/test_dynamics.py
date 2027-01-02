import unittest

from research.r46c.anchors import first_carry, interval
from research.r46c.archives import strata_first
from research.r46c.dynamics import local
from research.r46c.edge import geometry


class Anchors(unittest.TestCase):
    def test_first_proposal_including_withdrawal(self):
        def p(t, op, reason):
            return dict(
                proposal=dict(tick=t, packet=[op], reason=reason),
                tick=t,
                packet=[op],
                state="withdrawn",
            )

        stream = [
            p(2, 5, "walk"),
            p(3, 0, "pd|walk:carry_a_to_b=execute_walk"),
            p(4, 5, "walk"),
            p(5, 5, "walk"),
        ]
        self.assertEqual(first_carry(stream), (3, stream[2]))
        self.assertEqual(first_carry(stream[:1]), (None, None))

    def test_overwrite_order(self):
        # At d=2304 the old command has already been copied.
        for at, ambiguous, same in [(5750, 1, 0), (5755, 1, 0), (5760, 0, 1), (5765, 0, 0)]:
            v = interval([dict(step=5750, dur=0.28), dict(step=at, event="walk")], 0, 2304)
            self.assertEqual((v["cut_before"], v["same_infer"]), (ambiguous, same))

    def test_missing_stratum(self):
        with self.assertRaises(ValueError):
            strata_first([])

    def test_local_rotation(self):
        r = [0.0] * 64
        r[18:27] = [0, -1, 0, 1, 0, 0, 0, 0, 1]
        r[50] = 0.1
        self.assertEqual(local(r, r), (0.1, 0.0, 0.0))

    def test_classify_at_first_floor(self):
        rows = [[0.0] * 64 for _ in range(246)]
        rows[10][61] = 1
        rows[100][61] = 2
        rows[101][50] = 0.8
        self.assertEqual(geometry(rows)["floor_region"], "A_side")
        rows[100][50] = 0.3
        self.assertEqual(geometry(rows)["floor_region"], "gap")
        rows[100][61] = 0
        self.assertNotIn("floor_region", geometry(rows))
