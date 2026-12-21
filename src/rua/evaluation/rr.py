"""Offline paired-reference measurements. SI, xyzw. No dispatch or controller dependencies."""

from math import atan2, dist, isfinite, sqrt


def pose(p):
    if len(p) != 7 or not all(map(isfinite, p)):
        raise ValueError("invalid world pose")
    n = sqrt(sum(x * x for x in p[3:]))
    if abs(n - 1) > 8 * 2**-23:
        raise ValueError("invalid xyzw norm")
    return [*p[:3], *[x / n for x in p[3:]]]


def delta(a, b):
    x, y, z, w = pose(a)[3:]
    i, j, k, scalar = pose(b)[3:]
    v = (
        w * i - x * scalar - y * k + z * j,
        w * j - y * scalar - z * i + x * k,
        w * k - z * scalar - x * j + y * i,
    )
    dot = w * scalar + x * i + y * j + z * k
    return dict(
        m=dist(a[:3], b[:3]), rad=2 * atan2(sqrt(sum(t * t for t in v)), abs(dot)), dz=b[2] - a[2]
    )
