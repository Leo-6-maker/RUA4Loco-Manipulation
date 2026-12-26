"""Post-exit accounting for solver-only trials. Nominal FK never enters physical scoring."""

import json
import math
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import WS, lines, read, require, rows, sha
from r16_receiver import digest
from r17_island import OUT, TASK

from rua.harness.continuous import angle
from rua.studio.native import SCENE, NativeModel

TAGS = [
    "reset2",
    "A0single2",
    "A0dual2",
    "A1",
    "B1",
    "A2",
    "B2",
    "A3",
    "B3",
    "A4",
    "B4",
    "X0dual1",
    "H0dual",
]


def fk(model, x):
    y, p, r = x[3:6] / 2
    a, b, c = np.cos([y, p, r])
    d, e, f = np.sin([y, p, r])
    quat = np.array(
        [a * b * c + d * e * f, a * b * f - d * e * c, a * e * c + d * b * f, d * b * c - a * e * f]
    )
    rot = np.empty(9)
    mj.mju_quat2Mat(rot, quat)
    root = x[:3] - rot.reshape(3, 3) @ model.model.body("x5_base_link").pos
    # A detached FK viewer, never a running simulation.
    v = model.read(np.r_[root, quat, np.zeros(12), x[6:12]])
    require(math.dist(v["mount"][:3], x[:3]) < 1e-8, "mount mapping")
    return v["tcp"]


def cost(tag, p, model, snap):
    m = read(p / "policy.json")[0]
    perf = m["performance_indices"]
    require(
        "FloatingBaseTracking weights (x y z yaw pitch roll): 5 5 0 2 0 0, terminalScale 1"
        in (p / "solver.log").read_text()
        and sha(TASK) == read(p / "inputs.json")["inputs"][str(TASK)],
        "actual config",
    )
    init = np.array(snap["obs"][1])
    t = np.array(m["time_trajectory"]) - snap["ee"][0]
    x = np.array([a["value"] for a in m["state_trajectory"]])
    u = np.array([a["value"] for a in m["input_trajectory"]])
    require(
        np.array_equal(x[0], init) and abs(t[-1] - 1) < 1e-7 and np.all(np.diff(t) > 0),
        "matched initial",
    )
    target = m["plan_target_trajectories"]["state_trajectory"]
    width = len(target[0]["value"])
    ref = snap["ee"][1]
    require(all(a["value"][:7] == ref for a in target), "fixed EE")
    ypr = init[3:6]
    if width == 14:
        base = target[0]["value"][7:]
        require(all(a["value"][7:] == base for a in target) and base[:3] == list(init[:3]), "base")
        qx, qy, qz, qw = base[3:]
        yaw = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
        require(abs(yaw - ypr[0]) < 1e-6, "yaw")
    else:
        yaw = ypr[0]
    for dt in (0, 0.1, 0.25, 0.5, 1.0):
        s = np.array([np.interp(dt, t, col) for col in x.T])
        pose = fk(model, s)
        residual = math.dist(pose[:3], ref[:3])
        offset = s[:6] - init[:6]
        extra = (
            0.5
            * (
                5 * offset[0] ** 2
                + 5 * offset[1] ** 2
                + 2 * math.remainder(s[3] - yaw, 2 * math.pi) ** 2
            )
            if width == 14
            else 0.0
        )
        yield dict(
            tag=tag,
            dt_s=dt,
            dimension=width,
            nominal_tcp_m=pose[:3],
            nominal_mount_m=s[:3].tolist(),
            x_mm=(pose[0] - ref[0]) * 1000,
            y_mm=(pose[1] - ref[1]) * 1000,
            z_mm=(pose[2] - ref[2]) * 1000,
            mount_delta_mm=(offset[:3] * 1000).tolist(),
            tcp_dist_mm=residual * 1000,
            ee_angle_rad=angle(pose[3:], ref[3:]),
            base_term=extra,
            terminal_scale=1.0,
            position_term=5 * residual**2,
            first_input=u[0].tolist(),
            first_input_norm=np.linalg.norm(u[0]),
            nodes=len(t),
            perf_cost=perf["cost"],
            dynamics_sse=perf["dynamics_violation_sse"],
            equality_sse=perf["equality_constraints_sse"],
            inequality_lagrangian=perf["inequality_lagrangian"],
            physical="NA",
        )


