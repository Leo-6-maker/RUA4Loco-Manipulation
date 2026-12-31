"""Task-level tools for a single authorized RUA conversation, outside the control loop."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from secrets import token_hex
from threading import Lock, Thread

from rua.agents.mobile_feedback import feedback
from rua.harness.mobile import MobileRequest, MobileTask, TaskResult


@dataclass(frozen=True)
class Assignment:
    """Private host identity for a single attempt. Never publish it in tool output."""

    request: MobileRequest
    attempt_id: str = field(default_factory=lambda: token_hex(16), init=False)


@dataclass(frozen=True)
class Settlement:
    """Trusted host output after reconciliation, caller receipt and independent grading."""

    assignment: Assignment
    receipt: TaskResult
    at42: bool | None
    measured_exit42: bool | None
    full_acceptance: bool | None
    integrity_fault: bool


@dataclass(frozen=True)
class Prepared:
    """Preparing is side-effect free. Only run_and_settle may activate the assigned host."""

    assignment: Assignment
    task: MobileTask
    run_and_settle: Callable[[], Settlement]


def _unknown(reason):
    return dict(status="unknown", reason=reason, complete=False)


_REASONS = {
    "unrecoverable_time_infeasible_b": "recovery_budget",
    "unrecoverable_floor_drop": "suspected_drop",
    "unrecoverable_midgap_floor_drop": "suspected_drop",
    "unrecoverable_drop_off_table": "suspected_drop",
    "unrecoverable_verify_exhausted": "verification_exhausted",
    "inadmissible_claim_or_chain": "claim_or_receipt",
    "eof_pending_evidence": "missing_evidence",
    "missed_deadline": "missed_deadline",
    "stance_gated_hold": "control_released",
}


def _terminal(assignment, current, evidence):
    """Never promote a live snapshot, an XR ACK or a model statement to completion."""
    if type(current) is not TaskResult or current.task_id != assignment.request.task_id:
        return _unknown("binding_mismatch")
    if current.status == "safety":
        return dict(status="safety", reason="protection", complete=False)
    if (
        not isinstance(evidence, Settlement)
        or evidence.assignment != assignment
        or evidence.receipt != current
        or evidence.integrity_fault is not False
    ):
        return _unknown("unsettled")
    flags = (evidence.at42, evidence.measured_exit42, evidence.full_acceptance)
    if any(v is not None and type(v) is not bool for v in flags):
        return _unknown("invalid_evidence")
    status = current.status
    if status == "verified":
        if (
            not current.verified
            or not evidence.receipt.verified
            or type(current.claim_tick) is not int
            or not 0 <= current.claim_tick <= 4200
            or current.reason != "delivery"
            or evidence.at42 is not True
            or evidence.full_acceptance is not True
        ):
            return _unknown("unsettled")
    elif status not in ("failed", "refused", "cancelled", "unknown"):
        return _unknown("unsettled")
    elif current.effect_verified is True or evidence.full_acceptance is True:
        return _unknown("inconsistent_evidence")
    return dict(
        status=status,
        reason=_REASONS.get(current.reason, status),
        at42=evidence.at42,
        measured_exit42=evidence.measured_exit42,
        full_acceptance=evidence.full_acceptance,
        complete=status == "verified" and evidence.measured_exit42 is True,
    )


_TOOLS = {
    "rua_capabilities": ("Read this session's approved goals and simulation limits.", ()),
    "rua_deliver": (
        "Queue ONE approved goal. Ask if ambiguous. Admission does not prove delivery.",
        ("session", "goal_id"),
    ),
    "rua_status": (
        "Read progress and evidence. Only complete=true confirms delivery, exit and acceptance.",
        ("session",),
    ),
    "rua_cancel": (
        "Request cancellation. Check status for the outcome. This is not an emergency stop.",
        ("session",),
    ),
}


class MobileTools:
    """One host grant, one selected goal, at most one launch across both tool surfaces."""

    def __init__(
        self,
        goals: Mapping[str, MobileRequest],
        prepare: Callable[[Assignment], Prepared],
        *,
        mode: str,
        allow_submit: bool = False,
    ):
        self._goals = dict(goals)
        if mode not in ("demo", "simulation") or not self._goals:
            raise ValueError("explicit mode and approved goals required")
        for name, req in self._goals.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name) or type(req) is not MobileRequest:
                raise ValueError("invalid named goal")
        if len({req.task_id for req in self._goals.values()}) != len(self._goals):
            raise ValueError("distinct task identities required")
        self._mode = mode
        self._granted = allow_submit is True
        self._prepare = prepare
        self._session = token_hex(12)
        self._lock = Lock()
        self._goal = None
        self._worker = None
        self._task = None
        self._final = None
        self._cancelled = False
        self._closed = False

    def mcp_tools(self):
        fields = {
            "session": {"type": "string", "description": "From rua_capabilities"},
            "goal_id": {"type": "string", "enum": list(self._goals)},
        }
        return [
            dict(
                name=name,
                description=description,
                inputSchema=dict(
                    type="object",
                    properties={k: fields[k] for k in keys},
                    required=list(keys),
                    additionalProperties=False,
                ),
            )
            for name, (description, keys) in _TOOLS.items()
        ]

    def chat_tools(self):
        return [
            dict(
                type="function",
                function=dict(
                    name=t["name"],
                    description=t["description"],
                    parameters=t["inputSchema"],
                    strict=True,
                ),
            )
            for t in self.mcp_tools()
        ]

    def _capabilities(self):
        return dict(
            status="capabilities",
            mode=self._mode,
            session=self._session,
            can_submit=self._granted and not self._closed and self._goal is None,
            selected=self._goal,
            goals=[
                dict(
                    goal_id=name,
                    object_id=r.object_id,
                    station=r.station,
                    world_xy_m=list(r.goal_xy),
                    deadline_sim_s=r.deadline_s,
                )
                for name, r in self._goals.items()
            ],
        )

    def call(self, name: str, arguments: dict) -> dict:
        if type(name) is not str or name not in _TOOLS or type(arguments) is not dict:
            return dict(status="error", reason="invalid_call")
        if set(arguments) != set(_TOOLS[name][1]) or any(
            type(v) is not str for v in arguments.values()
        ):
            return dict(status="error", reason="invalid_arguments")
        with self._lock:
            if name == "rua_capabilities":
                return self._capabilities()
            if arguments["session"] != self._session:
                return dict(status="error", reason="foreign_session")
            if name == "rua_deliver":
                return self._submit(arguments["goal_id"])
            if name == "rua_cancel":
                self._request_cancel()
            return self._snapshot()

    def _submit(self, goal):
        if not self._granted or self._closed or goal not in self._goals:
            return dict(status="error", reason="not_granted")
        if self._goal is not None:
            if self._goal != goal:
                return dict(status="error", reason="goal_conflict")
            return dict(self._snapshot(), duplicate=True)
        self._goal = goal
        self._worker = Thread(target=self._execute, args=(self._goals[goal],), daemon=False)
        try:
            self._worker.start()
        except RuntimeError:
            self._worker = None
            self._final = _unknown("launch_error")
        return self._snapshot()

    def _execute(self, request):
        try:
            assignment = Assignment(request)
            prepared = self._prepare(assignment)
            task = prepared.task
            with self._lock:
                if self._cancelled:
                    self._final = dict(status="cancelled", reason="before_start", complete=False)
                    return
                if (
                    prepared.assignment != assignment
                    or type(task) is not MobileTask
                    or task.request != request
                    or task.query() != TaskResult(request.task_id, "ready", "")
                    or task.cancel_requested
                ):
                    self._final = _unknown("binding_mismatch")
                    return
                self._task = task
            evidence = prepared.run_and_settle()
            if task.request != request:
                outcome = _unknown("binding_mismatch")
            else:
                outcome = _terminal(assignment, task.query(), evidence)
        except Exception:
            # An exception may follow a real send. Never retry or relay private host details.
            outcome = _unknown("host_error")
        with self._lock:
            if self._final is None:
                self._final = outcome

    def _request_cancel(self):
        if self._cancelled or self._final is not None or self._goal is None:
            return
        if self._task is None:
            self._cancelled = True
            return
        try:
            self._cancelled = self._task.cancel()
        except Exception:
            self._final = _unknown("cancel_error")

    def _snapshot(self):
        view = self._raw_snapshot()
        return dict(view, feedback=feedback(view))

    def _raw_snapshot(self):
        view = dict(mode=self._mode, goal_id=self._goal, cancel_requested=self._cancelled)
        if self._task is not None and self._task.query().status == "safety":
            return dict(view, status="safety", complete=False)
        if self._final is not None:
            return dict(view, **self._final)
        if self._goal is None:
            status = "closed" if self._closed else "ready"
        elif self._cancelled:
            status = "cancel_requested"
        elif self._task is None:
            status = "queued"
        elif self._task.query().status in ("ready", "running"):
            status = "running"
        else:
            status = "settling"
        return dict(view, status=status, complete=False)

    def snapshot(self):
        """Trusted UI read. No model output or task ID is needed."""
        with self._lock:
            return self._snapshot()

    def renew_after_cancel(self, goal_id, *, task_id, prepare):
        """Host-only renewal, after confirmed retirement. Never starts the replacement."""
        with self._lock:
            view = self._raw_snapshot()
            if (
                self._closed
                or not self._cancelled
                or self._final is None
                or view["status"] != "cancelled"
                or view.get("reason") not in ("before_start", "control_released")
                or view.get("at42") is True
                or self._worker.is_alive()
                or goal_id == self._goal
                or goal_id not in self._goals
                or task_id in {r.task_id for r in self._goals.values()}
            ):
                raise ValueError("no confirmed cancellation or invalid replacement")
            request = replace(self._goals[goal_id], task_id=task_id)
            fresh = MobileTools({goal_id: request}, prepare, mode=self._mode, allow_submit=True)
            self._closed = True
            return fresh

    def close(self):
        """Retire this grant. The existing host remains responsible for safe termination."""
        with self._lock:
            self._closed = True
            self._request_cancel()

    def wait(self, timeout=None):
        """Host-side join, never executed on a model call or a control thread."""
        with self._lock:
            worker = self._worker
        if worker:
            worker.join(timeout)
        return self.snapshot()
