"""Blind R36 endpoint over physical records only, before any run/agent join.

All event stamps and interval endpoints are absolute physical steps unless
explicitly suffixed. The decision at tick t can only claim [5*t-100, 5*t),
relative to the stream's observed origin. Do not pass task or arm labels here.
"""

from __future__ import annotations

import csv
import math
from bisect import bisect_right
from collections.abc import Sequence
from pathlib import Path

import numpy as np

DT = 0.002
LIMIT = 21000
WIDTH = 100
FILES = ("states.bin", "events.csv", "markers.csv")
GoalHistory = Sequence[tuple[int, tuple[float, float]]]


def _require(condition, problem):
    if not condition:
        raise ValueError(problem)


def _first(mask, start=0, stop=None):
    hits = np.flatnonzero(mask[start:stop])
    return start + int(hits[0]) if hits.size else None


def _spans(mask, start=0, stop=None):
    """All maximal true runs, preserving even one-frame contact losses."""
    edges = np.flatnonzero(np.diff(np.r_[False, mask[start:stop], False]))
    return (edges.reshape(-1, 2) + start).tolist()


def _schedule(goals):
    ticks, xy = [], []
    for t, g in goals:
        _require(
            type(t) is int and 0 <= t < LIMIT // 5 and (t > ticks[-1] if ticks else t == 0),
            "expected ordered active intents from tick zero",
        )
        _require(
            len(g) == 2 and all(math.isfinite(x) and not isinstance(x, bool) for x in g), "goal XY"
        )
        ticks.append(t)
        xy.append(list(map(float, g)))
    _require(ticks, "no effective goal")
    return ticks, xy


def _csv(p, columns):
    with p.open(encoding="utf8", newline="") as f:
        items = csv.DictReader(f)
        _require(
            set(columns) <= set(items.fieldnames or ())
            and len(items.fieldnames) == len(set(items.fieldnames)),
            "physical header",
        )
        for row in items:
            _require(
                all(row[k] is not None for k in columns) and None not in row,
                "partial physical record",
            )
            yield {k: row[k] for k in columns}


