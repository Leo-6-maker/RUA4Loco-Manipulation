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
from rua.harness.checks import (
    MANIPULATION_SKILLS,
    check_freshness,
    check_gait_settled,
    diagnose_mobile_fault,
    monitor,
    precondition,
    verify,
)
from rua.harness.evidence import execute_evidenced
from rua.harness.finger import execute as execute_finger
from rua.harness.handoff import dispatch, prepare
from rua.skills.registry import REGISTRY, Target

RETRYABLE = {
    F.GRASP_FAILED,
    F.OBJECT_SLIPPED,
    F.TARGET_MOVED,
    F.BASE_MISALIGNED,
    F.EFFECT_MISSING,
    F.STALE_OBSERVATION,
    F.GAIT_UNSETTLED,
}
EPS = 1e-9


class Runtime:
    @staticmethod
    def mobile(request, session, policy):
        """Bind a single public mobile task to an exclusive System0 session."""
        from rua.harness.mobile import MobileTask

        return MobileTask(request, session, policy)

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
        last_capture = initial.obs_timestamp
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
            is_retryable = error in RETRYABLE
            if (
                error == F.TARGET_UNREACHABLE
                and cfg.base_reposition
                and req.skill_name not in ("move_base", "approach_object")
                and "approach_object" in caps.skills
                and "object_id" in req.arguments
            ):
                obj = end.objects.get(req.arguments["object_id"])
                if obj is not None and abs(obj.pose.x - 0.35) <= caps.base_limit_m:
                    is_retryable = True
            result = SkillResult(
                req.request_id,
                status,
                accepted,
                completed,
                verified,
                error,
                end.timestamp - start,
                {"before": asdict(initial), "after": asdict(end)},
                is_retryable,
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
        if cfg.fault_diagnosis and cfg.max_obs_age_s is not None:
            if error := check_freshness(initial, cfg.max_obs_age_s):
                return finish(error)
        if (
            cfg.fault_diagnosis
            and cfg.require_gait_settle
            and req.skill_name in MANIPULATION_SKILLS
        ):
            if error := check_gait_settled(initial, cfg.min_settled_steps):
                return finish(error)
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
            deferred_monitor_err: F | None = None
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
                if cfg.fault_diagnosis and cfg.max_obs_age_s is not None:
                    if error := check_freshness(after, cfg.max_obs_age_s):
                        return finish(error)
                    if last_capture is not None and (
                        after.obs_timestamp is None or after.obs_timestamp <= last_capture
                    ):
                        return finish(F.STALE_OBSERVATION)
                    last_capture = after.obs_timestamp
                if after.timestamp > self.deadline + EPS:
                    return finish(F.BUDGET)
                if after.timestamp > start + req.timeout_s + EPS:
                    return finish(F.TIMEOUT)
                if completed:
                    self.log("completed", request_id=req.request_id)
                    if cfg.outcome_verification:
                        error = verify(cmd, after)
                        if (
                            error is not None
                            and cfg.fault_diagnosis
                            and "object_id" in req.arguments
                        ):
                            diag = diagnose_mobile_fault(after, req.arguments["object_id"])
                            if diag == F.UNRECOVERABLE_FAULT:
                                verified = False
                                return finish(F.UNRECOVERABLE_FAULT)
                        verified = error is None
                        return finish(error)
                    return finish(deferred_monitor_err if cfg.outcome_verification else None)
                if cfg.execution_monitor and (error := monitor(cmd, after)):
                    if cfg.active_cancel:
                        return finish(error)
                    deferred_monitor_err = deferred_monitor_err or error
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
            code = result.failure_code
            if code == F.UNRECOVERABLE_FAULT:
                return result
            if code in (F.STALE_OBSERVATION, F.GAIT_UNSETTLED):
                repair = ["observe"]
            elif code == F.TARGET_UNREACHABLE:
                if (
                    self.config.base_reposition
                    and "object_id" in arguments
                    and "approach_object" in self.backend.capabilities.skills
                ):
                    repair = ["approach_object"]
                    self.replans += 1
                else:
                    return result
            elif code == F.BASE_MISALIGNED:
                if (
                    self.config.base_reposition
                    and name == "reach"
                    and "object_id" in arguments
                    and "approach_object" in self.backend.capabilities.skills
                ):
                    repair = ["approach_object"]
                    self.replans += 1
                elif self.config.arm_replan:
                    repair = ["reach"]
                else:
                    return result
            elif not self.config.arm_replan and code in (F.TARGET_MOVED, F.OBJECT_SLIPPED):
                return result
            else:
                repair = {
                    F.TARGET_MOVED: ["observe"],
                    F.GRASP_FAILED: ["reach"],
                    F.OBJECT_SLIPPED: ["observe", "reach", "grasp"],
                }.get(code, ["observe"])
                if name in ("lift", "place") and code == F.GRASP_FAILED:
                    repair = ["reach", "grasp"]
            if "object_id" not in arguments and any(action != "observe" for action in repair):
                return result
            if len(self.results) + len(repair) + 1 > self.config.max_calls:
                self.log("budget_exhausted", limit="max_calls", pending=name)
                return result
            self.retries += 1
            self.log("recovery", cause=code, actions=repair, retry=name)
            for action in repair:
                result = self.call(
                    action, {} if action == "observe" else {"object_id": arguments["object_id"]}
                )
                if not (result.verified if self.config.outcome_verification else result.ok):
                    return result
            result = self.call(name, arguments)
        return result
