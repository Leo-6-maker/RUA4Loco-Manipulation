"""Conservative relative-motion accounting in SI. No kinematics engine or I/O."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    duration: float | None
    rates: tuple[float | None, ...]


def _positive(x):
    if type(x) not in (float, int) or not math.isfinite(x) or x < 0:
        raise ValueError("invalid bound")
    return x


def sweep(levers, segments):
    """Path-length bound from branch rate caps after common-motion cancellation.

    Each rotational lever must enclose every downstream material point
    throughout its range. A prismatic rate has multiplier one. Observed speeds
    are not caps. Return None for incomplete coverage.
    """
    if not levers:
        return 0.0
    if not segments:
        return None
    total = 0.0
    for s in segments:
        if len(s.rates) != len(levers):
            raise ValueError("missing axis")
        if s.duration is None or None in s.rates or None in levers:
            return None
        speed = math.fsum(
            _positive(lever) * _positive(v) for lever, v in zip(levers, s.rates, strict=True)
        )
        total += speed * _positive(s.duration)
    return _positive(total)


def closing_budget(available, margin, model, sampling, clock, motion):
    """Signed net margin. A nonpositive bound is not a collision observation."""
    if None in (available, margin, model, sampling, clock, motion):
        return None
    if not math.isfinite(available):
        raise ValueError("distance")
    return available - math.fsum(_positive(v) for v in (margin, model, sampling, clock, motion))


def tube(pivot, geom_radius, lengths):
    """Enclose an entire freely rotating branch, with fixed pivot in a common frame."""
    if None in lengths:
        return None
    if len(pivot) != 3 or not all(math.isfinite(x) for x in pivot):
        raise ValueError("pivot")
    return tuple(pivot), math.fsum(_positive(x) for x in (geom_radius, *lengths))


def invariant_gap(a, b, margin, numerical):
    """All poses, any duration. Charges geometry and numerical uncertainty once."""
    if a is None or b is None:
        return None
    distance = math.dist(a[0], b[0])
    return closing_budget(distance, margin, numerical, 0.0, 0.0, _positive(a[1]) + _positive(b[1]))
