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


def test_preserve_task_and_terminal_reject(monkeypatch):
    monkeypatch.syspath_prepend(str(root.parent.resolve()))
    from first_terminal import terminal

    original = "endEffector { muPosition 10.0 muOrientation 5.0 }\nfinalEndEffector { muPosition 10.0 muOrientation 5.0 }"
    assert terminal(original, 1) == original.replace("10.0", "20.0", 1)
    assert terminal(original, 2) == original.replace("10.0", "20.0")
    for bad in (0, 4, 8):
        with pytest.raises(ValueError):
            terminal(original, bad)
    with pytest.raises(ValueError):
        terminal(original + "\n" + original, 2)


def test_q1b_clock_and_cold_limits(monkeypatch):
    monkeypatch.syspath_prepend(str(root.parent.resolve()))
    from first_path import check_clock
    from first_score import pairs

    check_clock(np.array([10.182, 10.202]))
    for times in [[10.182, 10.204], [1, 1], [1, 0.999]]:
        with pytest.raises(ValueError):
            check_clock(np.array(times))

    def point(n):
        return dict(tcp=np.array([n, 0, 0]), imu=np.zeros(3), base=np.zeros(3), arm=np.zeros(6))

    assert [v["passed"] for v in pairs({"a": point(0), "b": point(0.015), "c": point(0.0201)})] == [
        True,
        False,
        True,
    ]


def test_sat_misses_and_hits(monkeypatch):
    monkeypatch.syspath_prepend(str(root.parent.resolve()))
    from first_evidence import separating_axis

    def dist(z):
        return separating_axis(
            np.array([0, 0, z]),
            np.eye(3),
            np.array([0.011, 0.002, 0.01]),
            np.zeros(3),
            np.array([0.09, 0.09, 0.01]),
        )

    assert dist(0.026) == pytest.approx(0.006)
    assert dist(0.015) == pytest.approx(-0.005)


def test_reject_unapproved_stage_and_replayed_slot(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(root.parent.resolve()))
    import run_first as runner

    monkeypatch.setattr(runner, "SLOTS", tmp_path)
    runner.eligible("Q0", {})
    (tmp_path / "Q0").mkdir()
    for stage in ["Q0", "L1", "L2", "L345", "Q2"]:
        with pytest.raises(ValueError):
            runner.eligible(stage, {})


def test_target_slew_and_singularity():
    v = np.zeros(112)
    v[11:20] = v[23:32] = np.eye(3).flatten()
    servo = math["Servo"]()

    def step():
        return servo.step(v, np.array([0, 0, 0.01]), np.eye(3), 0.005, 1)

    with pytest.raises(ValueError):
        step()
    v[35:71] = np.eye(6).flatten()
    q, _ = step()
    assert 0 < q[2] <= 3 * 0.005**2
    with pytest.raises(ValueError):
        servo.step(v, np.array([0, 0, 0.025]), np.eye(3), 0.005, 1)
