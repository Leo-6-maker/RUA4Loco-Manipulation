"""Post-hoc target-space diagnostics. Do not supply any result to a selector."""

from __future__ import annotations

import math

import numpy as np

from .audit_io import check
from .measure import END, first, ms, states


def ribbons(folder, cell, cmds):
    """Match each solver bind against the exact receiver, target knots and drive log.

    targets.csv omits carry tracking. The R34 source emits one initial anchor,
    one knot per CANCEL and 51 per accepted submit. Work in recorded order.
    """
    raw = states(folder)
    origin = cell["origin_step"]
    knots = np.loadtxt(folder / "targets.csv", dtype=float, delimiter=",", skiprows=1, ndmin=2)
    ticks = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape(-1, 24)
    check(
        knots.shape[1] == 8 and np.isfinite(knots).all() and knots[0, 0] < raw[origin, 1], "reset"
    )
    offset = 1
    entries = []
    for cmd in cmds:
        if cmd["rx"] not in ("submit", "cancel"):
            continue
        submit = cmd["rx"] == "submit"
        count = 51 if submit else 1
        curve = knots[offset : offset + count]
        k = origin + cmd["rx_tick"] * 5
        ix = int(np.searchsorted(ticks[:, 0], k))
        drive = ticks[ix]
        check(
            len(curve) == count
            and drive[0] == k
            and drive[6] == count
            and drive[7] == drive[5] == curve[0, 0] == raw[k, 1]
            and drive[8] == curve[-1, 0]
            and np.array_equal(drive[9:12], curve[-1, 1:4]),
            "target/drive identity",
        )
        offset += count
        if not submit:
            continue
        dx, dy, dz, duration = cmd["payload"]
        t = np.arange(51) / 50.0
        try_xyz = curve[0, 1:4] + (t**3 * (10 - 15 * t + 6 * t**2))[:, None] * [dx, dy, dz]
        check(
            np.allclose(curve[:, 1:4], try_xyz, rtol=0, atol=2e-14)
            and np.allclose(curve[:, 0], raw[k, 1] + t * duration, rtol=0, atol=2e-14),
            "spline reconstruction",
        )
        endpoint = curve[-1, 1:4]
        anchor = curve[0, 1:4]
        start = raw[k, 15:18]
        prev_end = ticks[ix - 1, 9:12]
        p = k - origin
        # The first bind after active carrying may use an immediately preceding
        # tracked anchor. Record differences explicitly rather than assume.
        row = dict(
            cid=cmd["cid"],
            phase=cmd["phase"],
            tick=cmd["rx_tick"],
            step=k,
            task_ms=2 * p,
            proposed=cmd["propose"],
            write_check=cmd["check"],
            span_ms=1000 * duration,
            start_z_mm=float(start[2] * 1000),
            anchor_z_mm=float(anchor[2] * 1000),
            prior_end_z_mm=float(prev_end[2] * 1000),
            anchor_reset_mm=1000 * math.dist(anchor, prev_end),
            end_z_mm=float(endpoint[2] * 1000),
            dz_mm=1000 * dz,
            gap_z_mm=float((start[2] - anchor[2]) * 1000),
            z_headroom_mm=float((endpoint[2] - start[2]) * 1000),
            trajectory_end_below_table=bool(endpoint[2] < 0.5),
            first_156ms_observed=k + 78 < len(raw),
            measured_z_156ms_mm=float(raw[k + 78, 17] * 1000) if k + 78 < len(raw) else None,
            max_obs_step=min(k + 78, len(raw) - 1),
            measured_z_change_up_to_156ms_mm=float(
                (raw[min(k + 78, len(raw) - 1), 17] - start[2]) * 1000
            ),
            x_mm=float(start[0] * 1000),
            y_mm=float(start[1] * 1000),
            anchor_x_mm=float(anchor[0] * 1000),
            anchor_y_mm=float(anchor[1] * 1000),
            end_x_mm=float(endpoint[0] * 1000),
            end_y_mm=float(endpoint[1] * 1000),
        )
        entries.append(row)
    check(offset == len(knots), "orphaned targets")
    return entries


