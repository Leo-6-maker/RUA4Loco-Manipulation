"""The scripted agent may request a check but has no release, actuator or stop API."""

from dataclasses import replace

import pytest

from rua.harness.physical_handoff import Observation, Release, advise

R = Release(
    "trial", "cancel", True, True, True, True, hold_confirmed=True, settled=True, settled_at=2
)
X = Observation("trial", 2.01, (0.3, 0.0, 0.501), True)


def check(r=R, x=X, **extra):
    params = dict(
        now=2.02,
        max_age=0.05,
        deadline=2.1,
        frame="world",
        value_m=(0.3, 0.0, 0.503),
        reach_m=0.005,
    )
    return advise(r, x, **(params | extra))


@pytest.mark.parametrize(
    "change,answer",
    [
        (dict(reason="protection", old_stream_closed=False), "PROTECTED"),
        (dict(hold_confirmed=False), "STOP_UNCONFIRMED"),
        (dict(no_control_error=False), "BLOCKED"),
        (dict(runtime_idle=False), "DRAIN_PENDING"),
        (dict(old_stream_closed=None), "DRAIN_PENDING"),
        (dict(generation="other"), "NO_AUTHORITY"),
        (dict(exclusive=False), "NO_AUTHORITY"),
        (dict(settled=False), "WAIT_SETTLED"),
        (dict(settled_at=float("nan")), "WAIT_SETTLED"),
        (dict(settled_at=2.01), "REOBSERVE"),
    ],
)
def test_separate_facts(change, answer):
    v = check(replace(R, **change))
    assert v.disposition == answer and v.step_m is None


@pytest.mark.parametrize("obs", [dict(supported=False), dict(at=2.03), dict(at=float("nan"))])
def test_reobserve(obs):
    assert check(x=replace(X, **obs)).disposition == "REOBSERVE"


def test_world_identity_and_relative():
    assert check(now=2.08).disposition == "REOBSERVE"
    assert check(now=2.1).disposition == "EXPIRED"
    assert check(frame="joint").disposition == "INVALID"
    assert check(value_m=(1, 2, float("inf"))).disposition == "INVALID"
    assert check().disposition == "CHECK_PROVIDER"
    target = (0.3, 0, 0.554)
    z = check(value_m=target)
    assert z.goal_m == target and z.step_m is None and z.disposition == "REPLAN"
    d = check(value_m=(0.0, 0.0, 0.003), frame="relative_world")
    assert d.goal_m == pytest.approx((0.3, 0, 0.504))


def test_normal_session_requires_positive_evidence():
    r = replace(R, reason="normal", completed=True, settled=False, settled_at=None)
    assert check(r).disposition == "RELEASE_REQUIRED"
    r = replace(r, continuity_allowed=True)
    assert check(r).disposition == "MODE_CHANGED"
    assert check(replace(r, hold_confirmed=False)).disposition == "CHECK_PROVIDER"
