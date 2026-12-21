"""Counterexamples for offline evidence and frozen-output comparisons."""

import json
import math
from copy import deepcopy
from pathlib import Path

import pytest

from rua.evaluation.rr import (
    admissible,
    check_request,
    coverage,
    delta,
    equivalent,
    first_change,
    geometry,
    pose,
    validate_windows,
)

CFG = json.loads((Path(__file__).parents[2] / "configs/experiments/E003-R4.json").read_text())
T = CFG["tolerance"]
R = [0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 1.0]
A = [0.0, 0.0, 0.5, 0.0, 0.0, 0.6, 0.8]
P = [0.001, *R[1:]]
GRID = [[1.0, 1.05, 1.1, 1.15]]


def window():
    return dict(t=GRID[0].copy(), p=[R.copy() for _ in range(4)], u=[[0.0] * 12 for _ in range(4)])


@pytest.mark.parametrize(
    "m,pos,rot",
    [
        (R, False, False),
        (P, True, False),
        (A, False, True),
        ([0.001, *A[1:]], True, True),
        ([*R[:3], 0.0, 0.0, 0.0, -1.0], False, False),
    ],
)
def test_first_binding(m, pos, rot):
    w = window()
    w["p"][0] = m
    d = delta(R, m)
    assert (d["m"] > 0) == pos and (d["rad"] > 0) == rot
    for source in [m, R]:
        w["p"][0] = source
        g = geometry(R, m, [w], 1, 1.15, T)
        assert g["equal"] == equivalent(delta(R, source), T)


@pytest.mark.parametrize("bad", [0, 1e-12, 2, float("nan"), float("inf")])
def test_invalid_pose(bad):
    with pytest.raises(ValueError):
        pose([*R[:-1], bad])


def context():
    return dict(
        frame="world",
        tcp="gripper_center",
        order="xyzw",
        clock="controller_s",
        target_clock="controller_s",
        owner="WBC",
        next_owner="WBC",
        generation=4,
        next_generation=4,
        support="feet",
        next_support="feet",
        mode="WBC",
        ready=True,
        cancelled=False,
        sequence=5,
        cancel_sequence=3,
        endpoint_hold=True,
        until=4,
        samples=[0, 1, 2],
        poses=[R, R, R],
        interpolation="linear_shortest_slerp",
        velocity=[0.0] * 6,
        **{"from": 0},
    )


@pytest.mark.parametrize(
    "bad",
    [
        dict(poses=[R, R, P]),
        dict(poses=[P, R, [2 * R[0] - P[0], *R[1:]]]),
        dict(velocity=[1.0] * 6),
        dict(until=1),
        dict(samples=[]),
        dict(samples=[0, 2, 2]),
        dict(samples=[0, 2, 1]),
        dict(samples=[0, 1]),
        dict(target_clock="wall"),
        dict(tcp="palm"),
        dict(frame="base"),
        dict(order="wxyz"),
        dict(cancelled=True),
        dict(cancel_sequence=5),
        dict(next_owner="manual"),
        dict(next_generation=5),
        dict(next_support="flight"),
        dict(endpoint_hold=False),
        dict(ready=False),
        dict(interpolation="cubic"),
    ],
)
def test_invalid_handoff(bad):
    c = context()
    assert admissible(c, R, 0, 2) == "PASS"
    with pytest.raises(ValueError):
        admissible(c | bad, R, 0, 2)


@pytest.mark.parametrize(
    "bad",
    [
        "second",
        "interior",
        "rotation",
        "velocity",
        "deadline",
        "delete",
        "duplicate",
        "reverse",
        "skip",
        "extra",
        "input",
    ],
)
def test_mutant_window(bad):
    w = window()
    if bad in ("second", "interior", "rotation", "velocity"):
        w["p"][1 if bad == "second" else 2] = {
            "rotation": A,
            "velocity": [0.4 * T["position_m"], *R[1:]],
        }.get(bad, P)
        if bad == "velocity":
            # Sub-tolerance peak but a rapid reversal.
            w["p"][1] = [-0.9 * T["position_m"], *R[1:]]
        assert not geometry(R, R, [w], 1, 1.15, T)["equal"]
        return
    if bad == "deadline":
        w["t"][-1] += 0.1
    elif bad == "delete":
        for a in w.values():
            a.pop(0)
    elif bad == "duplicate":
        w["t"][1] = w["t"][0]
    elif bad == "reverse":
        w["t"].reverse()
    elif bad == "extra":
        w["velocity"] = 1.0
    elif bad == "input":
        w["u"][2][1] = 0.01
    with pytest.raises(ValueError):
        validate_windows([] if bad == "skip" else [w], GRID)


def test_no_swallowed_or_extended_request():
    n = dict(
        states=[dict(deadline=None, enabled=True, mode="marker", base=False, goal=False)] * 2,
        interpolation="linear_shortest_slerp",
        request=None,
    )
    with pytest.raises(ValueError):
        check_request(dict(ticks=[], r=R), n, n, "RR-keep", GRID)
    s = dict(source=False, started=False, bound=None, deadline=3.0, event="tick", virtual=2.0)
    old = dict(states=[s])
    y = deepcopy(old)
    y["states"][0]["deadline"] = 4.0
    assert first_change(old, y)["field"] == "deadline"
    assert coverage([(1, 1.25), (1.5, 2)], 1, 2) == dict(fraction=0.75, largest_gap_s=0.25)
    assert math.isclose(delta(A, [*A[:3], *[-v for v in A[3:]]])["rad"], 0)
