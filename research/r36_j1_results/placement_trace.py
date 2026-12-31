"""Post-stop, observational contrasts only. No engine, policy updates or replay writes.

Separate the information available at a proposal/write check from solver
knots, contact and motion revealed after dispatch. None of these quantities
are inputs to the frozen pilot or a substitute for the independent judge.
"""

from __future__ import annotations

import math

import numpy as np

from .audit_io import check
from .measure import goals, states
from .mechanisms import FEEDBACK
from .review.geometry import Geometry


def inclination(q):
    """Degrees between local +Z of the 36 x 36 x 44 mm parcel and world up."""
    w, x, y, z = q
    check(abs(w * w + x * x + y * y + z * z - 1) < 1e-7, "invalid cube quaternion")
    return math.degrees(math.acos(np.clip(1 - 2 * (x * x + y * y), -1, 1)))


def signal(previous, current, frames):
    """Only released packets and currently visible raw body fields.

    No receiver, solver, object truth, future frames or incident labels here.
    previous includes only descent proposals since the last close. Use
    strictly newer non-stale active-ID appearances as a selection proxy.
    The first visible TCP is a deliberately imperfect proxy for the anchor.
    """
    gate = current["check"]
    check(len(frames) == gate + 1 and all(q["check"] < gate for q in previous), "noncausal input")
    issued = [q for q in previous if q["state"] == "sent"]
    seen = []
    for q in issued:
        if any(
            f[4] == 2
            and f[5] == q["epoch"] == current["epoch"]
            and f[6] == q["cid"]
            and not f[29]
            and 0 <= f[1] - f[2] <= 0.025
            for f in frames[q["check"] + 1 :]
        ):
            seen.append(q)

    def margin(commands):
        if not commands:
            return None
        return 1000 * math.fsum(
            [
                frames[commands[0]["propose"]][10],
                *[q["payload"][2] for q in commands],
                current["payload"][2],
                -frames[gate][10],
            ]
        )

    return dict(
        at_check_tcp_mm=1000 * frames[gate][10],
        all_sent_count=len(issued),
        prior_active_count=len(seen),
        proposed_margin_mm=margin(previous),
        sent_margin_mm=margin(issued),
        proxy_margin_mm=margin(seen),
        prior_ids=[q["cid"] for q in seen],
    )


def descent_view(record, choices, cell, commands, inputs, frames):
    """Recompute visible object error and the H1 height criterion at decisions."""
    tagged = {i["tick"]: i for i in record["policy"]["decisions"] if i["point"] == "D2_pre_release"}
    by_t = {q["propose"]: q for q in commands if q["phase"] == "DESCEND_PLACE"}
    choice = {q["tick"]: q for q in choices if q["point"] == "D2"}
    out = []
    for t in sorted(set(by_t) | set(tagged) | set(choice)):
        meta = record["vision"][t]
        src = meta["source_tick"]
        view = inputs[t]
        goal = goals(cell["template"])[-1 if t >= 1060 else 0][1]
        given = 1000 * math.dist(goal, view[30:32])
        observed = 1000 * math.dist(goal, frames[src][30:32])
        present = 1000 * math.dist(goal, frames[t][30:32])
        zerr = abs(view[10] - 0.530) * 1000
        row = tagged.get(t)
        cmd = by_t.get(t)
        if row and "obj_err_mm" in row:
            check(abs(row["obj_err_mm"] - given) <= 0.00501, "D2 projection")
        out.append(
            dict(
                tick=t,
                source_tick=src,
                age_ms=round(meta["vision_age_ms"], 7),
                cid=cmd["cid"] if cmd else None,
                command_state=cmd["state"] if cmd else None,
                rx=cmd["rx"] if cmd else None,
                decision=row["choice"] if row else None,
                selector=choice[t]["action"] if t in choice else None,
                proposed_dz_mm=cmd["payload"][2] * 1000 if cmd else None,
                view_tcp_mm=view[10] * 1000,
                view_xy_mm=given,
                visible_z_error_mm=zerr,
                within_h1_z=zerr <= 6.5,
                within_h1_xy=given <= 9,
                actual_xy_at_source_mm=observed,
                actual_xy_at_decision_mm=present,
                cube_inclination_deg=inclination(frames[t][48:52]),
                tcp_minus_cube_z_mm=(view[10] - frames[t][32]) * 1000,
                estimated_support=int(view[37]),
                recorded_support=int(frames[t][37]),
                recorded_pads=int(frames[t][36]),
                recorded_normal_N=frames[t][44],
            )
        )
    return out


