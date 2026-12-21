from rua.harness.runtime import Runtime
from rua.tasks import Task


def run_plan(task: Task, runtime: Runtime) -> bool:
    """Escalation restarts the scripted plan from observe, within a shared call cap."""
    cfg = runtime.config
    while True:
        for name in task.plan:
            if len(runtime.results) >= cfg.max_calls:
                runtime.log("budget_exhausted", limit="max_calls")
                return False
            args = {} if name in ("observe", "retract") else {"object_id": "red_cube"}
            result = runtime.run_skill(name, args)
            if result.ok:
                continue
            feedback = {"status": result.status}
            if cfg.structured_feedback:
                feedback.update(
                    code=result.failure_code,
                    evidence=result.evidence,
                    retryable=result.retryable,
                    remaining_calls=cfg.max_calls - len(runtime.results),
                )
            runtime.log("escalation", **feedback)
            if (
                not result.retryable
                or runtime.replans >= cfg.max_replans
                or len(runtime.results) >= cfg.max_calls
            ):
                return False
            runtime.replans += 1
            runtime.log("replan", number=runtime.replans)
            break
        else:
            return True