def _origin(p):
    origin = None
    stops = []
    ended = False
    for row in _csv(p, ("event", "step", "cycle")):
        _require(not ended, "marker after END")
        label = row["event"]
        if row["step"] == "END":
            _require(label == "simulation_end", "unrecognized terminal marker")
            ended = True
        elif label == "origin":
            step, cycle = int(row["step"]), int(row["cycle"])
            _require(origin is None and 2260 <= cycle <= 2340 and step == cycle * 5 // 2, "origin")
            origin = step
        elif label.startswith("SAFETY_STOP"):
            stops.append((int(row["step"]), label.partition(":")[2]))
    _require(origin is not None, "missing origin")
    return origin, stops, ended


def _events(p, origin):
    """Project accepted jaw/arm events and protection only. Never count rejections."""
    jaw, arm, stops = [], [], []
    for row in _csv(p, ("step", "tick", "sim_time", "event", "grip", "dz")):
        label = row["event"]
        if label.startswith("safety_stop:"):
            stops.append((int(row["step"]), label.partition(":")[2]))
            continue
        if label not in ("grip", "submit"):
            continue
        k = int(row["step"])
        _require(
            k >= origin
            and k == origin + 5 * int(row["tick"])
            and abs(float(row["sim_time"]) - k * DT) < 1e-8,
            "event clock",
        )
        if label == "grip":
            value = float(row["grip"])
            _require(0 <= value <= 0.044 and (not jaw or jaw[-1][0] < k), "ambiguous jaw timeline")
            jaw.append((k, value))
        else:
            z = float(row["dz"])
            _require(math.isfinite(z) and (not arm or arm[-1][0] < k), "ambiguous ARM timeline")
            arm.append((k, z))
    return jaw, arm, stops


def _runs(jaw, stop):
    """Last opening-to-closing transition starts a *new* lift obligation.

    Commands can repeat a width. Intermediate widths do not create
    extra grasp or release credit. G1 normally requests 0 and 44 mm.
    """
    runs = []
    for k, width in jaw:
        if k >= stop:
            break
        if width < 0.020:
            if not runs or runs[-1][1] is not None:
                runs.append([k, None])
        elif width >= 0.035 and runs and runs[-1][1] is None:
            runs[-1][1] = k
    return runs


def _chains(s, origin, end, jaw, arm, ticks, xy):
    """Verify each close, its own lift, opening and actual detachment.

    A re-touch after release is not another command to close. A new
    command to close invalidates any previously earned release credit.
    """
    pad, support = s[:, 59], s[:, 61].astype(int)
    contact = pad != 0
    dual = pad == 3
    lift = dual & (support == 0) & (s[:, 51] >= 0.580)
    b = (support & 4) != 0
    force = (s[:, 7].astype(int) & 1) != 0
    triggers = {
        k
        for (_, prev), (k, width) in zip(jaw, jaw[1:], strict=False)
        if prev < 0.020 and width >= 0.035 and k < end and s[k, 50] > 0.45
    }
    # Encoders in row k are post-step. Geometry, qpos and contacts in
    # that record are the original pre-integration observations.
    aperture = s[:, 45] + s[:, 46]
    widening = np.r_[False, np.diff(aperture) > 0]
    narrowing = np.r_[False, np.diff(aperture) < 0]
    runs = _runs(jaw, end)
    attempts = []
    releases = []
    good = np.zeros(end, dtype=bool)
    for i, (closed, opened) in enumerate(runs):
        stop = runs[i + 1][0] if i + 1 < len(runs) else end
        until = opened if opened is not None else stop
        spans = _spans(lift, closed, until)
        start = spans[0][0] if spans else None
        last = spans[-1][1] - 1 if spans else None
        no_pad = _first(~contact, last + 1, until) if last is not None else None
        station = "B" if b[closed] else "A" if support[closed] & 1 else "other"
        shrink = _first(narrowing, closed, until)
        # Preserve contacts that began before the command. Clip their
        # diagnostic intervals at the start of this attempt's precursor.
        precursor = origin if i == 0 else runs[i - 1][1]
        first_up = next((k for k, dz in arm if closed <= k < until and dz > 0), None)
        attempt = dict(
            close_step=closed,
            precursor_step=precursor,
            preclose_pad_runs=_spans(contact, precursor, closed),
            preclose_dual_runs=_spans(dual, precursor, closed),
            preclose_b_runs=_spans(b, precursor, closed),
            first_lift_arm_step=first_up,
            unsupported_step=_first(support == 0, closed, until),
            close_relative_ms=(closed - origin) * 2,
            aperture_decrease_step=shrink + 1 if shrink is not None else None,
            single_step=_first((pad == 1) | (pad == 2), closed, until),
            station=station,
            grade_until=stop,
            dual_step=_first(dual, closed, until),
            lift_step=start,
            lift_runs=spans,
            lift_ms=sum(2 * (z - a) for a, z in spans),
            loss_before_open_step=no_pad,
            dual_runs=_spans(dual, closed, until),
            support_at_close=int(support[closed]),
            open_step=opened,
            valid_release=False,
        )
        attempts.append(attempt)
        if opened is None:
            continue
        # A held object must actually leave the pads. Do not mistake a
        # zero-contact observation from some earlier failed grab for this.
        widen = _first(widening, opened, stop)
        held_at_open = bool(contact[opened])
        lost = _first(~contact, opened + 1, stop) if held_at_open else None
        returned = _first(contact, lost + 1, stop) if lost is not None else None
        last_contact = np.flatnonzero(contact[opened:stop])
        final_clear = opened + int(last_contact[-1]) + 1 if last_contact.size else None
        if final_clear is not None and final_clear >= stop:
            final_clear = None
        valid = bool(start is not None and no_pad is None and lost is not None)
        attempt["valid_release"] = valid
        if valid:
            good[lost:stop] = True
        placed = [k for k, dz in arm if start is not None and start <= k < opened and dz < 0]
        raises = [k for k, dz in arm if opened < k < stop and dz > 0]
        up = next(iter(raises), None)
        down = placed[-1] if placed else None
        forcing = _first(force, opened, stop)
        first_b_loss = _first(~b, opened, stop)
        goal_i = bisect_right(ticks, (opened - origin) // 5) - 1
        releases.append(
            dict(
                attempt=i + 1,
                open_step=opened,
                relative_ms=(opened - origin) * 2,
                goal_tick=ticks[goal_i],
                goal_xy=xy[goal_i],
                object_xy_mm=1000 * math.dist(s[opened, 49:51], xy[goal_i]),
                y_gt_045=bool(s[opened, 50] > 0.45),
                held_at_open=held_at_open,
                release_b_eligible=opened in triggers,
                last_down_arm_step=down,
                last_down_to_open_ms=(opened - down) * 2 if down is not None else None,
                open_to_first_up_ms=(up - opened) * 2 if up is not None else None,
                first_up_arm_step=up,
                first_tcp_above_up_start=_first(s[:, 17] > s[up, 17], up + 1, stop)
                if up is not None
                else None,
                tcp_change_open_to_peak_mm=1000 * float(np.max(s[opened:stop, 17]) - s[opened, 17]),
                tcp_change_down_to_open_mm=1000 * float(s[opened, 17] - s[down, 17])
                if down is not None
                else None,
                aperture_increase_step=widen + 1 if widen is not None else None,
                pad_at_open=int(pad[opened]),
                support_at_open=int(support[opened]),
                pad_loss_delay_ms=2 * (lost - opened) if lost is not None else None,
                repeat_touch_delay_ms=2 * (returned - opened) if returned is not None else None,
                dual_loss_step=_first(~dual, opened, stop) if dual[opened] else None,
                pad_loss_step=lost,
                recontact_step=returned,
                final_clear_step=final_clear,
                pad_runs=_spans(contact, opened, stop),
                b_support_runs=_spans(b, opened, stop),
                b_return_step=_first(b, first_b_loss + 1, stop)
                if first_b_loss is not None
                else None,
                wrench_step=forcing,
                first_b_under_or_after_wrench=_first(b, forcing, stop)
                if forcing is not None
                else None,
                first_pad_under_or_after_wrench=_first(contact, forcing, stop)
                if forcing is not None
                else None,
                valid_release=valid,
            )
        )
    return attempts, releases, good, lift


def _valid_ends(mask, origin, ticks):
    """Encode the admissible 100-frame exclusive right endpoints as half-open spans."""
    out = []
    for lo, hi in _spans(mask, origin):
        if hi - lo >= WIDTH:
            out.append([lo + WIDTH, hi + 1])
    # A claim cannot use 100 samples under a previous intent, even
    # if both targets happen to be within tolerance at the same time.
    for tick in ticks[1:]:
        t = origin + tick * 5
        kept = []
        for first, stop in out:
            if first < t:
                kept.append([first, min(stop, t)])
            if stop > t + WIDTH:
                kept.append([max(first, t + WIDTH), stop])
        out = kept
    return out


def _score(s, origin, goals, jaw, arm, stops, ended):
    ticks, xy = _schedule(goals)
    _require(len(s) > origin >= 0 and s.shape[1] == 64, "missing state evidence")
    _require(
        np.isfinite(s).all()
        and np.array_equal(s[:, 0], np.arange(len(s)))
        and np.all(np.abs(s[:, 1] - s[:, 0] * DT) < 1e-8),
        "invalid state clock",
    )
    for col, limit in ((4, 15), (7, 15), (59, 3), (61, 7)):
        _require(np.isin(s[:, col], np.arange(limit + 1)).all(), "invalid bit mask")
    post = s[origin:]
    end = min(origin + LIMIT, len(s))
    full = end == origin + LIMIT
    pre = s[origin:end]
    no_feet = (post[:, 4] != 15) & ((post[:, 7].astype(int) & 8) == 0)
    col = (post[:, 5] > 0) | (post[:, 6] > 0)
    unsafe = (
        col
        | no_feet
        | (post[:, 10] <= 0.16)
        | (post[:, 10] >= 0.50)
        | (post[:, 62] > 28)
        | (post[:, 63] > 100)
    )
    collisions = [k for k, r in stops if r in ("self_collision", "table_collision")]
    if col.any():
        collisions.append(origin + _first(col))
    floor = _first((s[:, 61].astype(int) & 2) != 0, origin)
    violations = [k for k, _ in stops]
    if unsafe.any():
        violations.append(origin + _first(unsafe))
    if floor is not None:
        violations.append(floor)
    good = not violations
    safe = bool(good and ended)
    attempts, releases, chain, lift = _chains(s, origin, end, jaw, arm, ticks, xy)
    idx = np.searchsorted(ticks, np.maximum(np.arange(end) - origin, 0) // 5, side="right") - 1
    err = np.hypot(*(s[:end, 49:51] - np.asarray(xy)[idx]).T)
    speed = np.hypot.reduce(s[:end, 56:59], axis=1)
    placed = (
        ((s[:end, 61].astype(int) & 4) != 0) & (s[:end, 59] == 0) & (err <= 0.015) & (speed < 0.015)
    )
    windows = _valid_ends(placed & chain, origin, ticks)
    dual_lift = _first(lift, origin, end)
    geo = (
        bool(dual_lift is not None and dual_lift < end - WIDTH and placed[-WIDTH:].all())
        if full
        else None
    )
    physical = any(lo <= end < hi for lo, hi in windows) if full else None
    at42 = bool(physical and safe) if full and (ended or not good) else None

    return dict(
        origin_step=origin,
        end_step=end,
        observed_steps=end - origin,
        clean_end=ended,
        full_window=full,
        goal_xy=xy[int(idx[-1])],
        goal_tick=ticks[int(idx[-1])],
        goal_history=[[t, g] for t, g in zip(ticks, xy, strict=True) if origin + 5 * t < end],
        safe=safe,
        safety_stop=bool(stops),
        stops=[list(x) for x in sorted(set(stops))],
        violation_step=min(violations, default=None),
        collision_step=min(collisions, default=None),
        floor_step=floor,
        foot_loss_steps=int(no_feet.sum()),
        self_collision_steps=int((post[:, 5] > 0).sum()),
        table_collision_steps=int((post[:, 6] > 0).sum()),
        max_tilt_deg=float(post[:, 62].max()),
        max_solve_ms=float(post[:, 63].max()),
        base_z_range_m=[float(post[:, 10].min()), float(post[:, 10].max())],
        at42=at42,
        geometry_window_42=geo,
        physical_window_42=physical,
        primary_credit=int(at42 is True),
        reason="violation"
        if not good
        else "short_trace"
        if not full
        else "no_end"
        if not ended
        else "no_placement"
        if not geo
        else "no_last_chain"
        if not physical
        else "delivery",
        task_path_m=float(np.hypot(*np.diff(pre[:, 8:10], axis=0).T).sum()),
        max_xy_mm=float(err[-WIDTH:].max() * 1000) if full else None,
        max_speed_mm_s=float(speed[-WIDTH:].max() * 1000) if full else None,
        dual_lift_step=dual_lift,
        windows=windows,
        first_window_end=windows[0][0] if windows else None,
        first_window_end_ms=2 * (windows[0][0] - origin) if windows else None,
        tail_steps=[end - WIDTH, end] if full else None,
        static_tail=bool(placed[-WIDTH:].all()) if full else None,
        attempts=attempts,
        releases=releases,
        recoveries=max(len(attempts) - 1, 0),
        b_regrasp_closes=sum(a["station"] == "B" for a in attempts[1:]),
        final_release_step=attempts[-1]["open_step"] if attempts else None,
        last_valid_release_step=next(
            (r["open_step"] for r in reversed(releases) if r["valid_release"]), None
        ),
        final_chain=attempts[-1]["valid_release"] if attempts else False,
        release_b_trigger_step=next(
            (r["open_step"] for r in releases if r["release_b_eligible"]), None
        ),
        wrench_runs=_spans((s[:, 7].astype(int) & 1) != 0, origin, end),
        slip_runs=_spans((s[:, 7].astype(int) & 4) != 0, origin, end),
    )


def score(folder: Path, goals: GoalHistory) -> dict:
    """Read the three raw files only. Caller binds goals and seals before and after.

    Unknown physical status earns zero. Structurally invalid or missing
    inputs raise ValueError/OSError and must be retained in the allocation.
    """
    base = Path(folder)
    for name in FILES:
        _require(
            (base / name).is_file() and not (base / name).is_symlink(), "missing or linked evidence"
        )
    origin, stops, ended = _origin(base / "markers.csv")
    jaw, arm, observed = _events(base / "events.csv", origin)
    s = np.fromfile(base / "states.bin", dtype="<f8")
    _require(s.nbytes == (base / "states.bin").stat().st_size and s.size % 64 == 0, "partial frame")
    return _score(s.reshape(-1, 64), origin, goals, jaw, arm, stops + observed, ended)


def at_tick(result: dict, tick: int) -> bool | None:
    """Physical window and safety through the declaration only. No claim fields are read."""
    _require(type(tick) is int and 0 <= tick <= 4200, "claim tick")
    end = result["origin_step"] + 5 * tick
    if end > result["end_step"]:
        return None
    bad = result["violation_step"]
    return (bad is None or bad >= end) and any(lo <= end < hi for lo, hi in result["windows"])


if __name__ == "__main__":
    import json
    import sys

    _require(
        len(sys.argv) == 1 and {p.name for p in Path.cwd().iterdir()} == set(FILES),
        "anonymous projection",
    )
    print(json.dumps(score(Path.cwd(), json.load(sys.stdin)), allow_nan=False))