def add_context(base, folder, cell, commands, record, inputs, choices, attempts, places, refs):
    geo = Geometry(base / "research/r34/scenes/scene_two_station.xml")
    x = states(folder)[cell["origin_step"] :]
    feedback = list(FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()))
    view = descent_view(record, choices, cell, commands, inputs, feedback)
    refs_by_id = {q["cid"]: q for q in refs}
    by_id = {q["cid"]: q for q in commands}
    signal_log = prewrite(commands, feedback)
    signs = {it["cid"]: it for it in signal_log}
    close_info = close_diagnostic(commands, inputs, record)
    for episode in places:
        att = attempts[episode["attempt"] - 1]
        start = att["close_ms"]
        opened = episode["open_ms"]
        close = start // 2
        first = by_id[episode["first_down"]]
        last = by_id[episode["last_down"]]
        up = by_id[episode["retreat"]]
        d = [
            q
            for q in commands
            if q["phase"] == "DESCEND_PLACE" and start <= 10 * q["propose"] < opened
        ]
        down = [q for q in d if q["accepted"]]
        check(
            first == down[0] and last == down[-1] and all(k["op"] == "submit" for k in d),
            "placement split",
        )
        # All prior proposals irrespective of acceptance. Watch this same
        # check only on the packet subsequently found to bind the first spline.
        fields = signal(d, up, feedback[: up["check"] + 1])
        check(
            all(signs[up["cid"]][k] == v for k, v in fields.items()),
            "selection used a future observation",
        )
        release = next(q for q in commands if q["rx"] == "grip" and q["rx_tick"] * 10 == opened)
        before_open = signs[release["cid"]]
        labels = [k["cid"] for k in down]
        check(fields["prior_ids"] == labels, "prior visible IDs disagree with later actual effects")
        j = episode["retract_ms"] // 2
        end = min(j + 79, len(x))
        gaps = [geo.wrist(row[15:18], row[18:27].reshape(3, 3))[0] for row in x[j:end]]
        next_k = next(
            (5 * q["rx_tick"] for q in commands if q["cid"] > up["cid"] and q["accepted"]), len(x)
        )
        full_gaps = [geo.wrist(row[15:18], row[18:27].reshape(3, 3))[0] for row in x[j:next_k]]
        o = opened // 2
        verify = (episode["verify_ms"] or att["cutoff_ms"]) // 2
        control = refs_by_id[up["cid"]]
        check(control["step"] == j + cell["origin_step"], "wrong retraction")

        def separation(row):
            return float(row[17] - row[51]) * 1000

        def horizontal(row):
            return math.dist(row[15:17], row[49:51]) * 1000

        first_down = episode["first_descent_ms"] // 2
        last_down = refs_by_id[last["cid"]]["task_ms"] // 2
        hold = x[last_down : o + 1]
        episode.update(
            **fields,
            **(close_info if episode["attempt"] == 2 else {}),
            open_check_ms=10 * before_open["tick"],
            open_proxy_margin_mm=before_open["proxy_margin_mm"],
            open_max_z_margin_mm=episode["retract_from_mm"] + 140 - float(x[o, 17]) * 1000,
            gate_ms=10 * up["check"],
            gate_lead_to_bind_ms=episode["retract_ms"] - 10 * up["check"],
            tcp_cube_xy_close_mm=horizontal(x[close]),
            tcp_cube_z_close_mm=separation(x[close]),
            cube_angle_close_deg=inclination(x[close, 52:56]),
            cube_angle_first_descent_deg=inclination(x[first_down, 52:56]),
            cube_angle_at_open_deg=inclination(x[o, 52:56]),
            cube_angle_before_next_deg=inclination(x[att["cutoff_ms"] // 2 - 1, 52:56]),
            tcp_cube_z_first_descent_mm=separation(x[first_down]),
            tcp_cube_z_at_open_mm=separation(x[o]),
            cube_z_at_close_mm=float(x[close, 51]) * 1000,
            z_at_open_mm=float(x[o, 17]) * 1000,
            last_descent_to_open_ms=2 * (o - last_down),
            support_samples_last=int(((hold[:, 61].astype(int) & 4) != 0).sum()),
            n_last=len(hold),
            support_until_retract_ms=2 * int(((x[first_down:j, 61].astype(int) & 4) != 0).sum()),
            clear_to_verify_ms=2 * (verify - j),
            dz_pre_retract_mm=float(x[j, 17] - x[o, 17]) * 1000,
            last_z_at_154ms_mm=float(x[j + 77, 17]) * 1000 if j + 77 < len(x) else None,
            change_at_154ms_mm=float(x[j + 77, 17] - x[j, 17]) * 1000 if j + 77 < len(x) else None,
            wrist_bind_mm=float(gaps[0]),
            wrist_min_observed_mm=float(min(gaps)),
            wrist_154ms_mm=float(gaps[77]) if len(gaps) > 77 else None,
            wrist_min_before_next_mm=float(min(full_gaps)),
            wrist_min_after_ms=2 * int(np.argmin(full_gaps)),
            wrist_end_ms=(end - j - 1) * 2,
            prior_end_match=all(
                refs_by_id[k]["anchor_reset_mm"] < 1e-8 for k in [*labels[1:], up["cid"]]
            ),
            sign_proxy=fields["proxy_margin_mm"] < 0 < episode["retract_delta_mm"],
        )
    return view, signal_log


def prewrite(commands, frames):
    """Feed/command prefix screen. No future IDs, acceptance fields or task outcomes.

    At open test a generous +140 mm step in Z (the full G1 norm limit);
    at a RETRACT proposal test its own step, until a prior retract is seen.
    Both have an unknown reference offset. This is descriptive, not a veto.
    """
    result = []
    previous = []
    retreat = []
    fields = ("propose", "check", "cid", "epoch", "phase", "payload")
    for q in commands:
        packet = {k: q[k] for k in fields}
        t = packet["check"]
        if q["phase"] == "DESCEND_PLACE":
            previous.append(dict(packet, state=q["state"]))
            continue
        if q["phase"] not in ("RETRACT", "RELEASE"):
            previous = []
            retreat = []
            continue
        if not previous:
            continue
        current = frames[: t + 1]
        is_open = q["phase"] == "RELEASE"
        if is_open:
            check(q["op"] == "grip" and q["payload"][0] >= 0.035, "non-opening RELEASE")
            packet["payload"] = (0, 0, 0.140)
        else:
            check(q["op"] == "submit", "unrecognized RETRACT")
            if retreat and signal(retreat, packet, current)["prior_ids"]:
                continue
            retreat.append(dict(packet, state=q["state"]))
        margins = signal(previous, packet, current)
        result.append(
            dict(
                cid=q["cid"],
                phase=q["phase"],
                tick=t,
                fixed_or_proposed_dz_mm=1000 * packet["payload"][2],
                **margins,
            )
        )
    return result


def close_diagnostic(commands, inputs, record):
    """G1 geometry and reason for the hand-off into REGRASP_B_CLOSE."""
    by_phase = {phase: t for t, phase in record["policy"]["trace"]}
    if "REGRASP_B_CLOSE" not in by_phase:
        return {}
    open_cmd = [q for q in commands if q["phase"] == "REGRASP_B_OPEN" and q["state"] == "sent"]
    desc = [q for q in commands if q["phase"] == "REGRASP_B_DESCEND" and q["state"] == "sent"]
    check(len(open_cmd) == 1 and desc, "unexpected number of B regrasp starts")
    t0 = open_cmd[0]["propose"]
    t = by_phase["REGRASP_B_CLOSE"]
    f = inputs[t0]
    side = abs(math.cos(math.radians(inclination(f[48:52])))) < 0.55
    target = min(0.538, max(0.530, f[32] + (0.011 if side else 0.009)))
    start = inputs[desc[0]["propose"]]
    # Verify the visible target against all actual vertical step payloads.
    for c in desc:
        sample = inputs[c["propose"]]
        dz = (target - sample[10]) * 1.45
        vx, vy = f[30] - sample[8], f[31] - sample[9]
        co, si = math.cos(sample[42]), math.sin(sample[42])
        ex, ey = co * vx + si * vy, -si * vx + co * vy
        span = math.hypot((2.80 if ex >= 0 else 1.80) * ex, 2.65 * ey, dz)
        check(
            abs(c["payload"][2] - dz * min(1.0, 0.14 / max(span, 1.0e-15))) < 1.0e-11,
            "regrasp height",
        )
    at = inputs[t]
    error_mm = 1000 * math.dist(at[8:11], (*f[30:32], target))
    check(error_mm <= 6 or len(desc) == 6, "close without threshold or cap")
    return dict(
        reset_grasp_tick=t0,
        grasp_source_z_mm=1000 * f[32],
        grasp_side=side,
        grasp_goal_z_mm=1000 * target,
        start_z_mm=1000 * start[10],
        descend_count=len(desc),
        close_phase_tick=t,
        close_error_mm=error_mm,
        close_z_error_mm=1000 * (at[10] - target),
        close_euclidean_ok=error_mm <= 6,
        close_cap_only=error_mm > 6 and len(desc) == 6,
    )
