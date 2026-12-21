from pathlib import Path

import pytest

from rua.backends.mock import Fault
from rua.core.types import FailureCode as F
from rua.core.types import HarnessConfig
from rua.evaluation.experiment import Experiment
from rua.evaluation.runner import run_episode
from rua.tasks import TASKS

SPEC = Experiment.load(Path("configs/experiments/E001.yaml"))


def episode(fault, method="harness", seed=42):
    return run_episode("mobile_pick", seed, fault, SPEC.config(method))


@pytest.mark.parametrize("name", TASKS)
def test_no_fault_tasks(name):
    run = run_episode(name, 42, Fault.NONE, HarnessConfig())
    assert run.result.task_success and run.result.agent_reported_success
    assert run.result.skill_calls == len(TASKS[name].plan)
    assert not run.result.retries and not run.result.failure_codes
    assert run.events[-1].kind == "evaluation"
    if name == "pick_place":
        truth = run.events[-1].data["truth"]
        assert not truth["attached"] and truth["cube"] == truth["destination"]


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        (Fault.UNREACHABLE, F.TARGET_UNREACHABLE),
        (Fault.ERROR, F.BACKEND_ERROR),
        (Fault.STOP, F.SAFETY_STOP),
        (Fault.TIMEOUT, F.TIMEOUT),
    ],
)
def test_terminal_cases(fault, code):
    run = episode(fault)
    assert run.result.failure_codes == [code]
    assert not run.result.task_success and not run.result.agent_reported_success
    assert run.result.retries == 0
    assert run.events[-2].kind == "escalation"
    assert run.events[-2].data["code"] == code


@pytest.mark.parametrize(
    ("fault", "code", "recovery"),
    [
        (Fault.FIRST, F.GRASP_FAILED, ["reach"]),
        (Fault.MOVED, F.TARGET_MOVED, ["observe"]),
        (Fault.SLIP, F.OBJECT_SLIPPED, ["observe", "reach", "grasp"]),
    ],
)
def test_recoverable_cases(fault, code, recovery):
    run = episode(fault)
    assert run.result.failure_codes == [code]
    assert run.result.task_success and run.result.retries == 1
    assert [e.data["actions"] for e in run.events if e.kind == "recovery"] == [recovery]
    if fault == Fault.SLIP:
        prior = [e.data for e in run.events if e.kind == "result"]
        assert (
            prior[3]["effect_verified"]
            and prior[3]["evidence"]["after"]["objects"]["red_cube"]["held"]
        )
        assert not prior[4]["execution_completed"]


def test_persistent_stops_within_budgets():
    result = episode(Fault.PERSISTENT).result
    assert not result.task_success
    assert (result.retries, result.replans) == (2, 1)
    assert result.skill_calls == 12 and result.simulation_s < 5.0
    assert result.failure_codes == [F.GRASP_FAILED] * 4


def test_small_budgets_cannot_turn_repair_into_success():
    for count in (1, 4, 5, 6):
        result = run_episode("mobile_pick", 7, Fault.FIRST, HarnessConfig(max_calls=count)).result
        assert not result.task_success and not result.agent_reported_success
        assert result.skill_calls <= count
    result = run_episode("reach", 7, Fault.NONE, HarnessConfig(max_sim_s=0.23)).result
    assert result.simulation_s <= 0.23 and result.failure_codes == [F.BUDGET]


def test_baseline_false_success():
    run = episode(Fault.FIRST, "baseline")
    assert run.result.agent_reported_success and not run.result.task_success
    assert run.result.false_success_events == 1 and run.result.retries == 0
    assert len([e for e in run.events if e.kind == "false_success"]) == 1
    assert all(e.data["effect_verified"] is None for e in run.events if e.kind == "result")


def test_replay():
    a = episode(Fault.SLIP)
    b = episode(Fault.SLIP)
    assert a.events == b.events
    assert a.events[0].data["initial"] != episode(Fault.SLIP, seed=8).events[0].data["initial"]


def test_separate_monitor_and_verifier():
    run = run_episode("mobile_pick", 17, Fault.MOVED, HarnessConfig(execution_monitor=False))
    fail = next(e.data for e in run.events if e.kind == "result" and e.data["failure_code"])
    assert fail["execution_completed"] and fail["effect_verified"] is False
    assert run.result.task_success
