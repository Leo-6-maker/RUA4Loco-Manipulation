"""Independent read-only reconstruction. No method, recovery, verdict or preview fields."""

import math
from collections import Counter, defaultdict
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import WS, require, rows, sha, write
from r17b_island import OLD
from review_sys0 import hand

from rua.evaluation.r1 import eligible, read_trial, trace
from rua.evaluation.r2 import table
from rua.studio.native import SCENE, NativeModel


def rotation(mount):
    matrix = np.empty(9)
    mj.mju_quat2Mat(matrix, np.roll(mount[3:], 1))
    return matrix.reshape(3, 3)


def decompose(first, last):
    a, b = first["mount"], last["mount"]
    r, s = rotation(a), rotation(b)
    arm0 = r.T @ (np.subtract(first["tcp"][:3], a[:3]))
    arm1 = s.T @ (np.subtract(last["tcp"][:3], b[:3]))
    # p1 - p0 = translation + (R1-R0)a0 + R1(a1-a0)
    parts = np.array([np.subtract(b[:3], a[:3]), (s - r) @ arm0, s @ (arm1 - arm0)]) * 1000
    world = np.subtract(last["tcp"][:3], first["tcp"][:3]) * 1000
    require(np.max(np.abs(parts.sum(axis=0) - world)) < 1e-8, "transform")
    return dict(
        world_z_mm=world[2],
        translation_z_mm=parts[0, 2],
        rotation_z_mm=parts[1, 2],
        arm_world_z_mm=parts[2, 2],
        local_z_mm=1000 * (arm1 - arm0)[2],
        xyz_mm=world.tolist(),
        components_mm=parts.tolist(),
    )


def old_c(model, dest):
    p = next(Path("../rua-loco-mani/outputs/E003").glob("*f1c29700"))
    report, fs = read_trial(p, model)
    r = report["motion"][0]
    raw = [f for f in fs if f["skill"] == "C_track"]
    valid = [f for f in raw if f["wall"] >= r["solver"] and eligible(f)]
    full = decompose(raw[0], raw[-1])
    active = decompose(valid[0], valid[-1])
    errors = np.array([math.dist(f["tcp"][:3], f["desired_pose"][:3]) * 1000 for f in valid])
    require(valid[-1] is raw[-1] and raw[len(raw) - len(valid)] is valid[0], "coverage")
    require(
        abs(full["world_z_mm"] - 12.57799143) < 1e-6
        and abs(active["world_z_mm"] - 5.6848736) < 1e-6,
        "progress",
    )
    write(
        dest / "E003_intervals.json",
        dict(
            run=p.name,
            scope="HISTORICAL_ONLY",
            file=sha(p / "sim.bin"),
            send=r["send"],
            solver=r["solver"],
            phase_frames=len(raw),
            matched_frames=len(valid),
            edges=[
                {k: f[k] for k in ("wall", "controller_time", "t", "tcp")}
                for f in (raw[0], valid[0], raw[-1])
            ],
            full=full,
            matched=active,
            excluded=decompose(raw[0], valid[0]),
            rms_mm=float(np.sqrt(np.mean(errors**2))),
            peak_mm=float(max(errors)),
            selection="UNKNOWN",
            C="FAILED",
        ),
    )


def linked(p):
    """Match the last successful bridge evaluation by exact command and source ordering."""
    br = table(p, "bridge")
    app = table(p, "sim2")
    incoming = {r[4]: r for r in app if r[3] == 8}
    commands = defaultdict(list)
    for r in br:
        commands[tuple(r[56:62])].append(r)
    rx = defaultdict(list)
    update = defaultdict(list)
    for collection, name in [(rx, "rx"), (update, "update")]:
        for x in table(p, name):
            collection[x[4]].append(x[1])
    out = {}
    for a in app:
        if a[3] != 9 or a[4] != 1 or a[5] not in incoming:
            continue
        rec = incoming[a[5]]
        matches = [r for r in commands[tuple(rec[8:14])] if r[1] <= rec[1] <= a[1]]
        if len(matches) != 1:
            continue
        r = matches[0]
        carried = any(t <= u <= r[1] for t in rx[r[6]] for u in update[r[6]])
        require(a[6] not in out, "ambiguous arm application counter")
        out[a[6]] = dict(
            bridge_index=int(r[0]),
            emit=r[1],
            rx=rec[1],
            apply=a[1],
            init_ctrl=r[6],
            eval_ctrl=r[5],
            arm_ctrl=r[7],
            obs_ctrl=r[4],
            arm_q=r[56:62].tolist(),
            target=r[76:83].tolist(),
            arm_lookahead=r[32:44].tolist(),
            base_lookahead=r[68:74].tolist(),
            stamp_chain=carried,
            selected_policy_id="UNKNOWN",
        )
    return app[app[:, 3] == 10], out


