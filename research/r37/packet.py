"""Compress physical predicate intervals for public replay, without full trajectories."""

import numpy as np

from .records import check
from .retreat import wrist


def spans(signal):
    a = np.concatenate(([False], signal, [False]))
    return np.flatnonzero(a[1:] != a[:-1]).reshape(-1, 2).tolist()


def physical_packet(post, events, cell, ends, code, stops):
    """No task claim or policy state is used. All k are relative 2 ms steps."""
    x = post[:21000]
    n = len(x)
    check(n > 0, "empty physical tape")
    k = np.arange(n)
    y = (
        np.where(k < 5300, 1.18, 0.74)
        if cell["template"] == "F4"
        else (1.12 if cell["template"] == "SL" else 0.9)
    )
    deviation = np.hypot(x[:, 49] - 0.425, x[:, 50] - y)
    speed = np.sqrt((x[:, 56:59] ** 2).sum(axis=1))
    mask = x[:, 61].astype(int)
    gripper = []
    motion = []
    for e in events:
        t = int(e["step"]) - cell["origin_step"]
        if t >= n:
            continue
        op = e["event"]
        if op == "grip":
            gripper.append([t, float(e["grip"])])
        if op in ("submit", "release", "cancel", "grip", "walk"):
            motion.append(
                [
                    t,
                    op,
                    float(e["dz"]) if op == "submit" else 0.0,
                    float(e["dur"]) if op == "submit" else 0.0,
                ]
            )
    certain_end = bool(ends)
    alarm = np.stack(
        (
            (post[:, 5:7] > 0).any(axis=1),
            (post[:, 61].astype(int) & 2) != 0,
            (post[:, 4] != 15) & ((post[:, 7].astype(int) & 8) == 0),
            post[:, 10] <= 0.16,
            post[:, 10] >= 0.50,
            post[:, 62] > 28,
            post[:, 63] > 100,
        )
    )
    unsafe = np.flatnonzero(alarm.any(axis=0))
    alerts = [int(a) for a, _ in stops]
    if unsafe.size:
        alerts.append(int(unsafe[0]))
    safety = dict(
        min_m=float(post[:, 10].min()),
        max_m=float(post[:, 10].max()),
        max_tilt=float(post[:, 62].max()),
        peak_solve_ms=float(post[:, 63].max()),
        collision=int(alarm[0].sum()),
        floor=int(alarm[1].sum()),
        feet=int(alarm[2].sum()),
        first=min(alerts, default=None),
        stop=stops,
        exit=code,
    )
    result = dict(
        n=n,
        ended=certain_end,
        drain=len(post) - n,
        safety=safety,
        grip=gripper,
        both=spans(x[:, 59] == 3),
        contact=spans(x[:, 59] != 0),
        free=spans(mask == 0),
        high=spans(x[:, 51] >= 0.58),
        b=spans(mask & 4 != 0),
        align=spans(deviation <= 0.015),
        slow=spans(speed < 0.015),
        peak_mm=1000 * float(deviation[-100:].max()) if n == 21000 else None,
        peak_mm_s=1000 * float(speed[-100:].max()) if n == 21000 else None,
    )
    # Include a small, independent exit witness for each opening candidate.
    # This supersedes no chain or deployment logic and keeps premature opens.
    opens = [t for t, g in gripper if g >= 0.035]
    begin = min(opens + [max(0, n - 100)])
    gap = wrist(x[begin:])
    delta = np.linalg.norm(x[begin:, 15:18] - x[begin:, 49:52], axis=1) * 1000
    windows = []
    for opened in opens:
        moves = [r for r in motion if r[0] > opened]
        stop = next((i for i, r in enumerate(moves) if r[1] != "submit" or r[2] <= 0), len(moves))
        seq = moves[: stop + 1]
        if not stop:
            windows.append(dict(opened=opened, moves=seq))
            continue
        start = seq[0][0]
        rise = 1000 * (x[begin:, 17] - x[start, 17])
        passes = (rise >= 40) & (gap >= 20) & (delta >= 80) & (x[begin:, 59] == 0)
        passes[: start - begin] = False
        windows.append(
            dict(
                opened=opened,
                moves=seq,
                geometric_spans=[[a + begin, b + begin] for a, b in spans(passes)],
                rise_min_mm=float(rise[-100:].min()) if n == 21000 else None,
            )
        )
    result.update(
        exits=windows,
        wrist_min_mm=float(gap[-100:].min()) if n == 21000 else None,
        distance_min_mm=float(delta[-100:].min()) if n == 21000 else None,
    )
    return result
