"""Offline physics audit. Only a trusted geometry reader constructs these samples."""

from dataclasses import dataclass
from math import dist, isfinite


@dataclass(frozen=True)
class Truth:
    t: float
    phase: str
    xyz: tuple[float, float, float]
    relative: tuple[float, float, float]
    left_N: float
    right_N: float
    support_N: float
    gap_m: float
    speed: float
    penetration_m: float
    rotation_rad: float
    other_contact: bool
    stable_base: bool
    protected: bool
    pad_pairs: tuple[bool, bool]


@dataclass(frozen=True)
class Outcome:
    lift: bool = False
    held: bool = False
    placed: bool = False
    retracted: bool = False
    reason: str = "incomplete"
    duration: float = 0.0


def evaluate(frames):
    """Require an uninterrupted ordered trace spanning open through retreat."""
    order = (
        "OPEN",
        "PREGRASP",
        "APPROACH",
        "CLOSE",
        "VERIFY",
        "LIFT",
        "LOADED_WAIT",
        "LOWER",
        "RELEASE",
        "RETRACT",
    )
    index = -1
    last = since = initial = relative = begin = settled = None
    duration = 0.0
    lift = held = released = retreated = False

    def fail(reason):
        return Outcome(lift, held, False, False, reason, duration)

    for f in frames:
        if f.phase not in order or order.index(f.phase) not in (index, index + 1):
            return fail("order")
        if len(f.xyz) != 3 or len(f.relative) != 3 or len(f.pad_pairs) != 2:
            return fail("shape")
        values = (
            f.left_N,
            f.right_N,
            f.support_N,
            f.gap_m,
            f.speed,
            f.penetration_m,
            f.rotation_rad,
        )
        if not all(map(isfinite, (*values, *f.xyz, *f.relative, f.t))) or min(values) < 0:
            return fail("invalid")
        if last is not None and not 0 < f.t - last <= 0.020000001:
            return fail("clock")
        if (
            f.other_contact
            or not f.stable_base
            or f.protected
            or f.penetration_m > 0.002
            or f.rotation_rad > 0.034906585
        ):
            return fail("safety")
        if order.index(f.phase) != index:
            if index == 4 and (last - since < 0.2 - 1e-9 or relative is None):
                return fail("short squeeze")
            if index == 6 and not held:
                return fail("short hold")
            if index == 8 and not released:
                return fail("attached")
            since = f.t
            index += 1
        last = f.t
        supported = f.support_N > 0.01
        clear = not any(f.pad_pairs) and max(f.left_N, f.right_N) == 0
        if index <= 2:
            if not supported or not clear or f.gap_m <= 0.078 or f.speed > 0.002:
                return fail("setup")
            if initial is None:
                initial = f.xyz
            if dist(initial, f.xyz) > 0.002:
                return fail("object shifted")
        if index in (3, 4) and not supported:
            return fail("bounce")
        if 4 <= index <= 7:
            if not (
                all(f.pad_pairs) and min(f.left_N, f.right_N) >= 0.31 and 0.036 < f.gap_m < 0.042
            ):
                return fail("bilateral")
            if relative is None:
                relative = f.relative
            if dist(relative, f.relative) > 0.002:
                return fail("slip")
        if index in (5, 6):
            raised = f.xyz[2] - initial[2] >= 0.02 - 1e-12 and not supported
            if not raised and (lift or index == 6):
                return fail("lost lift")
            lift |= bool(raised)
            if index == 6:
                if begin is None:
                    begin = f.t
                duration = f.t - begin
                held = duration >= 1 - 1e-9
        if index >= 8:
            if not supported or dist(initial, f.xyz) > 0.01:
                return fail("unsupported release")
            if clear and f.gap_m > 0.078:
                released = True
            elif released or index == 9:
                return fail("sticky")
            if index == 9:
                retreated = dist(f.relative, relative) >= 0.038
                if retreated and f.speed <= 0.002:
                    if settled is None:
                        settled = f.t
                else:
                    settled = None
    placed = settled is not None and last - settled >= 1 - 1e-9 and released and held
    return Outcome(
        lift, held, placed, retreated and placed, "complete" if placed else "incomplete", duration
    )
