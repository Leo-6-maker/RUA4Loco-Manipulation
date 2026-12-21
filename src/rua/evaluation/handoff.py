"""Stationary handoff diagnostics. All thresholds here are analytical resolutions."""

import numpy as np


def window(p, target, t, start, end):
    i = np.flatnonzero((t >= start) & (t < end))
    if not len(i):
        raise ValueError("empty window")
    x = p[i]
    e = 1000 * (x - target)
    return dict(
        n=len(i),
        first=int(i[0]),
        anchor_s=t[i[0]],
        drift=1000 * np.linalg.norm(x - x[0], axis=1).max(),
        rms=np.sqrt(np.mean(np.sum(e**2, axis=1))),
        peak=np.linalg.norm(e, axis=1).max(),
        **dict(zip("xyz", e.mean(axis=0), strict=True)),
    )


def selected(rx, swapped, clock, front, back, query):
    return rx <= swapped <= clock and front <= query <= back


def onset(t, y, level, duration, gap):
    start = None
    for j, (stamp, v) in enumerate(zip(t, y, strict=True)):
        if not np.isfinite(v) or abs(v) <= level:
            start = None
            continue
        if start is None or stamp - t[j - 1] > gap:
            start = j
        if stamp - t[start] >= duration - 1e-12:
            return float(t[start])
    return None


def validate_layout(spec):
    if [spec[k] for k in ("nq", "nv", "nu")] != [27, 26, 20] or any(
        spec["fields"].get(k) != v
        for k, v in dict(qpos=27, qvel=26, ctrl=20, actuator_force=20, sensors=72).items()
    ):
        raise ValueError("missing full physical state")


def tracking(request, applied, actual):
    return tuple(np.max(abs(np.asarray(a) - b)) for a, b in [(request, applied), (applied, actual)])
