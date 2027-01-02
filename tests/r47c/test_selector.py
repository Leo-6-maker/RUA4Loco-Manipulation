"""Synthetic, motion-free tests for the pre-specified R47 D diagnostic."""

from dataclasses import replace
from hashlib import sha256
from unittest import TestCase

from research.r47_contract import Menu, Route, View
from research.r47c.selector import (
    Outcome,
    Pair,
    features,
    fit,
    leave_one_out,
    select,
    structural_coverage,
)

START = View(880, 877, 1, 3, (0.45, 0.03), 0.62, (0.45, 0.03), 0.60, (0.43, 0.91), 3, 0, 0.4, 0.0)
AFTER = View(2870, 2867, 2, 3, (0.43, 0.0), 0.61, (0.43, 0.12), 0.52, (0.42, 0.02), 0, 4, 0.0, 0.0)
GOOD, MISS, UNKNOWN = Outcome(True, True, 10.0), Outcome(False, False), Outcome(None, None)


def start(x=0.45, **changes):
    return Menu(replace(START, tcp_xy_m=(x, 0.03), **changes), Route.CARRY, Route.PREPARE)


def recovery(y, reverse=False):
    routes = (Route.DOCK, Route.ARM) if reverse else (Route.ARM, Route.DOCK)
    return Menu(replace(AFTER, cube_xy_m=(0.43, y)), *routes)


def pair(i, menu, v=MISS, other=GOOD):
    return Pair(str(i), menu, v, other, True, True, True, "synthetic")


TRIO = tuple(pair(i, start(x)) for i, x in enumerate((0.42, 0.45, 0.48)))


def counterexample():
    """Unobserved center contradicts all other points."""
    return [
        pair(i, start(x), GOOD, MISS) if i == 2 else pair(i, start(x))
        for i, x in enumerate((0.43, 0.44, 0.45, 0.46, 0.47))
    ]


def clusters():
    return [
        pair(i, start(x), GOOD, MISS) if i < 3 else pair(i, start(x))
        for i, x in enumerate((0.40, 0.41, 0.42, 0.49, 0.50, 0.51))
    ]


