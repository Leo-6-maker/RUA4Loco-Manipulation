"""Post-handoff body/arm kinematics, executed placement and withdrawal costs."""

import json
import math
import sys
from pathlib import Path

import numpy as np

from research.r35b.b3 import hold
from research.r36_j1_results import measure
from research.r37.records import check, csvfile, data, rows, sha

from .design import REPORT, matrix, target
from .recount import DONE


def decomposition(s, h, k):
    """Pair site k with base qpos k-1 as in R35-B. Bound sensitivity to a 2 ms shift."""

    def frame(j, lag):
        raw, base = s[j], s[j - lag]
        return base[8:11], hold.rotation(base[11:15]), raw[15:18], raw[18:27], base[49:52]

    def parts(lag):
        return hold.components(frame(h, lag), frame(k, lag))

    x = parts(1)
    return dict(
        tcp_z_delta_mm=x["tcp_z_mm"],
        base_z_mm=x["base_z_mm"],
        body_rotation_mm=x["base_turn_z_mm"],
        local_arm_mm=x["arm_z_mm"],
        arm_same_row_mm=parts(0)["arm_z_mm"],
        arm_two_row_mm=parts(2)["arm_z_mm"],
    )


def handoff(name, arm, folder, origin):
    """Audit only the common 120 samples, including the original R37 refusals."""
    raw = measure.states(folder)
    events = rows(folder / "events.csv")
    step = int(events[-1]["step"])
    check(
        events[-1]["event"] == "release" and (raw[step:, 2] == 3).all() and raw[step - 1, 2] == 2,
        "HOLD entry",
    )
    ticks = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape(-1, 24)
    use = ticks[(ticks[:, 0] >= step) & (ticks[:, 0] < step + 120)]
    check(len(use) == 48 and (use[:, 3] == 0).all() and use[0, 0] == step, "latch ticks")
    latch = tuple(raw[step, 27:33]) + (0.0,) * 6
    error = max(hold.arm_error(raw[int(x[0])], latch) for x in use)
    check(error < 1e-8, "PD inference")
    z = raw[step : step + 120]
    return dict(
        case=name,
        arm=arm,
        k=step,
        release_ms=2 * (step - origin),
        rows=len(z),
        force_before_Nm=math.hypot(*raw[step - 1, 39:45]),
        force_at_Nm=math.hypot(*z[0, 39:45]),
        force_last_Nm=math.hypot(*z[-1, 39:45]),
        latch_max_error_Nm=error,
        stale_u_max_error_at_switch_Nm=hold.arm_error(z[0], use[0, 12:24]),
        delta_joint_norm_rad=math.dist(z[-1, 27:33], z[0, 27:33]),
        object_motion_mm=1000 * float(np.linalg.norm(z[:, 49:52] - z[0, 49:52], axis=1).max()),
        pad_any=bool((z[:, 59] > 0).any()),
        table_all=bool((z[:, 61].astype(int) & 4 != 0).all()),
        **decomposition(raw, step, step + 119),
        state_sha256=sha(folder / "states.bin"),
    )


def hold_costs(key, s, origin, r):
    h = int(r["release_step"])
    check(
        h + 120 == int(r["old_end"])
        and s[h, 2] == 3
        and (s[h:, 2] == 3).all()
        and (s[h:, 3] == s[h, 3]).all(),
        "HOLD",
    )
    start = s[h]
    x = s[h:21000]
    z = 1000 * (x[:, 17] - start[17])
    first = measure.first(z <= -40)
    for label, i in [
        ("release", 0),
        ("old_last", 119),
        ("min_z", int(np.argmin(z))),
        ("deadline", len(x) - 1),
    ]:
        a = x[i]
        yield dict(
            key,
            event=label,
            absolute_step=origin + h + i,
            at_ms=(h + i) * 2,
            elapsed_ms=i * 2,
            first_drop_40mm_elapsed_ms=None if first is None else first * 2,
            tcp_z_mm=1000 * a[17],
            object_z_mm=1000 * a[51],
            tcp_object_mm=1000 * math.dist(a[15:18], a[49:52]),
            pad=int(a[59]),
            support=int(a[61]),
            joint_change_norm_rad=math.dist(a[27:33], start[27:33]),
            object_displacement_mm=1000 * math.dist(a[49:52], start[49:52]),
            **decomposition(s, h, h + i),
        )


