"""Temporal checks on public evidence only. Unknown contact evidence cannot verify loads."""

from dataclasses import dataclass
from math import dist, isfinite


@dataclass(frozen=True)
class Contact:
    tick: int
    normal_left: float
    normal_right: float
    target_left: bool
    target_right: bool
    other: bool
    support: bool
    lift_m: float
    slip_m: float
    gap_m: float
    depth_m: float
    angle_rad: float
    protected: bool = False


def contact_ok(c):
    return (
        all(
            isfinite(v)
            for v in (
                c.normal_left,
                c.normal_right,
                c.lift_m,
                c.slip_m,
                c.gap_m,
                c.depth_m,
                c.angle_rad,
            )
        )
        and not c.protected
        and c.target_left
        and c.target_right
        and not c.other
        and min(c.normal_left, c.normal_right) >= 0.31
        and 0 <= c.slip_m <= 0.002
        and 0.036 < c.gap_m < 0.042
        and 0 <= c.depth_m <= 0.002
        and 0 <= c.angle_rad <= 0.034906585
    )


def sustained(packets, *, lifting):
    last = None
    intervals = 0
    for c in packets:
        if c is None:
            return "UNKNOWN"
        if c.protected:
            return "SAFETY_STOP"
        if last is not None and c.tick != last.tick + 1:
            return "UNKNOWN"
        if not contact_ok(c):
            return "SLIP" if c.slip_m > 0.002 else "INVALID_CONTACT"
        if lifting and (c.support or c.lift_m < 0.020):
            return "NO_LIFT"
        if last is not None:
            intervals += 1
        last = c
    return "VERIFIED" if intervals >= (500 if lifting else 100) else "UNKNOWN"


def released(packets):
    last = None
    intervals = 0
    for c, offset, speed, retreat in packets:
        if c is None or (last is not None and c.tick != last.tick + 1):
            return "UNKNOWN"
        if c.protected:
            return "SAFETY_STOP"
        if not (
            c.support
            and not c.other
            and not c.target_left
            and not c.target_right
            and c.normal_left == c.normal_right == 0
            and 0.078 < c.gap_m < 0.090
            and 0 <= offset <= 0.01
            and 0 <= speed <= 0.002
            and 0.038 <= retreat
            and 0 <= c.angle_rad <= 0.034906585
        ):
            return "FAILED"
        if last is not None:
            intervals += 1
        last = c
    return "VERIFIED" if intervals >= 500 else "UNKNOWN"


def progress(samples, threshold):
    if not samples:
        return "UNKNOWN"
    best = None
    stalled = 0
    last = None
    for stamp, error, protected in samples:
        if protected:
            return "SAFETY_STOP"
        if (
            not isfinite(error)
            or error < 0
            or not isfinite(stamp)
            or (last is not None and stamp <= last)
        ):
            return "UNKNOWN"
        if best is None or best - error >= 0.0005:
            best = error
            stalled = 0
        else:
            stalled += 1
        if error > threshold and stalled >= 3:
            return "NO_PROGRESS"
        last = stamp
    return "IN_TOLERANCE" if error <= threshold else "IN_PROGRESS"


def world_hold(origin, rows, limit):
    first = last = None
    for t, xyz, protected in rows:
        if protected:
            return "SAFETY_STOP"
        if not isfinite(t) or (last is not None and not 0 < t - last <= 0.020000001):
            return "UNKNOWN"
        if not all(isfinite(x) for x in xyz):
            return "UNKNOWN"
        if dist(origin, xyz) > limit:
            return "FAILED"
        if first is None:
            first = t
        last = t
    return "VERIFIED" if first is not None and last - first >= 1 else "UNKNOWN"