class SelectorTests(TestCase):
    def test_cold_and_singleton_have_no_invented_support(self):
        for menu in (start(), recovery(0.12), recovery(0.12, True)):
            for offer in (menu, replace(menu, alternative=None)):
                vote = select(offer)
                self.assertIs(vote.resolve(offer), offer.baseline)
                self.assertEqual(len(vote.estimates), 1 + int(offer.alternative is not None))
                self.assertTrue(all(e.p_at42 is None and e.support == 0 for e in vote.estimates))
        self.assertEqual(leave_one_out([])["nodes"]["A"]["finding"], "not_run")

    def test_only_visible_fields_and_no_cached_choice(self):
        vote = fit(TRIO)(start())
        self.assertIs(vote.resolve(start()), Route.PREPARE)
        self.assertEqual(features(start()), (0.45, 0.4, 33.2))
        new = start(goal_version=2, retries_left=1, goal_xy_m=(0.6, 0.1))
        with self.assertRaises(ValueError):
            vote.resolve(new)
        self.assertEqual(fit(TRIO)(new).estimates, vote.estimates)
        self.assertIs(select(start()).route, Route.CARRY)
        lateral, gap, seconds = features(recovery(-0.12))
        self.assertEqual((lateral, seconds), (0.12, 13.3))
        self.assertAlmostEqual(gap**2, 0.14**2 + 0.01**2)

    def test_unknown_and_duplicate_sources_never_complete_a_trio(self):
        for unusable in (
            TRIO[0],
            replace(TRIO[-1], other=UNKNOWN),
            replace(TRIO[-1], attributable=False),
            replace(TRIO[-1], action_diff=False),
            pair(5, recovery(0.12)),
        ):
            vote = fit([*TRIO[:2], unusable])(start())
            self.assertEqual(vote.reason, "insufficient_pairs")
            self.assertTrue(all(e.p_at42 is None and e.support == 2 for e in vote.estimates))
        with self.assertRaises(ValueError):
            fit([*TRIO, replace(TRIO[0], other=MISS)])
        with self.assertRaises(ValueError):
            fit([TRIO[0], replace(TRIO[1], evidence_kind="R47-D")])
        with self.assertRaises(ValueError):
            replace(TRIO[0], evidence_kind="historical")
        with self.assertRaises(ValueError):
            replace(TRIO[0], other=Outcome(True, True, 33.21))

    def test_same_baseline_and_shared_neighbors(self):
        b = [pair(i, recovery(y)) for i, y in enumerate((0.10, 0.12, 0.14))]
        self.assertIs(fit(b)(recovery(0.12)).route, Route.DOCK)
        self.assertEqual(fit(b)(recovery(0.12, True)).reason, "insufficient_pairs")
        b = [replace(p, menu=recovery(p.menu.view.cube_xy_m[1], True)) for p in b]
        self.assertIs(fit(b)(recovery(0.12, True)).route, Route.ARM)
        audit = leave_one_out(b)["nodes"]["B"]
        self.assertEqual(audit["comparisons"]["A-V"]["at42"]["ties"], 3)
        self.assertEqual(audit["comparisons"]["other-V"]["at42"]["wins"], 3)
        self.assertEqual(audit["finding"], "one_sided")

    def test_laplace_median_and_budget(self):
        train = [
            pair(i, start(tick=t, vision_tick=t - 3), MISS, Outcome(True, True, d))
            for i, (t, d) in enumerate(((3000, 12), (2700, 13), (2600, 14)))
        ]
        vote = fit(train)(start(tick=2900))
        v, alt = vote.estimates
        self.assertEqual((v.p_at42, v.support, v.seconds_if_delivered), (0.2, 3, None))
        self.assertEqual((alt.p_at42, alt.support, alt.seconds_if_delivered), (0.8, 3, 13))
        self.assertIs(vote.route, Route.PREPARE)
        self.assertEqual(fit(train)(start(tick=2901)).reason, "over_budget")
        train[0] = replace(train[0], other=Outcome(True, True))
        self.assertEqual(fit(train)(start(tick=2900)).reason, "missing_duration")
        self.assertEqual(fit([replace(p, v=GOOD) for p in TRIO])(start()).reason, "no_strict_gain")

    def test_range_including_dropped_constant_and_iqr(self):
        same = [pair(i, start()) for i in range(4)]
        self.assertEqual(fit(same)(start()).reason, "no_scale")
        self.assertEqual(fit([*same, pair(4, start(0.46))])(start()).reason, "undefined_iqr")
        for m in (start(0.41), start(grip_force_n=0.401)):
            self.assertEqual(fit(TRIO)(m).reason, "outside_range")
        self.assertEqual(fit(TRIO)(start(float("nan"))).reason, "invalid_feature")

    def test_equidistant_tie_uses_locked_digest(self):
        points = [pair(i, start(x)) for i, x in enumerate((0.375, 0.5, 0.5, 0.625))]
        last = max((0, 3), key=lambda i: sha256(f"R47-D-v1|{i}".encode()).digest())
        points[last] = replace(points[last], v=GOOD, other=MISS)
        vote = fit(points)(start(0.5))
        self.assertEqual(vote.estimates[1].p_at42, 0.8)
        self.assertEqual(fit(reversed(points))(start(0.5)), vote)

    def test_fold_ignores_suffix_and_holds_source_out_before_scaling(self):
        data = counterexample()
        report = leave_one_out([*data, data[2]])
        self.assertEqual(report["allocated"], 5)
        center = report["rows"][2]
        self.assertEqual(center["estimates"][Route.PREPARE]["p_at42"], 0.8)
        self.assertFalse(center["scores"]["AC"]["at42"])
        self.assertTrue(center["scores"]["V"]["at42"])
        data[2] = replace(data[2], v=MISS, other=GOOD)
        changed = leave_one_out(data)["rows"][2]
        self.assertEqual(center["estimates"], changed["estimates"])
        self.assertEqual(center["reason"], changed["reason"])
        node = report["nodes"]["A"]
        self.assertEqual((node["supported"], node["fallback_unknown"]), (3, 2))
        self.assertEqual(node["comparisons"]["AC-V"]["at42"]["net"], 1)
        self.assertEqual(node["comparisons"]["AC-A"]["at42"]["net"], -2)
        self.assertEqual(node["finding"], "no_gain_over_both")

    def test_gates_count_every_source_and_never_promote_synthetic(self):
        data = clusters()
        node = leave_one_out(data)["nodes"]["A"]
        self.assertEqual(node["finding"], "candidate_for_independent_pilot")
        self.assertFalse(node["recommend_ac"])
        for k in ("AC-V", "AC-A"):
            self.assertEqual(node["comparisons"][k]["at42"]["net"], 2)
        for update, expected in (
            ({"safe": False}, "safety_or_integrity_review"),
            ({"v": UNKNOWN}, "incomplete"),
            ({"other": GOOD, "action_diff": False}, "safety_or_integrity_review"),
            ({"other": GOOD, "v": GOOD, "action_diff": True}, "no_delivery_difference"),
            ({"other": GOOD, "v": GOOD, "action_diff": False}, "no_driver_difference"),
        ):
            edit = (
                [replace(p, **update) for p in data]
                if "action_diff" in update
                else [replace(data[0], **update), *data[1:]]
            )
            audit = leave_one_out(edit)["nodes"]["A"]
            self.assertEqual(audit["allocated"], 6)
            self.assertEqual(audit["finding"], expected)

        no_exit = Outcome(True, False, 10)
        edit = [
            replace(p, v=no_exit) if i < 3 else replace(p, other=no_exit) if i < 5 else p
            for i, p in enumerate(data)
        ]
        audit = leave_one_out(edit)["nodes"]["A"]
        self.assertEqual(audit["comparisons"]["AC-A"]["at42"]["net"], 2)
        self.assertEqual(audit["comparisons"]["AC-A"]["delivered_exit"]["net"], -1)
        self.assertEqual(audit["finding"], "exit_loss")

    def test_structural_coverage_before_labels(self):
        menus = {p.source: p.menu for p in counterexample()}
        menus.update({f"b{i}": recovery(y) for i, y in enumerate((0.10, 0.12, 0.14))})
        self.assertEqual(
            structural_coverage(menus),
            {
                "0": "outside_range",
                "1": "in_range",
                "2": "in_range",
                "3": "in_range",
                "4": "outside_range",
                "b0": "insufficient_pairs",
                "b1": "insufficient_pairs",
                "b2": "insufficient_pairs",
            },
        )
