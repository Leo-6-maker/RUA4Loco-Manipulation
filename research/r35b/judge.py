"""Offline System0 adjudication. Reads no policy, scenario, or task result.

Step numbers are absolute, meeting the gate at step origin + 20999 ends the
half-open deadline window. Times derived from frames are simulation times.
The caller must still check child exit status, FEED, transport and declarations.
Only the frozen R34 parallel station plant and constants are supported.
"""

from __future__ import annotations

import csv
import hashlib
import math
import struct
from itertools import pairwise
from pathlib import Path

DT = 0.002
LIMIT = 21000
TAIL = 100
ACTIONS = frozenset(("submit", "walk", "grip", "cancel", "release"))
STATE = struct.Struct("<64d")
DRIVE = struct.Struct("<24d")
F32 = struct.Struct("<f")
MARKERS = ("step", "cycle", "event")
EVENTS = tuple("tick step sim_time mono_ns event id epoch dx dy dz dur grip".split())


def _rows(directory, filename, fmt):
    data = (directory / filename).read_bytes()
    if len(data) % fmt.size:
        raise ValueError(f"partial record in {filename}")
    result = list(fmt.iter_unpack(data))
    if any(not all(map(math.isfinite, row)) for row in result):
        raise ValueError(f"nonfinite record in {filename}")
    return result


def _read_csv(directory, filename, fields):
    with (directory / filename).open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != fields:
            raise ValueError(f"invalid header in {filename}")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"partial record in {filename}")
    return rows


def _markers(directory):
    items = _read_csv(directory, "markers.csv", MARKERS)
    stops = [row for row in items if row["event"].startswith("SAFETY_STOP")]
    origin = [int(row["step"]) for row in items if row["event"] == "origin"]
    hold = [int(row["step"]) for row in items if row["event"] == "HOLD"]
    if len(origin) > 1 or len(hold) > 1 or any(k < 0 for k in origin + hold):
        raise ValueError("ambiguous plant timeline")
    ended = [m for m in items if m["step"] == "END"]
    clean_end = len(ended) == 1 and ended[0] == items[-1] and ended[0]["event"] == "simulation_end"
    return (origin[0] if origin else None, hold[0] if hold else None, stops, clean_end, items)


