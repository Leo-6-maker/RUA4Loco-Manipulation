from dataclasses import replace

import pytest
from pydantic import ValidationError

from rua.backends.mock import Fault, MockBackend
from rua.core.types import FailureCode as F
from rua.core.types import HarnessConfig, Pose, SkillRequest, SkillStatus, Step
from rua.harness.runtime import Runtime


@pytest.mark.parametrize(
    ("skill", "args", "error"),
    [
        ("fly", {}, F.UNKNOWN_SKILL),
        ("move_base", {"x": "fast"}, F.INVALID_ARGUMENT),
        ("move_base", {"x": float("nan")}, F.INVALID_ARGUMENT),
        ("move_base", {"x": True}, F.INVALID_ARGUMENT),
        ("approach_object", {"object_id": "red_cube", "target_distance": -1}, F.INVALID_ARGUMENT),
        ("lift", {}, F.INVALID_ARGUMENT),
        ("observe", {"override": True}, F.INVALID_ARGUMENT),
        ("reach", {"object_id": "missing"}, F.TARGET_NOT_FOUND),
    ],
)
def test_reject_before_motion(skill, args, error):
    backend = MockBackend()
    runtime = Runtime(backend, HarnessConfig())
    result = runtime.call(skill, args)
    assert result.failure_code == error
    assert result.status == SkillStatus.REJECTED
    assert not result.accepted and not result.execution_completed and result.effect_verified is None
    assert backend.ticks == 0 and backend.pending is None


def test_missing_capability():
    b = MockBackend()
    b.capabilities = replace(b.capabilities, skills=frozenset({"observe"}))
    assert (
        Runtime(b, HarnessConfig()).call("grasp", {"object_id": "red_cube"}).failure_code
        == F.UNSUPPORTED
    )
    assert not b.pending


def test_move_base_and_retract():
    b = MockBackend()
    r = Runtime(b, HarnessConfig())
    assert r.call("move_base", {"x": 0.2}).effect_verified
    assert b.observe().robot.base.x == 0.2
    assert r.call("retract", {}).effect_verified


def test_completion_is_not_verification():
    b = MockBackend(fault=Fault.FIRST)
    r = Runtime(b, HarnessConfig())
    args = {"object_id": "red_cube"}
    assert r.call("reach", args).effect_verified
    bad = r.call("grasp", args)
    assert bad.accepted and bad.execution_completed
    assert bad.effect_verified is False and bad.status == SkillStatus.FAILED
    assert bad.failure_code == F.GRASP_FAILED and bad.retryable
    assert not bad.evidence["after"]["objects"]["red_cube"]["held"]


def test_cancel_mid_command():
    b = MockBackend()
    r = Runtime(b, HarnessConfig())
    result = r.execute(SkillRequest("id", "observe"), cancel=lambda: b.ticks >= 1)
    assert result.failure_code == F.CANCELLED and result.duration_s == 0.05
    assert b.pending is None
    assert r.call("observe", {}).effect_verified


def test_timeout_uses_simulation_ticks():
    b = MockBackend(fault=Fault.TIMEOUT)
    result = Runtime(b, HarnessConfig()).execute(
        SkillRequest("q", "reach", {"object_id": "red_cube"}, 0.13)
    )
    assert result.failure_code == F.TIMEOUT
    assert result.duration_s == pytest.approx(0.10)
    assert result.accepted and not result.execution_completed and b.pending is None


def test_stalled_clock():
    class Stuck(MockBackend):
        def step(self):
            return Step()

    b = Stuck()
    assert Runtime(b, HarnessConfig()).call("observe", {}).failure_code == F.BACKEND_ERROR
    assert b.pending is None


def test_error_interrupts_and_cleans_pending_command():
    class Broken(MockBackend):
        def step(self):
            raise OSError("transport lost")

    b = Broken()
    assert Runtime(b, HarnessConfig()).call("observe", {}).failure_code == F.BACKEND_ERROR
    assert b.pending is None


def test_native_stop_survives_all_ablations():
    b = MockBackend(fault=Fault.STOP)
    cfg = HarnessConfig(
        precondition_check=False,
        execution_monitor=False,
        outcome_verification=False,
        local_recovery=False,
        structured_feedback=False,
    )
    r = Runtime(b, cfg)
    assert r.call("observe", {}).failure_code == F.SAFETY_STOP
    assert r.call("move_base", {"x": 0.2}).failure_code == F.SAFETY_STOP
    assert b.stopped and b.ticks == 2 and b.base.x == 0
    with pytest.raises(ValidationError):
        HarnessConfig(native_safety=False)


def test_pose_constraints():
    with pytest.raises(ValueError):
        Pose(1, xyzw=(0, 0, 0, 0))


def test_reset_and_shutdown():
    b = MockBackend()
    orig = b.reset(8)
    Runtime(b, HarnessConfig()).call("move_base", {"x": 0.4})
    assert b.reset(8) == orig
    b.shutdown()
    assert Runtime(b, HarnessConfig()).call("observe", {}).failure_code == F.BACKEND_ERROR
