"""CPU regressions covering the actual R37 adapter and its separate estimands."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from research.r37 import choice, probes, retreat
from research.r37.design import matrix, request_for
from research.r37.provider import Placement
from research.r37.records import digest
from research.r37.terminal import capture, prefix_terminal


def test_intervention_transitions_and_safety_fences():
    evidence = probes.exercise()
    assert evidence["gate"]["votes"]["4199"] == "allowed"
    assert evidence["receipts"]["wire"] == [1, 2]
    for rule in ("stall", "budget"):
        assert len(evidence["wait"][rule]["wait_ticks"]) == 18


def test_static_matrix_without_sensor_draws():
    assert [digest(matrix(s)) for s in ("D", "V")] == [
        "0556d18f312f7a735131805a062bdc268504d7060035bcee0aa63fb125129dab",
        "880b32f7022b9506a46f521171e567e0d966c2080330e40fab6c0d8a26ee34e3",
    ]
    cell = matrix("D")[0]
    with pytest.raises(ValueError):
        request_for(dict(cell, arm="C3"))
    p = Placement(request_for(cell), cell["rule"])
    p.rule = "original"
    with pytest.raises(ValueError):
        p.identity()


def test_extra_motion_requires_real_confirmation_and_current_view():
    x = choice.Now(8.0, 14.0, 1.0, True, True, True, 6, 0)
    i = choice.Estimate(31.0, 4.0, 18.0, 120.0, 90.0, 90.0, -18.0, -38.0, -13.0)
    for k in ("stall", "budget"):

        def sel(a, b=i, *, rule=k):
            return choice.select(rule, a, b, 4, True)

        assert sel(x) == "RELEASE"
        assert sel(replace(x, consecutive=5)) == "WAIT"
        assert sel(replace(x, consecutive=5, wait_age=18)) == "KEEP"
        for arg in (
            dict(usable=False),
            dict(dual_proxy=False),
            dict(support_proxy=False),
            dict(xy=16),
            dict(progress=None),
            dict(z=15.001),
        ):
            assert sel(replace(x, **arg)) == "KEEP"
    assert choice.select("budget", x, None, 4, True) == "KEEP"
    assert choice.select("stall", x, None, 4, True) == "RELEASE"
    assert choice.select("budget", x, replace(i, lower=1), 4, True) == "KEEP"


def test_geometric_exit_cannot_be_earned_by_waiting_or_grip_open_alone():
    n = 21000
    s = np.zeros((n, 64), dtype=float)
    s[:, 18:27] = np.eye(3).ravel()
    s[:, 15:18] = [0.425, 0.9, 0.625]
    s[:, 49:52] = [0.425, 0.9, 0.52]
    f = dict(observed=n, clean_end=True, at42=True, safe=True, last_open_ms=200, last_chain=True)
    up = [dict(event="submit", dz=0.1, tick=30, dur=0.6)]
    assert not retreat.evaluate(s, up, f)["measured_exit42"]
    s[:160, 17] = 0.535
    assert not retreat.evaluate(s, [], f)["measured_exit42"]
    assert retreat.evaluate(s, up, f)["delivered_exit42"]
    s[-2, 59] = 1
    assert not retreat.evaluate(s, up, f)["measured_exit42"]
    s[-2, 59] = 0
    assert not retreat.evaluate(s, up, dict(f, safe=False))["measured_exit42"]
    assert (
        retreat.evaluate(s[:-1], up, dict(f, observed=n - 1, safe=None))["measured_exit42"] is None
    )
    s[:500, 17] = 0.535
    assert not retreat.evaluate(s, up, f)["measured_exit42"]


def test_native_alarm_is_not_final_eof():
    r = [0.0] * 52
    r[:7] = 0.0, 2.0, 2.0, 10.0, 2.0, 1.0, 0.0
    r[29] = 1.0
    alarm = capture("t", "s", 1000, r, 11, 12)
    assert alarm.epoch == 1 and alarm.step == 1000
    for i, v in ((0, 1), (2, 2.1), (3, 15), (5, 1.5), (6, -1), (29, 0), (31, 1)):
        z = r.copy()
        z[i] = v
        with pytest.raises(ValueError):
            capture("t", "s", 1000, z, 11, 12)
    s = SimpleNamespace(
        task_id="t", session_id="s", terminal_ns=100, terminal_cause="FrameError", rows=[]
    )
    record = dict(
        binding=dict(origin_step=1000, task_id="t", session_id="s"),
        online=dict(
            task_id="t", status="unknown", effect_verified=None, reason="eof_pending_evidence"
        ),
    )
    with pytest.raises(ValueError):
        prefix_terminal(s, record, 1000)