def score(dest):
    model = NativeModel(WS / SCENE)
    old_c(model, dest)
    measurements = []
    for g in ["G1", "G2"]:
        p = next((OLD / "c02" / g / "runs").iterdir())
        _, sim, ev, frames = trace(p, model)
        controls, used = linked(p)
        h = hand(p)
        require(
            len(frames) == len(controls) == len(h) and np.array_equal(sim[:, 7:], h[:, 16:41]),
            "sync",
        )
        start = next(t for t, k, v in ev if k == "phase" and v == "B_hold")
        request = next(t for t, k, v in ev if k == "key" and v == "2")
        hold = next(t for t, k, v in ev if t > request and k == "mode" and v == "HOLD")
        install = next(v for t, k, v in ev if k == "policy_window")
        require(len(install[0]) == 1, "single reset")
        old = install[1][0]
        timeline = []
        for f, c, sample in zip(frames, controls, h, strict=True):
            wall = f["wall"]
            t = f["tcp"][:3]
            m = f["mount"]
            local = rotation(m).T @ np.subtract(t, m[:3])
            use = used.get(c[5]) if f["mode"] == "WBC" else None
            w = (
                use["target"]
                if use is not None
                and use["stamp_chain"]
                and use["apply"] <= wall
                and list(c[8:14]) == use["arm_q"]
                else None
            )
            timeline.append(
                dict(
                    wall=wall,
                    sim_s=f["t"],
                    step=round(f["t"] / 0.002),
                    controller_s=f["controller_time"],
                    task_D=None,
                    old_endpoint=old if f.get("policy_at") and f["mode"] == "WBC" else None,
                    solver_seen=f["desired_pose"],
                    support=f["support"],
                    bridge_link=w,
                    tcp=t,
                    mount=m,
                    local=local.tolist(),
                    linked_index=use["bridge_index"] if w else None,
                    err_mm=1000 * math.dist(w[:3], t) if w else None,
                    foot=int(sample[10]),
                    section="init"
                    if wall < start
                    else "B"
                    if wall < start + 4
                    else "prestop"
                    if wall < request
                    else "stop"
                    if wall < hold
                    else "exit",
                )
            )
        write(dest / (g + "_frames.json"), timeline)
        rows(dest / (g + "_applications.csv"), (dict(counter=int(k), **r) for k, r in used.items()))
        ids = [i for i, q in enumerate(timeline) if q["section"] == "B"]
        first, last = frames[ids[0]], frames[ids[-1]]
        drift = max(1000 * math.dist(first["tcp"][:3], frames[i]["tcp"][:3]) for i in ids)
        sampled = [timeline[i] for i in ids if timeline[i]["bridge_link"]]
        different = sum(r["bridge_link"] != old for r in sampled)
        require(sampled and not different, "target change")
        # Inspect all actual application rows, including those not uniquely joined.
        applied = table(p, "sim2")
        applications = applied[(applied[:, 3] == 9) & (applied[:, 4] == 1)]
        measurements.append(
            dict(
                run=p.name,
                slot=g,
                scope="R17.1_HISTORY",
                frames=len(frames),
                B_samples=len(ids),
                B_first=first["wall"],
                B_last=last["wall"],
                B_linked=len(sampled),
                B_changed=different,
                drift_mm=drift,
                support_all=all(timeline[i]["foot"] == 15 for i in ids),
                **decompose(first, last),
                B_last_linked_error_mm=sampled[-1]["err_mm"],
                stages=dict(Counter(r["section"] for r in timeline)),
                stop_request=request,
                hold_observed=hold,
                stop_ms=1000 * (hold - request),
                last_arm_apply=max(applications[:, 1]),
                arm_after_hold=int(sum(applications[:, 1] > hold)),
                physical_C="NOT_RUN",
                physical_E="NOT_RUN",
                motion_rms_mm="NA",
                motion_progress_mm="NA",
                true_cancel="NOT_RUN",
                selected_id="UNKNOWN",
            )
        )
    rows(dest / "physics.csv", measurements)