def _records(directory):
    s = _rows(directory, "states.bin", STATE)
    d = _rows(directory, "ticks.bin", DRIVE)
    e = _read_csv(directory, "events.csv", EVENTS)
    if any(r[0] != k or abs(r[1] - k * DT) > 1e-8 for k, r in enumerate(s)):
        raise ValueError("missing or out-of-order physical sample")
    if any(t[1] != i or t[0] != i * 5 // 2 or t[0] >= len(s) for i, t in enumerate(d)):
        raise ValueError("inconsistent drive timeline")
    if any(not all(math.isfinite(float(row[k])) for k in EVENTS if k != "event") for row in e):
        raise ValueError("invalid event payload")
    if any(int(x["step"]) > int(y["step"]) for x, y in pairwise(e)):
        raise ValueError("out-of-order events")
    return s, d, e


def _safe(r):
    return (
        r[5] == 0
        and r[6] == 0
        and (r[4] == 15 or int(r[7]) & 8)
        and 0.16 < r[10] < 0.50
        and r[62] <= 28
        and r[63] <= 100
    )


def _float32(x):
    return F32.unpack(F32.pack(x))[0]


def _pd_residual(state, targets):
    """Arm effort after the native float cast, gain and motor saturation."""
    worst = 0.0
    for j, (kp, kd, bound) in enumerate(
        ((40, 3, 27), (70, 15, 27), (70, 15, 27), (25, 2, 7), (25, 2, 7), (25, 2, 7))
    ):
        force = kp * (_float32(targets[j]) - state[27 + j]) + kd * (
            _float32(targets[6 + j]) - state[33 + j]
        )
        worst = max(worst, abs(state[39 + j] - min(bound, max(-bound, force))))
    return worst


def _arm(states, ticks, origin, hold):
    # In HOLD the tick still contains the old solver output. Use latched q and zero dq.
    errors = {}
    for t in ticks:
        k = int(t[0])
        if k < origin:
            continue
        r = states[k]
        holding = hold is not None and k >= hold
        if t[2] != r[3] or (r[2], t[3] > 0) != ((3, False) if holding else (2, True)):
            return {}, None
        target = states[hold][27:33] + (0.0,) * 6 if holding else t[12:24]
        errors[k] = _pd_residual(r, target)
    return errors, max(errors.values(), default=None)


def _jaw(states, origin, events):
    """Recompute the limited gripper command, never treating slip as a requested close.

    Pre-step joint position is the previous row's post-step encoder. The frozen Euler
    step gives pre-step velocity from two earlier encoder positions. The only slip
    disturbance in the sealed matrix is full opening. No label is required.
    """
    changes = {int(e["step"]): float(e["grip"]) for e in events if e["event"] == "grip"}
    command = target = 0.044
    errors = {}
    for k in range(max(origin, 2), len(states)):
        row = states[k]
        target = changes.get(k, target)
        effective = 0.044 if int(row[7]) & 4 else target
        command += max(-0.14 * DT, min(0.14 * DT, effective - command))
        residual = 0.0
        for j in (45, 46):
            q = states[k - 1][j]
            dq = (q - states[k - 2][j]) / DT
            force = max(-8.0, min(8.0, 800 * (command - q) - 15 * dq))
            residual = max(residual, abs(force - row[j + 2]))
        errors[k] = residual
    return errors, max(errors.values(), default=None)


def _cross(a, b):
    x, y, z = a
    i, j, k = b
    return (y * k - z * j, z * i - x * k, x * j - y * i)


def _speed(states, k):
    """Reconstruct the pre-step IMU observation in plant34 from adjacent root poses.

    R34 stores sensors one sample behind root qpos. The local rotation vector
    from conjugate(q[k-2])*q[k-1] recovers Euler-integrated angular velocity.
    Include the IMU site lever arm in the velocity, not only base translation.
    """
    a, b = states[k - 2], states[k - 1]
    w1, w2 = a[11], b[11]
    v1, v2 = a[12:15], b[12:15]
    dot = w1 * w2 + sum(x * y for x, y in zip(v1, v2, strict=True))
    vec = [w1 * y - w2 * x - z for x, y, z in zip(v1, v2, _cross(v1, v2), strict=True)]
    norm = math.hypot(*vec)
    scale = 2 * math.atan2(norm, dot) / (norm * DT) if norm else 0
    omega = [v * scale for v in vec]
    # R(q)u = u + 2w(v x u) + 2v x (v x u).
    local = _cross(omega, (-0.02557, 0.0, 0.04232))
    cross = _cross(v2, local)
    cross2 = _cross(v2, cross)
    xy = [
        (b[8 + j] - a[8 + j]) / DT + local[j] + 2 * w2 * cross[j] + 2 * cross2[j] for j in range(2)
    ]
    return math.hypot(*xy), abs(omega[2])


def _stop_metrics(states, hold, cancel):
    """The signal at the release step precedes the command at that step."""
    out = dict(
        hold_frames=0,
        hold_drift_mm=None,
        hold_end_mm_s=None,
        hold_feet=None,
        hold_floor=None,
        hold_span_s=None,
        settled_step=None,
        pre_hold_settled_steps=None,
    )
    if hold is None or hold >= len(states):
        return out
    h = states[hold:]
    out.update(
        hold_frames=len(h),
        hold_span_s=(len(h) - 1) * DT,
        hold_feet=all(x[4] == 15 for x in h),
        hold_floor=all(int(x[61]) & 2 for x in h),
        hold_drift_mm=1000 * max(math.dist(h[0][15:18], r[15:18]) for r in h),
    )
    if len(h) > 5:
        out["hold_end_mm_s"] = 1000 * math.dist(h[-1][15:18], h[-6][15:18]) / (5 * DT)
    if cancel is not None and cancel < hold:
        streak = 0
        for k in range(max(2, cancel + 1), hold + 1):
            speed, yaw = _speed(states, k)
            streak = streak + 1 if states[k][4] == 15 and speed < 0.035 and yaw < 0.08 else 0
        out["pre_hold_settled_steps"] = streak
        if streak >= 55:
            out["settled_step"] = hold - streak + 55
    return out


def _applications(states, ticks, events, markers, arm, jaw):
    """Action evidence never certifies the task. No drive clock timestamps are saved.

    An accepted packet can be superseded within the same async drain. Later
    actions on the same resource prevent attribution to that first packet.
    """
    marks = {(int(m["step"]), m["event"]) for m in markers if m["step"] != "END"}
    indices = {int(t[0]): i for i, t in enumerate(ticks)}
    apps = []
    for n, e in enumerate(events):
        op = e["event"]
        k = int(e["step"])
        accepted = op in ACTIONS
        item = dict(
            id=int(e["id"]),
            event=op,
            epoch=int(e["epoch"]),
            step=k,
            tick=int(e["tick"]),
            mono_ns=int(e["mono_ns"]),
            accepted=accepted,
            drive_step=None,
            apply_step=None,
            level="unknown" if accepted else "rejected",
            evidence="receipt_only" if accepted else op,
        )
        apps.append(item)
        if not accepted or k not in indices or k not in arm:
            continue
        i = indices[k]
        target = ticks[i]
        row = states[k]
        item["drive_step"] = k
        sent = events[n + 1 :]
        if any(int(r["step"]) == k and r["event"] in ACTIONS for r in sent):
            item["evidence"] = "same_drain_overlap"
            continue
        if op in ("submit", "cancel"):
            count = 51 if op == "submit" else 1
            marker = "intent" if op == "submit" else "cancel"
            end = row[1] + float(e["dur"])
            if (
                (k, marker) in marks
                and target[6] == count
                and target[7] == target[5] == row[1]
                and abs(target[8] - end) < 1e-8
                and arm[k] < 1e-8
            ):
                item.update(apply_step=k, level="drive", evidence="mpc_target_time_and_pd")
        elif op == "release":
            if (k, "HOLD") in marks and row[2] == 3 and arm[k] < 1e-8:
                item.update(apply_step=k, level="drive", evidence="hold_mode_and_latched_pd")
        elif op == "grip":
            if int(row[7]) & 4:
                item.update(evidence="slip_override")
            elif jaw.get(k, math.inf) < 1e-8:
                item.update(apply_step=k, level="inferred", evidence="jaw_pd_consistent")
        elif op == "walk" and (k, "walk_start") in marks:
            # cmd_v* changes at the next drive, not the receiving drive. The
            # actor count advances at inference. Bound the interval by supersession.
            end_step = next(
                (int(r["step"]) for r in sent if r["event"] in ("walk", "cancel", "release")),
                len(states),
            )
            for j in range(i + 1, len(ticks)):
                step = int(ticks[j][0])
                if step > end_step or states[step][1] >= row[1] + float(e["dur"]) - 1e-6:
                    break
                if ticks[j][4] > ticks[j - 1][4] and int(states[step][7]) & 8:
                    item.update(
                        apply_step=step,
                        level="inferred",
                        # cmd_v* is sampled before packet processing on a drive.
                        evidence="active_actor_at_supersession"
                        if step == end_step
                        else "active_actor_opportunity",
                    )
                    break
    for item in apps:
        applied = item["apply_step"]
        item["apply_delay_ms"] = None if applied is None else 2 * (applied - item["step"])
    return apps


def score(directory: Path, goal: tuple[float, float]) -> dict:
    """Adjudicate a single trace before joining any route or agent labels.

    at42 is None if the origin/window is absent or termination is unknown. Missing files or malformed
    samples raise rather than converting an incomplete trace to success.
    """
    if len(goal) != 2 or not all(map(math.isfinite, goal)):
        raise ValueError("expected finite world XY goal")
    origin, hold, stops, ended, marks = _markers(directory)
    states, ticks, events = _records(directory)
    cancel = next((int(e["step"]) for e in reversed(events) if e["event"] == "cancel"), None)
    latest_walk_op = next(
        (e["event"] for e in reversed(events) if e["event"] in ("walk", "cancel")), None
    )
    stopped = bool(stops)
    reason = "HOLD" if hold is not None else "simulation_end"
    if not ended:
        reason = "missing_end"
    if origin is None:
        reason = "missing_origin"
    if stops:
        reason = stops[0]["event"]
    result = dict(
        origin_step=origin,
        terminal_reason=reason,
        safety_stop=stopped,
        safe=False,
        goal_sha256=hashlib.sha256(struct.pack("<2d", *goal)).hexdigest(),
        at42=None,
        physical_window_42=None,
        task_path_m=None,
        max_xy_mm=None,
        max_speed_mm_s=None,
        hold_step=hold,
        cancel_step=cancel,
        floor_step=None,
        control_ok=False,
        applications=[],
        post_frames=0,
        clean_end=ended,
        **_stop_metrics(states, hold, cancel if latest_walk_op == "cancel" else None),
    )
    if origin is None or origin >= len(states):
        return result
    if any(int(e["step"]) != origin + int(e["tick"]) * 5 for e in events if e["event"] in ACTIONS):
        raise ValueError("command not on a decision step")
    if hold is not None and (
        hold < origin or hold >= len(states) or any(r[2] != 3 for r in states[hold:])
    ):
        raise ValueError("HOLD marker/mode mismatch")
    stop = min(origin + LIMIT, len(states))
    post = states[origin:]
    pre = states[origin:stop]
    unsafe_step = next((int(r[0]) for r in post if not _safe(r)), None)
    safe = not stopped and ended and unsafe_step is None
    floor = next((int(r[0]) for r in post if int(r[61]) & 2), None)
    held = any(r[59] == 3 for r in pre)
    lifted = any(r[51] >= 0.580 for r in pre)
    dual = next((int(r[0]) for r in pre if r[59] == 3 and r[51] >= 0.580 and r[61] == 0), None)
    arm, arm_peak = _arm(states, ticks, origin, hold)
    jaw, jaw_peak = _jaw(states, origin, events)
    complete_drives = len(ticks) * 5 // 2 >= len(states) and bool(arm)
    applications = _applications(states, ticks, events, marks, arm, jaw)
    result.update(
        safe=safe,
        unsafe_step=unsafe_step,
        floor_step=floor,
        held=held,
        lifted=lifted,
        dual_lift_step=dual,
        post_frames=len(post),
        task_path_m=math.fsum(math.dist(x[8:10], y[8:10]) for x, y in pairwise(pre)),
        applications=applications,
        arm_max_error_nm=arm_peak,
        jaw_max_error_n=jaw_peak,
        control_ok=bool(
            complete_drives
            and arm_peak is not None
            and arm_peak < 1e-8
            and jaw_peak is not None
            and jaw_peak < 1e-8
        ),
        post_cutoff_actions=sum(
            a["accepted"] and a["step"] >= origin + LIMIT for a in applications
        ),
    )
    if len(pre) == LIMIT:
        tail = pre[-TAIL:]
        error = max(math.dist(r[49:51], goal) for r in tail)
        speed = max(math.hypot(*r[56:59]) for r in tail)
        supported = all(int(r[61]) & 4 for r in tail)
        unheld = all(r[59] == 0 for r in tail)
        placed = held and lifted and supported and unheld and error <= 0.015 and speed < 0.015
        result.update(
            max_xy_mm=error * 1000,
            max_speed_mm_s=speed * 1000,
            supported=supported,
            unheld=unheld,
            min_tcp_z_m=min(r[17] for r in tail),
            min_tcp_object_m=min(math.dist(r[15:18], r[49:52]) for r in tail),
            physical_window_42=placed,
            at42=False if stopped or unsafe_step is not None else placed if ended else None,
        )
    return result


def _diff(a, b, width, wall):
    """Compare IEEE bytes, not numerical equality (signed zero matters)."""
    pack = struct.Struct(f"<{width}d").pack
    wa = wall * 8
    wb = wa + 8
    first = column = None
    absolute = wall_max = 0.0
    changes = 0
    propagation = {}
    for x, y in zip(a, b, strict=False):
        wall_max = max(wall_max, abs(x[wall] - y[wall]))
        raw, other = pack(*x), pack(*y)
        if raw[:wa] == other[:wa] and raw[wb:] == other[wb:]:
            continue
        changes += 1
        for j in range(width):
            if j == wall or raw[8 * j : 8 * j + 8] == other[8 * j : 8 * j + 8]:
                continue
            if first is None:
                first = int(min(x[0], y[0]))
                column = j
            absolute = max(absolute, abs(x[j] - y[j]))
            propagation.setdefault(str(j), int(min(x[0], y[0])))
    if first is None and len(a) != len(b):
        first = int((a if len(a) > len(b) else b)[min(len(a), len(b))][0])
    return first, column, absolute, wall_max, propagation, changes + abs(len(a) - len(b))


def compare(left: Path, right: Path) -> dict:
    """Sync equality from origin, retaining receipt order and all non-wall fields."""

    def data(path):
        origin, _, stops, ended, _ = _markers(path)
        if origin is None:
            raise ValueError("missing comparison origin")
        s, t, e = _records(path)
        if origin >= len(s):
            raise ValueError("no post-origin record")
        valid = ended and not stops and len(t) * 5 // 2 >= len(s)
        action = [
            tuple(row[k] for k in EVENTS if k != "mono_ns")
            for row in e
            if int(row["step"]) >= origin
        ]
        return s[origin:], [x for x in t if x[0] >= origin], action, valid

    a, t, e, clean_a = data(left)
    b, u, f, clean_b = data(right)
    step, col, peak, wall, prop, changed = _diff(a, b, 64, 63)
    k, j, target, wall_ns, drives, drive_changes = _diff(t, u, 24, 3)
    index = next(
        (n for n, (x, y) in enumerate(zip(e, f, strict=False)) if x != y), min(len(e), len(f))
    )
    mismatched = [int(rows[index][1]) for rows in (e, f) if index < len(rows)]
    event_step = min(mismatched, default=None)
    return dict(
        states_equal=step is None,
        ticks_equal=k is None,
        events_equal=e == f,
        equal=clean_a and clean_b and step is None and k is None and e == f,
        first_step=step,
        first_col=col,
        max_abs=peak,
        propagation=prop,
        differing_states=changed,
        wall_solve_max_delta_ms=wall,
        first_tick_step=k,
        first_tick_col=j,
        tick_max_abs=target,
        tick_propagation=drives,
        differing_ticks=drive_changes,
        wall_drive_max_delta_ns=wall_ns,
        first_event_step=event_step,
        first_event_index=index if e != f else None,
        left_frames=len(a),
        right_frames=len(b),
        left_events=len(e),
        right_events=len(f),
    )