def sequence(dest):
    all_events = []
    comparisons = []
    timing = []
    model = NativeModel(WS / SCENE)
    snap = read(OUT / "inputs/snapshot.json")
    for tag in TAGS:
        p = OUT / ("r17_mpc-" + tag)
        require(read(p / "summary.json")["tag"] == tag, "case")
        ev = lines(p / "events.jsonl")
        w = read(p / "windows.json")
        sol = read(p / "policy.json")

        def one(key, ev=ev):
            return next(i for i in ev if i["event"] == key)

        require(
            one("exit")["rc"] == 0
            and one("exclusive")["period"] == 100000000
            and not one("exclusive")["use_sim_time"],
            "island",
        )
        permit = one("permit") if w else {}
        seen = {}
        for e in ev:
            if e["event"] == "target_seen":
                seen.setdefault(e["digest"], len(seen) + 1)
            all_events.append(
                dict(
                    scope="isolated",
                    run_id=tag,
                    boot_epoch=tag,
                    mode_epoch="fixture",
                    request_id=permit.get("key"),
                    owner="r17_inert to installed manager",
                    state_version=snap["ee"][0],
                    permit_expires=permit.get("expiry"),
                    window_seq=seen.get(e.get("digest")),
                    **{("source_scope" if k == "scope" else k): value for k, value in e.items()},
                )
            )
        if tag in TAGS[:3]:
            comparisons.extend(cost(tag, p, model, snap))
        if not w:
            continue
        i = int(tag.startswith("X"))

        def target(msg):
            z = msg["plan_target_trajectories"]
            return [
                z["time_trajectory"],
                *[[v["value"] for v in z[key]] for key in ("state_trajectory", "input_trajectory")],
            ]

        first = target(sol[i])
        second = target(sol[i + 1])
        hold = target(sol[i + 2])
        require(
            w[0] == first
            and second in w
            and first != second
            and w[-1] == hold
            and len(hold[0]) == 1
            and len(hold[1][0]) == 7
            and one("receive")["raw"] == permit["key"][-1],
            "end to end",
        )
        at = one("submit")["ns"]

        def dt(key, ev=ev, at=at):
            return (next(e["ns"] for e in ev if e["event"] == key and e["ns"] >= at) - at) * 1e-6

        timing.append(
            dict(
                tag=tag,
                phase_remaining_ms=one("submit")["phase_remaining_ms"],
                receipt_ms=dt("receive"),
                armed_ms=dt("queue"),
                bound_at_publish_ms=dt("publish_begin"),
                published_by_ms=dt("publish_end"),
                target_callback_ms=dt("target_seen"),
                solver_callback_ms=dt("policy_seen"),
                tick_ms=dt("tick"),
                reset_reply_ms=(one("server_done")["ns"] - one("reset_call")["ns"]) * 1e-6,
                first_sha=digest(first),
                second_sha=digest(second),
                unique_first=sum(a == first for a in w) == 1,
                publications=len(w),
                first_count=len(first[0]),
                max_inc_mm=max(math.dist(a[:3], snap["ee"][1][:3]) for a in first[1]) * 1000,
                hold_width=len(hold[1][0]),
                physical="NOT_RUN",
                mrt="UNKNOWN",
                stop="UNKNOWN",
                retry=False,
            )
        )
    for i in range(1, 5):
        a, b = [next(row for row in timing if row["tag"] == k + str(i)) for k in "AB"]
        require(all(a[c] == b[c] for c in ("first_sha", "second_sha")), "binding differs")
    rows(dest / "solver_timing.csv", timing)
    rows(dest / "nominal.csv", comparisons)
    with (dest / "handoff_events.jsonl").open("x") as f:
        f.write((dest / "native_events.jsonl").read_text())
        for r in all_events:
            f.write(json.dumps(r, allow_nan=False) + "\n")
    for r in comparisons:
        if r["dt_s"] in (0, 0.25, 1):
            print(
                r["tag"],
                r["dt_s"],
                r["z_mm"],
                r["tcp_dist_mm"],
                r["base_term"],
                r["first_input_norm"],
            )
    print(len(all_events), "private events")


if __name__ == "__main__":
    sequence(Path(sys.argv[1]))
