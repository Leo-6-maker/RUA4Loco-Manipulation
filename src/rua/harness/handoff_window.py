"""Fail-closed, local handoff checks. No transport or authority generation."""

import math
from dataclasses import dataclass
from threading import Lock

from .continuous import barrier


@dataclass(frozen=True)
class Scope:
    boot: str
    mode: str
    clock: str
    version: str


@dataclass(frozen=True)
class Evidence:
    scope: Scope
    at: int
    expires: int


def common(scope, facts, now):
    """Intersection at submission only. Use conservative same-clock ns bounds."""
    if not all((scope.boot, scope.mode, scope.clock, scope.version)):
        return None
    if type(now) is not int or not {"owner", "reset", "ee", "obs", "preflight"} <= facts.keys():
        return None
    if any(
        not isinstance(e, Evidence)
        or e.scope != scope
        or type(e.at) is not int
        or type(e.expires) is not int
        or e.at < 0
        for e in facts.values()
    ):
        return None
    start = max(e.at for e in facts.values())
    end = min(e.expires for e in facts.values())
    return (start, end) if start <= now < end else None


@dataclass(frozen=True)
class Snapshot:
    scope: Scope
    packet: bytes
    since: int
    deadline: int

    def accept(self, returned, current, now, *, alive, stopped):
        return (
            alive is True
            and stopped is False
            and self.scope == current
            and self == returned
            and type(self.packet) is bytes
            and bool(self.packet)
            and type(now) is int
            and self.since <= now < self.deadline
        )


class Requests:
    """One owner session. A local lock linearizes submit against revocation."""

    def __init__(self, scope):
        self.scope = scope
        self._seen = {}
        self._closed = False
        self._lock = Lock()

    def revoke(self):
        with self._lock:
            self._closed = True

    def submit(self, key, payload, inspect, clock, send):
        with self._lock:
            if not key or not payload or type(payload) is not bytes:
                return "REJECT"
            if key in self._seen:
                return "QUERY" if self._seen[key] == payload else "CONFLICT"
            if self._closed or self._seen:
                return "REJECT"
            # No synthetic receipt. Keep the request consumed even on transport failure.
            facts = inspect()
            if not common(self.scope, facts, clock()):
                self._closed = True
                return "REJECT"
            self._seen[key] = payload
            send(payload)
            return "SENT"


def successor(provider, effect, stopped, evidence_complete):
    if stopped is not False:
        return "STOP"
    if provider == effect == "VERIFIED" and evidence_complete is True:
        return "ELIGIBLE"
    return "DENY"


def bounded_step(path, consumed, measured, desired, cap):
    """Offline proposal only. A measured task increment advances the consumed reference."""
    if type(consumed) is not int or not 0 <= consumed < len(path):
        raise ValueError("missing confirmed progress")
    ref = path[consumed]
    if (
        not math.isfinite(cap)
        or cap <= 0
        or any(len(p) != 3 or not all(map(math.isfinite, p)) for p in (ref, measured, desired))
    ):
        raise ValueError("finite xyz and positive cap required")
    distance = math.dist(measured, desired)
    if not math.isfinite(distance):
        raise ValueError("distance overflow")
    scale = cap / max(cap, distance)
    target = tuple(r + scale * (d - m) for r, m, d in zip(ref, measured, desired, strict=True))
    # Necessary fixed-measurement geometry only. Never slice a rejected C into steps.
    gap = math.dist(ref, measured)
    return dict(
        target=target,
        task_m=distance,
        reference_m=gap,
        reject=barrier(gap, [distance, gap, math.dist(target, measured)], 0.01),
        dispatch=False,
        effect="NOT_RUN",
        allowed_next=False,
    )
