"""Sealed, prefix-only predictions. No scoring labels or horizon inputs."""

from dataclasses import dataclass
from math import dist, isfinite
from statistics import median

ORDER = ("actual", "S15", "E15", "F15", "M15", "P15", "S17", "U")
UNKNOWN = "NA"
ABSTAIN = "?"


@dataclass(frozen=True)
class Point:
    entered: int
    version: int
    tick: int
    goal: tuple
    speed: float
    pads: int
    support: int
    images: tuple


def predict(q: Point):
    """(publication, source, x, y) after deduplication within one task."""
    history = q.images
    if not 1 <= len(history) <= 5 or q.version > q.tick or q.entered > q.tick:
        return {}
    prior = -1
    capture = -1
    for t, s, x, y in history:
        if not (
            q.entered <= t <= q.tick
            and q.version <= s <= t
            and s > capture
            and t > prior
            and all(map(isfinite, (x, y, q.speed, *q.goal)))
        ):
            return {}
        prior = t
        capture = s
    d = position_errors(history, q.goal)
    other = bool(q.support & 4) and not q.pads and q.speed < 15
    vals = {}
    for name, x in d.items():
        if x is None:
            vals[name] = UNKNOWN
        elif not other:
            vals[name] = "0"
        elif name == "U":
            vals[name] = "1" if x <= 13 else "0" if x > 17 else ABSTAIN
        else:
            vals[name] = str(int(x <= (17 if name == "S17" else 15)))
    return {
        "other": other,
        "latest_mm": d["S15"],
        "oldest_mm": d["F15"],
        "middle_mm": d["M15"],
        "median_mm": d["P15"],
        **vals,
    }


def position_errors(history, goal):
    """Hold the exact endpoint fixed. E15 intentionally waits for the fifth image."""
    xy = [(h[2], h[3]) for h in history]
    one = 1000 * dist(xy[-1], goal)
    values = dict(S15=one, S17=one, U=one, E15=None, F15=None, M15=None, P15=None)
    if len(xy) == 5:
        center = tuple(median(dim) for dim in zip(*xy, strict=True))
        values.update(
            E15=one,
            F15=1000 * dist(xy[0], goal),
            M15=1000 * dist(xy[2], goal),
            P15=1000 * dist(center, goal),
        )
    return values


def hold_hints(readings):
    """Input tuples are publication tick, width mm, normal N, visible z mm, support proxy."""
    if not readings or any(not all(map(isfinite, m)) for m in readings):
        return ("NA",) * 3
    t, w, f, _, _ = readings[-1]
    values = [str(int(9 <= w <= upper and f > 0.20)) for upper in (26, 30)]
    if len(readings) < 3 or [a[0] for a in readings[-3:]] != [t - 2, t - 1, t]:
        return *values, "NA"
    stable = all(
        9 <= v <= 30 and force > 0.20 and z >= 545 and not support
        for _, v, force, z, support in readings[-3:]
    )
    return *values, str(int(stable))
