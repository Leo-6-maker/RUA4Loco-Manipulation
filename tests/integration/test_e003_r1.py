"""Counterexamples for native evidence. No ROS or external assets required."""

from types import SimpleNamespace

import numpy as np
import pytest

from rua.evaluation.r1 import (
    channel,
    counts,
    errors,
    layout,
    motion_metrics,
    movement,
    sources,
    stopped,
    support,
)
from rua.evaluation.r1_request import match, path_at, request, validates


def test_arm_only_does_not_verify_base():
    rows = np.zeros((2, 32))
    rows[1, 4] = 4
    assert not channel(counts(rows), True)
    rows[1, 5] = 2
    assert channel(counts(rows), True)
    rows[1, 6] = 1
    assert not channel(counts(rows), True)


def window(name, stamp=10):
    ts = [stamp + i * 0.05 for i in range(41)]
    origin = [0, 0, 0, 0, 0, 0, 1]
    return [ts, [path_at(request(name), origin, t - 10) for t in ts]]


def test_reverse_requires_fresh_specific_window():
    fwd = window("C2")
    rev = window("E2")
    for w, prior in ((fwd, 9), (rev, 11)):
        assert not match([(1, "target_window", w), (2, "policy_window", w)], request("E2"), prior)[
            1
        ]
    assert validates(rev, request("E2"), 10, rev[1][0])
    rev[1][15][0] += 0.001
    assert not validates(rev, request("E2"), 10, rev[1][0])


def test_duplicates_cannot_mask_a_missing_match():
    w = window("E2")
    ts, ms, bad = match(
        [
            (1, "target_window", w),
            (2, "policy_window", w),
            (3, "target_window", window("E2", 10.1)),
            (4, "policy_window", w),
        ],
        request("E2"),
        9,
    )
    assert len(ms) == 1 and len(ts) == 2 and bad == [4]


def test_endpoint_hold_is_not_coverage():
    w = window("E2")
    assert [support(w, t) for t in (9, 10, 12, 13, None)] == [
        "before",
        "in_window",
        "in_window",
        "after",
        "missing",
    ]


def sample(x):
    p = [x, 0, 0, 0, 0, 0, 1]
    return dict(
        ee=p[:3],
        tcp=p,
        base=p,
        mount=p,
        imu=p,
        wall=x,
        q=[0] * 25,
        desired_pose=[0, 0, 0, 0, 0, 0, 1],
        controller_ee=p,
    )


def test_pre_activation_progress_cannot_qualify():
    fs = [sample(x) for x in (0, 0.009, 0.010)]
    assert motion_metrics(fs, 0, "mount", 1)["projected_mm"] > 4
    assert motion_metrics(fs[1:], 0, "mount", 1)["projected_mm"] < 4


def test_tail_can_hide_early_application():
    r = np.zeros((10, 32))
    r[3:, 5] = 1
    assert stopped(r[5:]) and not stopped(r)


def test_displacement_and_static_identity():
    f = [sample(x) for x in (0, 0.030, 0)]
    v = movement(f)
    assert v["net_mm"] == 0 and v["peak_mm"] == 30 and v["path_mm"] == 60
    assert v["residual_mm"] == 0
    assert errors(f)["closure_mm2"] == pytest.approx(0, abs=1e-8)


def test_legacy_requires_exact_model():
    m = SimpleNamespace(
        model=SimpleNamespace(nq=25, nu=18), digest="id", mapping=list(range(18)), drives=[]
    )
    s = dict(model="id", joints=m.mapping, actuator_order=[])
    assert layout(s, m) == 32
    for change in ({"layout": "unknown"}, {"nu": 19}, {"nq": 27}, {"model": "other"}):
        with pytest.raises(ValueError):
            layout({**s, **change}, m)
    m.model.nq = 27
    with pytest.raises(ValueError):
        layout(s, m)


def test_filename_collision(tmp_path):
    p = [tmp_path / k / "native.py" for k in ("evaluation", "studio")]
    for i, f in enumerate(p):
        f.parent.mkdir()
        f.write_text(str(i))
    assert len(set(sources(tmp_path, p).values())) == 2
