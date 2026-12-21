"""Evidence-scoped execution capabilities. All times are backend simulation seconds."""

from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
from typing import Literal, Protocol


class Capability(StrEnum):
    CANCEL = "cancel_reference"
    JOINTS = "hold_joints"
    WORLD = "maintain_world_pose"
    TASK = "maintain_task_state"
    RESUME = "resume"


Verdict = Literal["verified", "failed", "unknown"]


@dataclass(frozen=True)
class Scope:
    robot: str
    effectors: tuple[str, ...]
    frame: str
    support: str
    load: str
    version: str
    tolerance: tuple[tuple[str, float], ...]
    phase: str


@dataclass(frozen=True)
class Evidence:
    capability: Capability
    scope: Scope
    start_s: float
    until_s: float
    verdict: Verdict
    records: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class Receipt:
    epoch: str
    request: str
    received: bool | None = None
    consumed: bool | None = None
    mode_changed: bool | None = None
    physical: bool | None = None
    can_resume: bool | None = None


class Adapter(Protocol):
    def evidence(self) -> tuple[Evidence, ...]: ...
    def result(self, epoch: str, request: str) -> Receipt | None: ...


def assess(adapter: Adapter, what: Capability, scope: Scope, at_s: float) -> Verdict:
    if not all(
        (
            scope.robot,
            scope.effectors,
            *scope.effectors,
            scope.frame,
            scope.support,
            scope.load,
            scope.version,
            scope.phase,
        )
    ) or not isfinite(at_s):
        return "unknown"
    if not scope.tolerance or not all(k and isfinite(v) and v >= 0 for k, v in scope.tolerance):
        return "unknown"
    rows = [
        e
        for e in adapter.evidence()
        if e.scope == scope
        and e.capability == what
        and e.records
        and all(e.records)
        and isfinite(e.start_s)
        and isfinite(e.until_s)
        and e.start_s <= at_s < e.until_s
    ]
    return rows[0].verdict if len(rows) == 1 else "unknown"


def outcome(adapter: Adapter, epoch: str, request: str) -> Receipt:
    receipt = adapter.result(epoch, request)
    if receipt and (receipt.epoch, receipt.request) == (epoch, request):
        return receipt
    return Receipt(epoch, request)
