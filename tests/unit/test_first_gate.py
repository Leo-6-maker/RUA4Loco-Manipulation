"""Replay clock and support counterexamples without a simulator or ROS."""

import json
import runpy
from pathlib import Path

import numpy as np
import pytest

root = Path("scripts/native")
math = runpy.run_path(str(root / "first_math.py"))


def test_getup_precedes_loss_of_support():
    # bc033325: the previous delay fires only after the root has travelled 412 mm.
    clock = np.array([0.102, 0.12, 0.124, 0.15, 0.6, 0.75, 0.76])
    spec = json.loads(Path("configs/experiments/SYS0_R5.json").read_text())
    ready = clock[clock >= spec["B"]["settle_before_getup_s"]][0]
    assert ready <= 0.15


def test_reject_lying_entry_even_if_imu_in_range():
    check = math["admit"]
    with pytest.raises(ValueError):
        check(0.76, 1, 0.303, -0.396, -0.748)
    with pytest.raises(ValueError):
        check(0.124, 1, 0.303, -0.396, -0.748)
    check(0.124, 15, 0.998, 0.018, 0.007)


def test_motion_clocks_and_compensation():
    v = np.zeros(112)
    v[0:2] = [1, 1]
    v[34] = 0.31
    for field in (0, 1):
        for bad in (0.8, 1.001):
            p = v.copy()
            p[field] = bad
            with pytest.raises(ValueError):
                math["fresh"](1, 1, p)
    v[11:20] = v[23:32] = np.eye(3).flatten()
    v[35:71] = np.eye(6).flatten()
    v[8:11] = [1, 0, 0]
    calc = math["correction"]
    assert not calc(v, [1, 0, 0], np.eye(3))[0].any()
    v[20] = 0.002
    v[8] += 0.002
    assert calc(v, [1, 0, 0], np.eye(3))[0][0] < -0.0019
    np.testing.assert_allclose(
        [math["profile"](t) for t in (0, 1.25, 2.5, 4)], [0, 0.005, 0.01, 0.01]
    )
