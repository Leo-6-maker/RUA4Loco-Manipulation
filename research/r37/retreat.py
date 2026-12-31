"""Independent readout of actual withdrawal, without task, strategy or success claims.

All indices are relative 2 ms steps. Source geometry comes from the registered
parallel XML. The capsule is the X5 link 6 primitive, not a full-body certificate.
"""

from __future__ import annotations

import math

import numpy as np

from research.r36_j1_results import measure

from .records import ROOT, check, sha

SCENE = ROOT / "research/r34/scenes/scene_two_station.xml"
SCENE_DIGEST = "a24203efa44762cf10bb0c60d44de2ef8650e2fc95fb7837a167a2ae5f98275a"
WRIST_MM = 20.0
RISE_MM = 40.0
CLEAR_MM = 80.0
SUSTAIN = 25
LIMIT = 21000
WIDTH = 100


def wrist(x):
    """Convex squared distance. Bisect the monotone directional derivative."""
    check(len(x) > 0 and x.shape[1] == 64, "geometry missing")
    mat = x[:, 18:27].reshape(-1, 3, 3)
    check(
        np.isfinite(mat).all()
        and np.max(abs(mat.transpose(0, 2, 1) @ mat - np.eye(3))) < 1e-7
        and np.min(np.linalg.det(mat)) > 0.999999,
        "invalid TCP rotation",
    )
    a = x[:, 15:18] * 1000 - mat[:, :, 0] * 142.4 - mat[:, :, 2] * 0.1057
    v = mat[:, :, 0] * 90
    lo, hi = np.zeros((len(x), 1)), np.ones((len(x), 1))
    for _ in range(37):
        t = (lo + hi) * 0.5
        p = a + t * v
        r = p - np.clip(p, [390, 680, 0], [750, 1260, 500])
        negative = np.sum(r * v, axis=1, keepdims=True) < 0
        lo, hi = np.where(negative, t, lo), np.where(negative, hi, t)
    # Lower bound by the final segment diameter (< 1e-9 mm).
    return np.linalg.norm(r, axis=1) - 30 - 90.0 / 2**37


def minimum(x):
    return float(np.min(x)) if len(x) else None


def evaluate(post, ev, facts):
    x = post[:LIMIT]
    n = len(x)
    check(n == facts["observed"] and n > 0, "truncated state")
    full = n == LIMIT and facts["clean_end"]
    hazardous = facts["safe"] is False
    released = facts["last_open_ms"]
    opened = None if released is None else released // 2
    result = dict(
        measured_exit42=False if hazardous or full else None,
        delivered_exit42=False if hazardous or full else None,
        retract_phase_exit=None,
        exit_start_ms=None,
        exit_confirmed_ms=None,
        up_first_ms=None,
        up_end_ms=None,
        up_count=0,
        retract_min_wrist_mm=None,
        tail_min_wrist_mm=None,
        tail_min_tcp_object_mm=None,
        tail_min_rise_mm=None,
        peak_rise_mm=None,
        tail_clear=None,
    )
    start = min(n - WIDTH if n >= WIDTH else 0, opened if opened is not None else n)
    w = wrist(x[start:])
    delta = np.linalg.norm(x[start:, 15:18] - x[start:, 49:52], axis=1) * 1000
    if full:
        result.update(
            tail_min_wrist_mm=minimum(w[-WIDTH:]), tail_min_tcp_object_mm=minimum(delta[-WIDTH:])
        )
    if opened is None:
        return result
    ups = []
    bound = n
    for event in ev:
        k = int(event["tick"]) * 5
        if k <= opened or k >= n:
            continue
        op = event["event"]
        if op in ("release", "cancel", "grip", "walk") or (
            op == "submit" and float(event["dz"]) <= 0
        ):
            bound = k
            break
        if op == "submit":
            dur = float(event["dur"])
            check(math.isfinite(dur) and dur > 0, "invalid accepted motion")
            ups.append((k, k + math.ceil(dur * 500 - 1e-7)))
    if not ups:
        if full:
            result.update(retract_phase_exit=False)
        return result
    at = ups[0][0]
    stop = min(n, bound, ups[-1][1])
    check(opened < at < stop <= n, "retraction order")
    valid = bool(facts["last_chain"])
    rise = 1000 * (x[start:, 17] - x[at, 17])
    ok = (rise >= RISE_MM) & (w >= WRIST_MM) & (delta >= CLEAR_MM) & (x[start:, 59] == 0)
    ok[: at - start] = False
    tail = bool(ok[-WIDTH:].all()) if full else None
    runs = measure.intervals(ok[at - start : stop - start])
    first = next((at + a for a, b in runs if b - a >= SUSTAIN), None)
    confirmed = first + SUSTAIN if first is not None else None
    result.update(
        up_first_ms=2 * at,
        up_end_ms=2 * stop,
        up_count=len(ups),
        exit_start_ms=measure.ms(first),
        exit_confirmed_ms=measure.ms(confirmed),
        retract_phase_exit=True if first is not None else False if full or stop < n else None,
        peak_rise_mm=float(rise[at - start : stop - start].max()),
        tail_min_rise_mm=minimum(rise[-WIDTH:]) if full else None,
        retract_min_wrist_mm=minimum(w[at - start : stop - start]),
        tail_clear=tail,
    )
    if full:
        passed = bool(valid and facts["safe"] is True and first is not None and tail)
        result.update(measured_exit42=passed, delivered_exit42=bool(facts["at42"] and passed))
    return result


def independent(folder, template, origin, code, p):
    """Run 2nd implementation directly on raw streams. No stored grade as input."""
    check(sha(SCENE) == SCENE_DIGEST, "different scene")
    post, ev, _, ended, stops = measure.extract(folder, origin)
    schedule = measure.goals(template)
    facts, attempts, windows = measure.endpoint(post, ev, schedule, stops, ended, code)
    exit_stats = evaluate(post, ev, facts)
    # Join only after independently computing both readouts.
    check(
        [[k // 5, list(xy)] for k, xy in schedule if k < len(post[:LIMIT])] == p["goal_history"],
        "foreign target",
    )
    measure.compare(facts, attempts, windows, p, origin)
    return dict(facts=facts, attempts=attempts, exit=exit_stats, windows=measure.intervals(windows))