def placements(folder, cell, cmds, attempts, record, safety_ms):
    origin = cell["origin_step"]
    x = states(folder)[origin : origin + END]
    all_refs = ribbons(folder, cell, cmds)
    trace = record["policy"]["trace"]
    episodes = []
    for a in attempts:
        close = a["close_ms"]
        opened = a["open_ms"]
        cutoff = a["cutoff_ms"]
        if opened is None:
            continue
        down = [
            e for e in all_refs if e["phase"] == "DESCEND_PLACE" and close <= e["task_ms"] < opened
        ]
        up = [e for e in all_refs if e["phase"] == "RETRACT" and opened < e["task_ms"] < cutoff]
        for e in down + up:
            e["attempt"] = a["attempt"]
        if not down or not up:
            continue
        u = up[0]
        j = u["task_ms"] // 2
        verify = next(
            (
                10 * t
                for t, state in trace
                if state == "VERIFY_TERMINAL" and u["task_ms"] <= 10 * t < cutoff
            ),
            None,
        )
        right = (verify if verify is not None else cutoff) // 2
        check(right > j, "invalid retraction interval")
        inz = x[j:right, 17]
        sxy = x[j:right, 15:17]
        towards = x[j:right, 49:51]
        # Physical separation, supplied as diagnostics rather than new pass criteria.
        reach = first(np.linalg.norm(x[:, 15:18] - x[:, 49:52], axis=1) >= 0.08, j, right)
        line = dict(
            attempt=a["attempt"],
            station=a["station"],
            open_ms=opened,
            detach_ms=a["detach_ms"],
            recovered=a["attempt"] > 1,
            descents=len(down),
            negative_z=sum(i["dz_mm"] < 0 for i in down),
            first_down=down[0]["cid"],
            last_down=down[-1]["cid"],
            retreat=u["cid"],
            first_descent_ms=down[0]["task_ms"],
            retract_ms=u["task_ms"],
            verify_ms=verify,
            first_tcp_obj_80mm_ms=ms(reach),
            release_xy_mm=a["open_xy_mm"],
            first_anchor_z_mm=down[0]["anchor_z_mm"],
            total_command_z_mm=math.fsum(r["dz_mm"] for r in down),
            total_measured_z_mm=u["start_z_mm"] - down[0]["start_z_mm"],
            retract_from_mm=u["anchor_z_mm"],
            retract_delta_mm=u["dz_mm"],
            retract_to_mm=u["end_z_mm"],
            tcp_rx_z_mm=u["start_z_mm"],
            start_gap_mm=u["gap_z_mm"],
            up_target_margin_mm=u["z_headroom_mm"],
            up_ends_lower=bool(u["dz_mm"] > 0 and u["z_headroom_mm"] < 0),
            first_ends_below_table=u["trajectory_end_below_table"],
            max_anchor_reset_mm=max(r["anchor_reset_mm"] for r in [*down[1:], u]),
            lowest_tcp_mm=float(min(inz) * 1000),
            lowest_ms=ms(j + int(np.argmin(inz))),
            min_xy_to_object_mm=float(np.linalg.norm(sxy - towards, axis=1).min() * 1000),
            terminal_tcp_z_mm=float(inz[-1]) * 1000,
            motion_early_mm=u["measured_z_change_up_to_156ms_mm"],
            early_observed_ms=2 * (u["max_obs_step"] - u["step"]),
            stop_on_retreat=safety_ms is not None and u["task_ms"] <= safety_ms <= 2 * right,
            endpoint_reached_time=bool(u["task_ms"] + u["span_ms"] <= 2 * right),
        )
        episodes.append(line)
    return all_refs, episodes


def cost(folder, cell, r, facts):
    triggers = [
        row["tick"]
        for row in r["policy"]["decisions"]
        if row["point"] in ("D3_recover_b", "D3_recover_a")
        or (row["point"] == "H2_selector" and row["choice"] in ("ARM", "BASE"))
    ]
    check(len(triggers) == r["policy"]["recovery_attempts"], "unmatched recovery")
    start = min(triggers) * 5 if triggers else None
    trace = r["policy"]["trace"]
    verify = [10 * t for t, phase in trace if phase == "VERIFY_TERMINAL"]
    phase_ms = [10 * t for t, phase in trace if phase == "RETRACT"]
    last_exit = verify[-1] if verify and phase_ms and verify[-1] > phase_ms[-1] else None
    finish = r["policy"]["done_tick"]
    origin = cell["origin_step"]
    end = min(finish * 5, facts["observed"]) if finish >= 0 else facts["observed"]
    if start is None:
        path = 0.0
    else:
        path = float(
            np.linalg.norm(
                np.diff(states(folder)[origin + start : origin + end, 8:10], axis=0), axis=1
            ).sum()
        )
    return dict(
        recovery_start_ms=ms(start),
        recovery_ms=0 if start is None else ms(end - start),
        recovery_path_m=path,
        first_retract_exit_ms=verify[0] if verify else None,
        last_retract_exit_ms=last_exit,
        terminal_observation_ms=end * 2,
    )
