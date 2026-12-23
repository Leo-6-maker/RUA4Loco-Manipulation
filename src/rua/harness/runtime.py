"""Single-command execution. Native safety, cancellation and budgets are unconditional."""

from collections.abc import Callable
from dataclasses import asdict
from math import isfinite

from pydantic import ValidationError

from rua.backends.base import Backend
from rua.core.types import (
    Command,
    ExecutionEvent,
    HarnessConfig,
    SkillRequest,
    SkillResult,
    SkillStatus,
)
from rua.core.types import FailureCode as F
from rua.harness.checks import monitor, precondition, verify
from rua.harness.evidence import execute_evidenced
from rua.harness.finger import execute as execute_finger
from rua.harness.handoff import dispatch, prepare
from rua.skills.registry import REGISTRY, Target

RETRYABLE = {F.GRASP_FAILED, F.OBJECT_SLIPPED, F.TARGET_MOVED, F.BASE_MISALIGNED, F.EFFECT_MISSING}
EPS = 1e-9


class Runtime:
    prepare_handoff = staticmethod(prepare)
    dispatch_handoff = staticmethod(dispatch)
    execute_evidenced = staticmethod(execute_evidenced)
    execute_finger = staticmethod(execute_finger)

    def __init__(self, backend: Backend, config: HarnessConfig, *, skill_timeout_s: float = 0.5):
        self.skill_timeout_s = skill_timeout_s
        self.backend = backend
        self.config = config
        self.events: list[ExecutionEvent] = []
        self.results: list[SkillResult] = []
        self.deadline = backend.observe().timestamp + config.max_sim_s
        self.retries = 0
        self.replans = 0

    def log(self, kind: str, **data) -> None:
        self.events.append(ExecutionEvent(self.backend.observe().timestamp, kind, data))

    def execute(
        self, req: SkillRequest, *, cancel: Callable[[], bool] | None = None
    ) -> SkillResult:
        initial = self.backend.observe()
        start = initial.timestamp
        caps = self.backend.capabilities
        cfg = self.config
        accepted = completed = False
        cancel_sent = False

        def cancel_once():
            nonlocal cancel_sent
            if not cancel_sent:
                cancel_sent = True
                self.backend.cancel()

        verified = None
        self.log("request", **asdict(req))

        def finish(error: F | None = None) -> SkillResult:
            if accepted and not completed:
                cancel_once()
            end = self.backend.observe()
            if error:
                status = SkillStatus.FAILED if accepted else SkillStatus.REJECTED
            else:
                status = SkillStatus.VERIFIED if verified else SkillStatus.COMPLETED
            result = SkillResult(
                req.request_id,
                status,
                accepted,
                completed,
                verified,
                error,
                end.timestamp - start,
                {"before": asdict(initial), "after": asdict(end)},
                error in RETRYABLE,
            )
            self.results.append(result)
            self.log("result", **asdict(result))
            return result

        if initial.robot.safety_stop:
            return finish(F.SAFETY_STOP)
        if len(self.results) >= cfg.max_calls or start + caps.dt > self.deadline + EPS:
            return finish(F.BUDGET)
        if (
            not isinstance(req.request_id, str)
            or not req.request_id.strip()
            or not isinstance(req.skill_name, str)
            or not isinstance(req.arguments, dict)
            or type(req.timeout_s) not in (float, int)
            or not isfinite(req.timeout_s)
            or req.timeout_s <= 0
        ):
            return finish(F.INVALID_ARGUMENT)
        spec = REGISTRY.get(req.skill_name)
        if not spec:
            return finish(F.UNKNOWN_SKILL)
        if req.skill_name not in caps.skills:
            return finish(F.UNSUPPORTED)
        try:
            args = spec.schema.model_validate(req.arguments)
        except ValidationError:
            return finish(F.INVALID_ARGUMENT)
        if isinstance(args, Target) and args.object_id not in initial.objects:
            return finish(F.TARGET_NOT_FOUND)
        cmd = Command(req, spec.goal(initial, args))
        if cfg.precondition_check and (error := precondition(cmd, initial, caps)):
            return finish(error)
        if cancel and cancel():
            return finish(F.CANCELLED)
        try:
            if error := self.backend.start(cmd):
                return finish(error)
            accepted = True
            self.log(
                "accepted", request_id=req.request_id, goal=asdict(cmd.goal) if cmd.goal else None
            )
            while True:
                now = self.backend.observe().timestamp
                if now + caps.dt > self.deadline + EPS:
                    return finish(F.BUDGET)
                if now + caps.dt > start + req.timeout_s + EPS:
                    return finish(F.TIMEOUT)
                if cancel and cancel():
                    return finish(F.CANCELLED)
                step = self.backend.step()
                after = self.backend.observe()
                completed = step.completed
                if after.robot.safety_stop:
                    return finish(F.SAFETY_STOP)
                if step.failure:
                    return finish(step.failure)
                if not isfinite(after.timestamp) or after.timestamp <= now:
                    return finish(F.BACKEND_ERROR)
                if after.timestamp > self.deadline + EPS:
                    return finish(F.BUDGET)
                if after.timestamp > start + req.timeout_s + EPS:
                    return finish(F.TIMEOUT)
                if completed:
                    self.log("completed", request_id=req.request_id)
                    if cfg.outcome_verification:
                        error = verify(cmd, after)
                        verified = error is None
                        return finish(error)
                    return finish()
                if cfg.execution_monitor and (error := monitor(cmd, after)):
                    return finish(error)
        except (RuntimeError, OSError):
            cancel_once()
            return finish(F.BACKEND_ERROR)

    def call(self, skill: str, arguments: dict) -> SkillResult:
        return self.execute(
            SkillRequest(
                f"call-{len(self.results) + 1:03d}", skill, arguments, self.skill_timeout_s
            )
        )

    def run_skill(self, name: str, arguments: dict) -> SkillResult:
        result = self.call(name, arguments)
        while (
            result.retryable
            and self.config.local_recovery
            and self.retries < self.config.max_retries
            and len(self.results) < self.config.max_calls
        ):
            repair = {
                F.TARGET_MOVED: ["observe"],
                F.BASE_MISALIGNED: ["reach"],
                F.GRASP_FAILED: ["reach"],
                F.OBJECT_SLIPPED: ["observe", "reach", "grasp"],
            }.get(result.failure_code, ["observe"])
            if name in ("lift", "place") and result.failure_code == F.GRASP_FAILED:
                repair = ["reach", "grasp"]
            if "object_id" not in arguments and any(action != "observe" for action in repair):
                return result
            if len(self.results) + len(repair) + 1 > self.config.max_calls:
                self.log("budget_exhausted", limit="max_calls", pending=name)
                return result
            self.retries += 1
            self.log("recovery", cause=result.failure_code, actions=repair, retry=name)
            for action in repair:
                result = self.call(
                    action, {} if action == "observe" else {"object_id": arguments["object_id"]}
                )
                if not result.ok:
                    return result
            result = self.call(name, arguments)
        return result