def descend(key, s, commands, attempts):
    for a in attempts:
        if a["open_ms"] == "NA":
            continue
        o = int(a["open_ms"])
        q = [
            q
            for q in commands
            if q["phase"] == "DESCEND_PLACE"
            and q["accepted"] == "1"
            and q["op"] == "submit"
            and json.loads(q["payload"])[2] < 0
            and int(a["close_ms"]) < int(q["rx_tick"]) * 10 < o
        ]
        if not q:
            continue
        last = q[-1]
        i, j = int(last["rx_tick"]) * 5, o // 2
        inc = float(json.loads(last["payload"])[2]) * 1000
        tcp = (s[j, 17] - s[i, 17]) * 1000
        yield dict(
            key,
            attempt=a["attempt"],
            open_ms=o,
            detach_ms=a["detach_ms"],
            n_down=len(q),
            last_cid=last["cid"],
            last_drive_ms=last["drive_ms"],
            last_request_z_mm=inc,
            tcp_dz_to_open_mm=tcp,
            object_dz_to_open_mm=1000 * (s[j, 51] - s[i, 51]),
            tcp_response_fraction=tcp / inc,
            pre_open_b_fraction=float(np.mean(s[i:j, 61].astype(int) & 4 != 0)),
            pad_at_open=a["pad_at_open"],
            pad_force_at_open_N=a["force_open_N"],
            release_ok=a["valid_release"],
            retouch_ms=a["retouch_ms"],
            support_lag_from_open_ms=a["first_support_lag_ms"],
            b_at_detach=a["b_at_detach"],
            post_detach_xy_200ms=a["drift_200ms_mm"],
            post_detach_xy_1200ms=a["drift_1200ms_mm"],
        )


def vetoes(key, calls, feed):
    for i, v in enumerate(calls):
        if v["state"] != "withdrawn":
            continue
        w = next((q for q in calls[i + 1 :] if q["accepted"] == "1"), None)
        start = feed[int(v["propose"])]
        end = feed[int(v["check"])]
        check(not w or int(w["cid"]) > int(v["cid"]), "same withdrawn id")
        yield dict(
            key,
            cid=v["cid"],
            phase=v["phase"],
            propose=v["propose"],
            gate=v["check"],
            r0=v["r0"],
            r1=v["r1"],
            reason=v["reason"],
            speed0_mm_s=start[43] * 1000,
            speed1_mm_s=end[43] * 1000,
            settled0=int(start[45]),
            settled1=int(end[45]),
            busy0=int(start[7]),
            busy1=int(end[7]),
            next_accepted=(w or {}).get("cid"),
            next_phase=(w or {}).get("phase"),
            next_op=(w or {}).get("op"),
            renewed_after_ms=10 * (int(w["propose"]) - int(v["check"])) if w else None,
            received_after_ms=10 * (int(w["rx_tick"]) - int(v["check"])) if w else None,
            changed_payload=v["payload"] != w["payload"] if w else None,
        )


def main(dest):
    tails = []
    short = []
    actions = []
    veto = []
    for stage in DONE:
        root = target(stage)
        folder = REPORT / "groups" / stage
        cmds = rows(folder / "commands.csv")
        att = rows(folder / "attempts.csv")
        for c, row in zip(matrix(stage), rows(folder / "ledger.csv"), strict=False):
            p = root / c["run_id"]
            label = {k: c[k] for k in ("stage", "block_id", "arm", "order", "delay_ms")}
            files = data(root / f"checked-{c['order']:03d}.json")["files"]
            check(
                row["run_id"] == c["run_id"]
                and all(sha(p / k) == files[k] for k in ("feed.bin", "states.bin")),
                "case",
            )
            s = measure.states(p)[c["origin_step"] :]
            commands = [x for x in cmds if x["run_id"] == c["run_id"]]
            attempts = [x for x in att if x["run_id"] == c["run_id"]]
            feed = np.fromfile(p / "feed.bin", dtype="<f8").reshape(-1, 53)
            veto.extend(vetoes(label, commands, feed))
            if row["release_step"] != "NA":
                short.append(handoff(c["block_id"], c["arm"], p, c["origin_step"]))
                tails.extend(hold_costs(label, s, c["origin_step"], row))
            actions.extend(descend(label, s, commands, attempts))
    from .history import original

    for entry in rows(REPORT / "history/refusals.csv"):
        p, c, _, _ = original(entry["name"])
        short.append(handoff(entry["name"], entry["arm"], p, c["origin_step"]))
    csvfile(dest / "handoff_120.csv", short)
    csvfile(dest / "hold.csv", tails)
    csvfile(dest / "placement.csv", actions)
    csvfile(dest / "withdrawals.csv", veto)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
