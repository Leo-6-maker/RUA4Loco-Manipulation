"""Pure successor advice after a stop or a normal completion. No stop, I/O or publish path."""

from dataclasses import dataclass
from math import dist, isfinite
from typing import Literal


@dataclass(frozen=True)
class Release:
    generation: str
    reason: Literal["normal", "cancel", "protection"]
    exclusive: bool
    old_stream_closed: bool
    runtime_idle: bool
    no_control_error: bool
    completed: bool = False
    continuity_allowed: bool = False
    hold_confirmed: bool = False
    settled: bool = False
    settled_at: float | None = None


@dataclass(frozen=True)
class Observation:
    generation: str
    at: float
    tcp_m: tuple[float, float, float]
    supported: bool


@dataclass(frozen=True)
class Decision:
    disposition: str
    goal_m: tuple[float, float, float] | None = None
    step_m: tuple[float, float, float] | None = None


def advise(
    release: Release,
    sample: Observation,
    *,
    now: float,
    max_age: float,
    deadline: float,
    frame: str,
    value_m: tuple[float, float, float],
    reach_m: float,
) -> Decision:
    """Keep fixed world goals intact. A candidate still requires provider-side admission."""
    if release.reason == "protection":
        return Decision("PROTECTED")
    if release.reason not in ("normal", "cancel") or release.no_control_error is not True:
        return Decision("BLOCKED")
    if (
        not all(map(isfinite, (now, max_age, deadline, reach_m)))
        or min(max_age, reach_m) <= 0
        or now >= deadline
    ):
        return Decision("EXPIRED")
    if (
        not release.generation
        or sample.generation != release.generation
        or release.exclusive is not True
    ):
        return Decision("NO_AUTHORITY")
    if release.runtime_idle is not True or release.old_stream_closed is not True:
        return Decision("DRAIN_PENDING")
    if release.reason == "normal":
        if release.completed is not True or release.continuity_allowed is not True:
            return Decision("RELEASE_REQUIRED")
        if release.hold_confirmed is not False:
            return Decision("MODE_CHANGED")
    else:
        if release.hold_confirmed is not True:
            return Decision("STOP_UNCONFIRMED")
        if (
            release.settled is not True
            or release.settled_at is None
            or not isfinite(release.settled_at)
        ):
            return Decision("WAIT_SETTLED")
        if not sample.at > release.settled_at:
            return Decision("REOBSERVE")
    if not 0 <= now - sample.at <= max_age or sample.supported is not True:
        return Decision("REOBSERVE")
    if frame not in ("world", "relative_world") or any(
        len(p) != 3 or not all(map(isfinite, p)) for p in (sample.tcp_m, value_m)
    ):
        return Decision("INVALID")
    if frame == "world":
        goal = value_m
    else:
        goal = tuple(a + b for a, b in zip(sample.tcp_m, value_m, strict=True))
    if not all(map(isfinite, goal)):
        return Decision("INVALID")
    if dist(goal, sample.tcp_m) > reach_m:
        return Decision("REPLAN", goal)
    return Decision(
        "CHECK_PROVIDER", goal, tuple(a - b for a, b in zip(goal, sample.tcp_m, strict=True))
    )
