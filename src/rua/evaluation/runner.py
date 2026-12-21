from dataclasses import asdict, dataclass
from math import dist
from time import perf_counter

from rua.agents.scripted import run_plan
from rua.backends.mock import Fault, MockBackend, Truth
from rua.core.types import EpisodeResult, ExecutionEvent, HarnessConfig
from rua.harness.runtime import Runtime
from rua.tasks import TASKS, Task


@dataclass
class Episode:
    result: EpisodeResult
    events: list[ExecutionEvent]
    backend: str
    dt: float


def evaluate(task: Task, truth: Truth) -> bool:
    """Independent E0 score. No skill status or agent decision is an input."""
    if task.goal == "reach":
        return dist(truth.ee.xyz, truth.cube.xyz) <= 0.015
    if task.goal == "lift":
        return truth.attached and truth.cube.z >= 0.105
    if task.goal == "place":
        return not truth.attached and dist(truth.cube.xyz, truth.destination.xyz) <= 0.015
    raise ValueError(task.goal)


def run_episode(task_name: str, seed: int, fault: Fault, config: HarnessConfig) -> Episode:
    task = TASKS[task_name]
    backend = MockBackend(mobile=task.mobile, fault=fault)
    try:
        started = perf_counter()
        observation = backend.reset(seed)
        runtime = Runtime(backend, config)
        runtime.log("reset", seed=seed, initial=asdict(observation))
        reported = run_plan(task, runtime)
        truth = backend.ground_truth()
        success = evaluate(task, truth)
        failures = [r.failure_code for r in runtime.results if r.failure_code]
        reason = (
            "plan_completed"
            if reported
            else (
                "episode_budget"
                if any(e.kind == "budget_exhausted" for e in runtime.events)
                else failures[-1].value
            )
        )
        if reported and not success:
            runtime.log("false_success", reason="final_predicate_failed")
        runtime.log("evaluation", truth=asdict(truth), task_success=success, reported=reported)
        result = EpisodeResult(
            success,
            reported,
            int(reported and not success),
            len(runtime.results),
            runtime.retries,
            runtime.replans,
            backend.observe().timestamp - observation.timestamp,
            perf_counter() - started,
            failures,
            reason,
        )
        return Episode(result, runtime.events, backend.identity, backend.capabilities.dt)
    finally:
        backend.shutdown()
