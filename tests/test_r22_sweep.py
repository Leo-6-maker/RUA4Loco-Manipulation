"""Bounds on a continuous arc, without a ROS or MuJoCo dependency."""

import math

import pytest

from rua.harness.sweep import Segment, closing_budget, invariant_gap, sweep, tube


def test_one_unknown_reaction_term_is_not_a_zero():
    a = Segment(0.01, (0.5, 0.01))
    assert sweep((0.1, 1.0), (a,)) == pytest.approx(0.0006)
    assert sweep((0.1, 1.0), (a, Segment(None, (1.0, 1.0)))) is None
    assert closing_budget(0.001, 0.0001, 0.00005, 0, 0, None) is None
    assert closing_budget(0.001, 0.0001, 0.00005, 0.00002, 0, 0.00083) <= 1e-18
    assert closing_budget(0.001, 0.0001, 0.00005, 0.00002, 0, 0.00085) < 0


def test_circle_radius_survives_whole_turn_and_sparse_endpoints():
    # The endpoints coincide; the intermediate half turn can move 2r.
    actual = (0.0, 0.0, 0.0)
    centre, r = tube(actual, 0.02, (0.3, 0.2))
    assert centre == actual and r >= 0.52
    for i in range(721):
        t = i * math.pi / 180
        point = (
            0.3 * math.cos(t) + 0.2 * math.cos(2 * t),
            0.3 * math.sin(t) + 0.2 * math.sin(2 * t),
            0.02,
        )
        assert math.dist(actual, point) <= r
    assert invariant_gap((centre, r), ((2.0, 0.0, 0.0), 0.25), 0.001, 0.000001) == pytest.approx(
        1.228999
    )
    assert sweep((0.5,), (Segment(1.0, (math.tau,)),)) >= 1.0


def test_exact_common_rigid_cancellation_and_unbounded_rail():
    a = tube((0.0, 0.0, 0.0), 0.1, ())
    b = tube((1.0, 0.0, 0.0), 0.1, ())
    assert invariant_gap(a, b, 0.0, 0.0) == pytest.approx(0.8)
    assert tube((0.0, 0.0, 0.0), 0.1, (None,)) is None
    assert invariant_gap(a, None, 0.0, 0.0) is None


@pytest.mark.parametrize("x", [float("inf"), float("nan"), -1.0, True])
def test_invalid_uncertainty(x):
    with pytest.raises(ValueError):
        closing_budget(0.5, 0.01, x, 0, 0, 0.001)
    with pytest.raises(ValueError):
        sweep((0.1,), (Segment(0.005, (x,)),))
    with pytest.raises(ValueError):
        invariant_gap(((0, 0, 0), 0.2), ((0, 0, 0), 0.1), 0, x)


def test_only_a_fully_bounded_time_history_counts():
    assert sweep((0.25, 1.0), (Segment(0.01, (0.8, None)),)) is None
    assert sweep((), (Segment(None, ()),)) == 0
    assert sweep((0.25, 1.0), ()) is None
    with pytest.raises(ValueError):
        sweep((0.1,), (Segment(0.005, (1.0, 1.0)),))
