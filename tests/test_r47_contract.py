"""Synthetic R47 interface examples only. No plant, actual policy, model or endpoint."""

from dataclasses import replace
from unittest import TestCase

from research.r47_contract import Estimate, Menu, Route, Selection, View

START = View(880, 877, 1, 3, (0.45, 0.03), 0.62, (0.45, 0.03), 0.60, (0.43, 0.91), 3, 0, 0.4, 0.0)
AFTER = View(2870, 2867, 2, 3, (0.43, 0.0), 0.61, (0.43, 0.12), 0.52, (0.42, 0.02), 0, 4, 0.0, 0.0)


class ContractTest(TestCase):
    def test_two_choices_one_mission(self):
        a = Menu(START, Route.CARRY, Route.PREPARE)
        b = Menu(AFTER, Route.ARM, Route.DOCK)
        self.assertEqual((a.fixed(), b.fixed()), (Route.PREPARE, Route.DOCK))
        self.assertEqual((a.view.remaining_s, b.view.remaining_s), (33.2, 13.3))
        scores = (Estimate(Route.ARM, 0.7, 11.0, 8), Estimate(Route.DOCK, 0.3, 12.5, 8))
        vote = Selection(b, Route.ARM, scores, "synthetic")
        self.assertIs(vote.resolve(b), Route.ARM)
        for new in (replace(AFTER, goal_version=3), replace(AFTER, tick=2871)):
            with self.assertRaises(ValueError):
                vote.resolve(replace(b, view=new))

    def test_fixed_and_no_offer(self):
        b = Menu(AFTER, Route.DOCK, Route.ARM)
        self.assertIs(b.fixed(), Route.DOCK)
        a = Menu(START, Route.CARRY, None)
        self.assertIs(a.fixed(), Route.CARRY)
        vote = Selection(a, Route.PREPARE, (Estimate(Route.CARRY, None, None, 0),), "invalid")
        with self.assertRaises(ValueError):
            vote.resolve(a)

    def test_unknowns_are_not_failure_labels(self):
        m = Menu(START, Route.CARRY, Route.PREPARE)
        scores = (Estimate(Route.CARRY, 0.6, 28, 8), Estimate(Route.PREPARE, None, None, 0))
        vote = Selection(m, Route.CARRY, scores, "unobserved")
        self.assertIs(vote.resolve(m), Route.CARRY)
        with self.assertRaises(ValueError):
            replace(vote, route=Route.PREPARE).resolve(m)
        with self.assertRaises(ValueError):
            replace(vote, estimates=scores[:1]).resolve(m)

    def test_reject_cross_stage_and_fabricated_support(self):
        with self.assertRaises(ValueError):
            Menu(START, Route.CARRY, Route.DOCK)
        with self.assertRaises(ValueError):
            Estimate(Route.PREPARE, 0, None, 0)
