"""Analytic solids. A negative axis bound alone is not an intersection."""

import numpy as np
import pytest


@pytest.fixture
def g(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import r7_sites

    return r7_sites


@pytest.mark.parametrize(("kind", "sep"), [(2, 0.11), (3, 0.11), (5, 0.11), (6, 0.11)])
def test_separated(g, kind, sep):
    p = np.array([[0.23, 0, 0]])
    rot = np.eye(3)[None]
    args = p, rot, np.array([0.02, 0.01, 0.05]), kind, np.zeros(3), np.full(3, 0.1)
    gap = g.projection(*args)
    upper, _ = g.closest(*args)
    hit, _ = g.evidence(*args, gap)
    assert not hit[0] and gap[0] == pytest.approx(sep) and upper[0] == pytest.approx(sep)


@pytest.mark.parametrize("kind", [2, 3, 5, 6])
def test_inside(g, kind):
    args = (
        np.array([[0.11, 0, 0]]),
        np.eye(3)[None],
        np.array([0.02, 0.01, 0.05]),
        kind,
        np.zeros(3),
        np.full(3, 0.1),
    )
    gap = g.projection(*args)
    hit, witness = g.evidence(*args, gap)
    assert hit[0] and gap[0] < 0
    if kind in (3, 5):
        assert witness["interior_m"] > 0


def test_near_corner_cylinder(g):
    args = (
        np.array([[0.119, 0.119, 0]]),
        np.eye(3)[None],
        np.array([0.02, 0.08, 0]),
        5,
        np.zeros(3),
        np.full(3, 0.1),
    )
    gap = g.projection(*args)
    hit, witness = g.evidence(*args, gap)
    assert gap[0] < 0 and not hit[0] and witness is None
    assert g.closest(*args)[0][0] == pytest.approx(0.019 * np.sqrt(2) - 0.02)


def test_crossing_cannot_bridge_holes(g):
    assert g.intervals([0, 1, 1, 1, 0, 1], np.array([0, 0.01, 0.02, 0.06, 0.07, 0.08])) == [
        (1, 2),
        (3, 3),
        (5, 5),
    ]


def test_r4_pitch_does_not_rotate_station(g):
    _, station, pitch, objects = next(g.layouts(g.read(g.SITE_SPEC)))
    assert pitch == 0.25
    assert np.allclose(station, [0.30, 0.01, 0.53])
    assert np.allclose(objects[0][1], [0.362, 0.01, 0.50])


def test_tilted_cylinder_bound(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r7_clearance import cylinder_bound

    half = np.full(3, 0.1)
    size = np.array([0.02, 0.08, 0])
    for mat in (np.eye(3), np.roll(np.eye(3), 1, axis=0)):
        low, high = cylinder_bound(np.array([0.119, 0.119, 0.119]), mat, size, np.zeros(3), half)
        assert low == pytest.approx(0.019 * np.sqrt(2) - 0.02)
        assert high == pytest.approx(low)
