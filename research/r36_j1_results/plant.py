"""Vectorized checks against original actuator, trajectory and contact streams."""

from __future__ import annotations

import math

import numpy as np

from .audit_io import check
from .measure import END, first, ms, states


def efforts(folder, origin, events, markers, commands, phase):
    raw = states(folder)
    ticks = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape(-1, 24)
    check(np.isfinite(ticks).all(), "nonfinite tick")
    mask = ticks[:, 0] >= origin
    tick = ticks[mask]
    k = tick[:, 0].astype(int)
    check(
        len(tick)
        and min(np.diff(k), default=1) > 0
        and np.array_equal(k, tick[:, 0])
        and np.array_equal(raw[k, 3], tick[:, 2]),
        "drive grid",
    )
    marks = {(int(m["step"]), m["event"]) for m in markers if m["step"] != "END"}
    hold = [j for j, label in marks if label == "HOLD"]
    check(len(hold) <= 1, "ambiguous hold")
    goal = tick[:, 12:24].copy()
    latched = k >= (hold[0] if hold else len(raw))
    goal[latched, :6] = raw[hold[0], 27:33] if hold else 0.0
    goal[latched, 6:] = 0.0
    check(
        (raw[k, 2] == np.where(latched, 3, 2)).all() and np.array_equal(tick[:, 3] > 0, ~latched),
        "mode/latch mismatch",
    )
    # The target is cast to float32 before each joint servo, not the state.
    diff = goal.astype("<f4").astype("<f8") - raw[k, 27:39]
    force = diff[:, :6] * [40, 70, 70, 25, 25, 25] + diff[:, 6:] * [3, 15, 15, 2, 2, 2]
    limits = np.array([27, 27, 27, 7, 7, 7])
    arm = float(np.max(np.abs(raw[k, 39:45] - np.clip(force, -limits, limits))))
    app = np.full(len(raw) - origin, 0.044)
    jaw = app.copy()
    for e in events:
        if e["event"] == "grip":
            app[int(e["step"]) - origin :] = float(e["grip"])
    post = raw[origin:]
    app[post[:, 7].astype(int) & 4 != 0] = 0.044
    prev = 0.044
    for i, x in enumerate(app):
        prev += min(0.00028, max(-0.00028, x - prev))
        jaw[i] = prev
    q = raw[origin - 1 : -1, 45:47]
    vel = (q - raw[origin - 2 : -2, 45:47]) / 0.002
    f = np.clip(800 * (jaw[:, None] - q) - 15 * vel, -8, 8)
    grip = float(np.max(abs(f - post[:, 47:49])))
    check(arm < 1e-8 and grip < 1e-8, "PD effort mismatch")
    actor_steps = np.diff(ticks[:, 4], prepend=ticks[0, 4])[mask]
    check(
        np.array_equal(actor_steps, tick[:, 1].astype(int) % 4 == phase)
        and np.array_equal(np.diff(ticks[:, 2], prepend=ticks[0, 2])[mask], ~latched),
        "RL phase or active solve count",
    )
    jump = np.flatnonzero(np.diff(tick[:, 4]) > 0) + 1
    actor = k[jump[(raw[k[jump], 7].astype(int) & 8) > 0]]
    accepted = set()
    for c in commands:
        op = c["rx"]
        if not c["accepted"]:
            continue
        step = origin + 5 * c["rx_tick"]
        j = int(np.searchsorted(k, step))
        check(k[j] == step and step not in accepted, "simultaneous writes")
        accepted.add(step)
        if op in ("submit", "cancel", "release"):
            tag = {"submit": "intent", "cancel": "cancel", "release": "HOLD"}[op]
            check((step, tag) in marks and c["drive_ms"] == 2 * (step - origin), "no active target")
            if op != "release":
                t = tick[j]
                duration = c["payload"][3] if op == "submit" else 0.0
                check(
                    t[6] == (51 if op == "submit" else 1)
                    and t[7] == t[5] == raw[step, 1]
                    and abs(t[8] - raw[step, 1] - duration) < 1e-8,
                    "target duration",
                )
        if op == "grip":
            check(c["proxy_ms"] == 2 * (step - origin) and not int(raw[step, 7]) & 4, "jaw proxy")
        if op == "walk":
            nxt = next(
                (
                    origin + 5 * v["rx_tick"]
                    for v in commands
                    if v["cid"] > c["cid"] and v["rx"] in ("walk", "cancel", "release")
                ),
                len(raw),
            )
            z = actor[np.searchsorted(actor, step, side="right")]
            check(
                (step, "walk_start") in marks
                and z <= nxt
                and c["proxy_ms"] == 2 * (z - origin)
                and raw[z, 1] < raw[step, 1] + c["payload"][3] - 1e-6,
                "actor opportunity",
            )
    return dict(
        arm_residual_Nm=arm,
        gripper_residual_N=grip,
        control_cycles=len(tick),
        actor_updates=int(actor_steps.sum()),
        solve_updates=int((~latched).sum()),
    )


def anchors(raw, origin, events, markers):
    anchors = {}
    width = 0.044
    for e in events:
        k = int(e["step"])
        if e["event"] == "grip":
            after = float(e["grip"])
            if width < 0.020 and after >= 0.035 and raw[k, 50] > 0.45:
                anchors.setdefault("release_b", k - origin)
            width = after
        elif e["event"] == "walk" and raw[k, 59] == 3 and raw[k, 51] > 0.54:
            anchors.setdefault("carry_walk_start", k - origin)
    for m in markers:
        if m["event"] in ("walk_end", "cancel_walk"):
            k = int(m["step"])
            old = raw[k - 1]
            w, x, y, z = old[11:15]
            imu = old[9] - 0.05114 * (x * y + w * z) + 0.08464 * (y * z - w * x)
            yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
            if imu > 0.45 or abs(yaw) > 1.05:
                anchors.setdefault("walk_stop_b", k - origin)
    return anchors


