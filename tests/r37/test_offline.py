"""Regression guards on measurement clocks and the published evidence only."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from research.r37 import contact, synopsis, visibility
from research.r37.records import REPORT, rows


def test_oriented_boxes_tangent_separate_and_cross():
    # A thin box rotated by 45 degrees. Two overlapping coordinate
    # projections do not imply a genuine box intersection.
    h = np.array([1.0, 1.0, 1.0])
    extent = np.array([1.0, 0.05, 0.05])
    a = np.pi / 8
    quat = np.array(
        [[1, 0, 0, 0], [1, 0, 0, 0], [np.cos(a), 0, 0, np.sin(a)], [np.cos(a), 0, 0, np.sin(a)]]
    )
    corners = np.array([[2.0, 0, 0], [2.0001, 0, 0], [1.4, -1.4, 0], [1.4, 1.4, 0]])
    assert contact.overlap(corners, contact.rotations(quat), extent, h).tolist() == [
        True,
        False,
        False,
        True,
    ]
    with pytest.raises(ValueError, match="cube rotation"):
        contact.rotations(quat * 0.5)


def test_tip_and_side_gap_differ():
    g = SimpleNamespace(
        capsules={6: (np.array([-4.0, 0, 0]), np.array([4.0, 0, 0]), 0.25)}, site=np.zeros(3)
    )
    origin = np.array([[0, 1.2, 0], [-6.0, 0, 0], [6.0, 0, 0]])
    gaps, tips = contact.capsule(g, origin, np.repeat(np.eye(3)[None], 3, axis=0), np.ones(3))
    assert gaps == pytest.approx([-50.0, 750.0, 750.0], abs=1e-6)
    assert tips.tolist() == [False, True, False]


def test_no_future_no_reused_camera_source():
    g = SimpleNamespace(capsules={6: (np.zeros(3), np.array([1.0, 0, 0]), 0.5)}, site=np.zeros(3))
    f = {}
    for t in range(8):
        frame = np.zeros(52)
        frame[14] = frame[48] = 1
        frame[30] = [3.0, 3.0, 2.0, 2.0, 2.0, 3.0, 3.0, 11.0][t]
        f[t] = frame
    src = {t: min(t, 4) for t in f}
    r = visibility.preview(g, np.ones(3), f, src, 6)
    assert r["oldest_source"] == 0 and r["votes5"] == 2 and r["trailing5_mm"] == 500
    src[6] = 7
    with pytest.raises(ValueError, match="future"):
        visibility.preview(g, np.ones(3), f, src, 6)


def test_public_measurement_integrity():
    synopsis.run(REPORT, None)
    evidence = rows(REPORT / "ledger.csv")
    assert len(evidence) == 128
    (stop,) = [x for x in evidence if x["category"] == "safety"]
    assert (stop["stage"], stop["order"], stop["at42"]) == ("V", "17", "0")
    assert all(
        x["at42"] == "NA" and x["primary_credit"] == "0" for x in evidence if x["started"] == "0"
    )
    assert all(x["alternative_outcome"] == "NA" for x in rows(REPORT / "diagnostics/tapes.csv"))


def test_first_pick_visible_prefix_repeated_active_and_epoch():
    from research.r37.approach import stream

    views = {}
    for t, (held, z, epoch) in enumerate(
        [(4, 0.55, 1), (5, 0.549, 1), (5, 0.548, 1), (6, 0.548, 1), (7, 0.547, 2)]
    ):
        view = [0.0] * 52
        view[10] = z
        view[5] = epoch
        view[6] = held
        views[t] = view
    # ID 7 proposed on a repeated activity, never counts as confirmation of 6.
    a = list(stream(views, [(i, 5 + i, -12.0) for i in range(len(views))]))
    assert [z["one"] for z in a] == [False, True, False, True, False]
    assert [z["two"] for z in a] == [False, False, False, True, False]
    assert not any(z["three"] for z in a)


def test_historical_first_difference_controls():
    from research.r37.historical_check import run
    from research.r37.plate34 import plot

    run(REPORT / "historical")
    readings = rows(REPORT / "forks34/turns.csv")
    assert len(readings) == 32
    for b, h in zip(readings[::2], readings[1::2], strict=True):
        assert b["name"][:-2] == h["name"][:-2]
        assert b["action"] != h["action"]
        assert b["seen_xy_mm"] == h["seen_xy_mm"]
        assert b["prior_endpoint_mm"] == h["prior_endpoint_mm"]
        if b["action"] == "enter_release":
            assert int(b["prior_binds"]) == 5 and float(b["residual_mm"]) > 7
        else:
            assert int(b["prior_binds"]) < 5 and float(b["residual_mm"]) > 7
    assert plot(REPORT / "forks34") == (REPORT / "forks34/results.svg").read_bytes()


def test_historical_deadline_is_not_a_claim_or_a_refusal_label():
    from research.r37.historical_check import measure

    r = next(
        z
        for z in rows(REPORT / "historical/ledger.csv")
        if z["name"].endswith("infeasible_b_s0_B1")
    )
    assert r["claim_tick"] == "NA" and r["legacy_refusal"] == "1"
    assert measure(r) == (1, 0)
    assert measure(dict(r, full_window="0")) == (None, None)
    assert measure(dict(r, violation="1", full_window="0")) == (0, 0)
    assert measure(dict(r, bad_speed="1")) == (0, 0)