def perturbations(folder, cell, events, markers, attempts, logged):
    raw = states(folder)
    origin = cell["origin_step"]
    actual = anchors(raw, origin, events, markers)
    s = raw[origin:]
    n = len(s)
    bitmask = np.zeros(n, dtype=int)
    check(np.all((raw[:origin, 7].astype(int) & 7) == 0), "unplanned pre-origin push")
    out = []
    if logged is None:
        logged = [None] * len(cell["disturbances"][1:])
    for line, stored in zip(cell["disturbances"][1:], logged, strict=True):
        _, trigger, offset, count, kind, *extra = line.split()
        x = actual.get(trigger)
        on = int(offset)
        length = int(count)
        wrench = kind == "WRENCH"
        body = extra[0] if wrench else "gripper"
        a = min(n, x + max(on, 1)) if x is not None else n
        b = min(n, x + on + length) if x is not None else n
        bitmask[a:b] |= 1 if wrench else 4
        dose = max(0, min(b, END) - a)
        if stored is not None:
            check(
                (x + origin if x is not None else None) == stored["anchor_step"]
                and b - a == stored["active_steps"]
                and dose == stored["task_steps"],
                "exposure mismatch",
            )
        item = dict(
            trigger=trigger,
            anchor_ms=ms(x),
            body=body,
            kind=kind,
            configured_steps=length,
            configured_offset=on,
            actual_steps=b - a,
            within_42=dose,
            on_ms=ms(a) if b > a else None,
            off_ms=ms(b) if b > a else None,
            nominal_y_Ns=float(extra[2]) * 0.002 * dose if wrench else None,
        )
        if trigger == "release_b" and x is not None and x < END:
            release = next(v for v in attempts if v["open_ms"] == ms(x))
            limit = release["cutoff_ms"] // 2
            lo = min(a, limit)
            hi = min(b, limit)
            contact = s[:, 59] != 0
            b_table = s[:, 61].astype(int) & 4 != 0
            rises = contact & ~np.r_[False, contact[:-1]]
            start = release["detach_ms"]
            repad = first(rises, max(lo, start // 2) if start is not None else None, hi)
            first_loss = first(~b_table, lo, limit)
            first_return = first(b_table, first_loss, limit)
            after = first(rises, max(hi, start // 2) if start is not None else None, limit)
            change = cell["template"] == "F4"
            item.update(
                release_goal_version=2 if change and x >= 5300 else 1,
                onset_goal_version=2 if change and a >= 5300 else 1,
                b_loss_until_close_ms=ms(first_loss),
                b_return_until_close_ms=ms(first_return),
                b_off_until_close_ms=2 * int((~b_table[lo:limit]).sum()),
                repad_after_force_ms=ms(after),
                pad_after_force_ms=2 * int(contact[hi:limit].sum()),
                object_y_at_onset_mm=1000 * float(s[lo, 50]) if lo < limit else None,
                object_y_before_close_mm=1000 * float(s[limit - 1, 50]) if lo < limit else None,
                onset_pad=bool(contact[a]) if a < limit else None,
                ongoing_at_onset=bool(contact[a - 1] and contact[a]) if a < limit else None,
                early_recontact=bool(start is not None and rises[start // 2 : lo].any()),
                pad_during_ms=2 * int(contact[lo:hi].sum()),
                repad_during_ms=ms(repad),
                b_loss_during_ms=ms(first(~b_table, lo, hi)),
                normal_during_Ns=float(s[lo:hi, 60].sum()) * 0.002,
                passive_end_ms=ms(limit),
            )
            if hi > lo:
                item.update(
                    y_drift_during_mm=float(s[hi - 1, 50] - s[lo, 50]) * 1000,
                    max_speed_during_mm_s=float(np.linalg.norm(s[lo:hi, 56:59], axis=1).max())
                    * 1000,
                )
        out.append(item)
    check(np.array_equal(bitmask, s[:, 7].astype(int) & 7), "disturbance mask")
    return out


def offline_steps(folder, cell, receivers):
    """Measurements for the stopped prefix only. Not an execution receipt.

    Unlike the online checker there is no EOF. Require original accepted
    events with a drive row. efforts() checks their markers and measured PD.
    """
    raw = states(folder)
    ticks = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape(-1, 24)
    cycles = ticks[:, 0].astype(int)
    options = cycles[1:][np.diff(ticks[:, 4]) > 0]
    transitions = options[(raw[options, 7].astype(int) & 8) != 0]
    out = {}
    check(
        (folder / "causal.json").exists() is False and cell["template"] == "F2",
        "not the interrupted F2 trace",
    )
    for e in receivers:
        step = int(e["step"])
        op = e["event"]
        check(
            op in ("submit", "cancel", "walk", "grip") and step in cycles,
            "unsupported protection-prefix event",
        )
        k = (
            int(transitions[np.searchsorted(transitions, step, side="right")])
            if op == "walk"
            else step
        )
        direct = op in ("submit", "cancel")
        out[e["id"]] = dict(
            rx_tick=int(e["tick"]),
            event=op,
            accepted=True,
            apply_step=k,
            first_drive_step=k if direct else None,
            proxy_step=None if direct else k,
            level="drive" if direct else "inferred",
            crossed_update=False,
        )
    return out
