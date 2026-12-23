"""Attribute the handover on recorded sim states, then bind counterfactual packets without ROS."""

import math
from bisect import bisect_right
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, lines, read, require, rows, sha, write
from r10_pure import load, matrix, pose
from r10_shadow import shadow_path
from review_sys0 import hand
from sys0_mount import rotation

from rua.evaluation.r2 import table
from rua.harness.evidence import angle, digest

ROOT = Path("outputs/SYS0-R11/h01")
RUNS = ("83e643a0", "9b4a5c2a", "bfcefdba", "6486784b")


def past(seq, t):
    i = bisect_right(seq, t, key=lambda x: x[0]) - 1
    require(i >= 0, "no past sample")
    return seq[i]


def mm(a, b):
    return math.dist(a[:3], b[:3]) * 1000


def snapshot(d, h, wall):
    i = int(np.searchsorted(h[:, 0], wall, side="right")) - 1
    require(i >= 0 and 0 <= wall - h[i, 0] <= 0.025, "sim sample")
    d.qpos[:] = h[i, 16:43]
    mj.mj_forward(d.model, d)
    p = np.eye(4)
    p[:3, :3] = d.site("x5_ee").xmat.reshape(3, 3)
    p[:3, 3] = d.site("x5_ee").xpos
    return p, h[i, 1], (wall - h[i, 0]) * 1000


def arm_fk(d, arm, mount):
    d.qpos[19:25] = arm
    mj.mj_forward(d.model, d)
    base = d.body("x5_base_link")
    local = base.xmat.reshape(3, 3).T @ (d.site("x5_ee").xpos - base.xpos)
    return mount[:3] + rotation(*mount[3:6]) @ local


def mount_pose(a, obs):
    return a.planner.Pose.from_base_state(obs[1][:6])


def replay(a, first, mount, observations):
    """One fixed measured seed, legacy arm+base renewal, then a 10 mm test of continuity only."""
    wire = np.repeat(
        np.r_[
            first[:3, 3],
            a.rotation_matrix_to_rot6d_rows(first[:3, :3]),
            a.WORKING_OPEN_M / a.MECHANICAL_TRAVEL_M,
        ][None],
        40,
        axis=0,
    )
    base = np.repeat(mount[None], 41, axis=0)
    ref = pose(a, first)
    origin = observations[0][0]
    seq = -1
    result = []
    for i in range(129):
        now = origin + 0.05 * i
        source, measured, obs = past(observations, now)
        require(0 <= now - source <= 0.025 and 0 <= now - obs[0] <= 0.025, "stale source")
        renew = i % 7 == 0 or i == 128
        if renew:
            seq += 1
            if i == 128:
                goal = [*measured[:2], measured[2] + 0.010, *measured[3:]]
                preview = shadow_path(a, measured, ref, goal).preview(0)
                doc = a.document(preview, mode="M_FREE")
            else:
                doc = a.document(wire, mode="M_ASSIST", base_poses=base)
            doc["_pi0294"] = dict(
                operation="install", episode="offline", source_mpc_s=source, ttl_s=0.4, sequence=seq
            )
            a.require_install_clock(source, now)
            path, start, number = a.bind_packet(
                doc,
                episode="offline",
                sequence=seq - 1,
                now=now,
                trajectory_type=a.planner.TaskTrajectory,
                ee=a.planner.Pose.from_state(measured),
                base=mount_pose(a, obs),
            )
            times, ee, held = path.window(source, 2.0, 0.05)
            require(len(times) == 41 and seq == number and (held is None) == (i == 128), "binding")
            if held:
                require(
                    all(
                        np.allclose(matrix(a, v.as_state()), mount, atol=1e-9, rtol=0) for v in held
                    ),
                    "mount",
                )
            points = [v.as_state() for v in ee]
            require(
                mm(ref, points[0]) < 1e-6 and angle(ref[3:], points[0][3:]) < 1e-6,
                "start discontinuity",
            )
            if i < 128:
                require(
                    all(mm(ref, p) < 1e-6 and angle(ref[3:], p[3:]) < 1e-6 for p in points),
                    "fixed hold",
                )
        ttl = a.require_live_window(start, now, 25)
        result.append(
            dict(
                atom=i,
                sequence=seq,
                renew=renew,
                controller_s=now,
                age_ms=1000 * (now - source),
                expiry_margin_ms=ttl["expiry_margin_s"] * 1000,
                dim=7 if i == 128 else 14,
                installed_ack=None,
                ref_digest=digest(doc),
                first_mm=mm(points[0], measured),
                last_mm=mm(points[-1], measured),
                max_mm=max(mm(p, measured) for p in points),
                span_mm=mm(points[0], points[-1]),
                jump_mm=mm(points[0], points[1]),
                after_precheck=False,
                admission="NOT_ASSESSED",
                dispatch="NONE",
            )
        )
    return result


def study(a, folder, out):
    run = folder.name[-8:]
    hashes = read(folder / "hashes.json")
    for k in ("manifest.json", "ros.jsonl", "hand.map", "bridge.bin", "sim.bin", "layers.jsonl"):
        require(sha(folder / k) == hashes[k], k)
    spec = read(folder / "manifest.json")["sys0"]
    require(
        spec["bench"] == BENCH.name
        and spec["model"] == sha(BENCH / "go2_x5.xml")
        and sha(BENCH / "scene.xml") == read(R6 / "provider.json")["scene"],
        "model",
    )
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    d = mj.MjData(model)
    h = hand(folder)
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    np.testing.assert_array_equal(sim[:, 7:], h[:, 16:41])
    np.testing.assert_array_equal(sim[:, 1], h[:, 1])
    log = lines(folder / "ros.jsonl")

    def event(key, name=None):
        return next((t, v) for t, k, v in log if k == key and (name is None or v == name))

    t0 = event("mode", "WBC")[0]
    tb = event("phase", "B_hold")[0]
    stop = event("mode", "HOLD")[0]
    cut, pre = event("precheck")
    require(cut - tb >= 4 and pre["sim"][6] == 0, "B")

    def series(key):
        return [(t, v) for t, k, v in log if k == key and t0 <= t < stop]

    ee = [(t, v) for t, v in series("ee") if v[2] == 1]
    obs = series("obs")
    ((receipt, ((epoch,), (ref,))),) = series("policy_window")
    require(
        not series("target_window")
        and past(ee, cut)[1][1] == pre["actual"]
        and pre["reference_window"] == [[epoch], [ref]],
        "nonstationary or stale",
    )
    bridge = table(folder, "bridge")
    require(
        np.all(bridge[:, 83] == 1) and np.all(bridge[:, 76:83] == ref), "different selected target"
    )
    for seq in [ee, obs]:
        require(
            all(b[0] >= c[0] and b[1][0] > c[1][0] for c, b in zip(seq, seq[1:], strict=False)),
            "clock",
        )
    b_pose = next(v[1] for t, v in ee if t >= tb)
    current = []
    for wall, (stamp, x, _) in ee:
        if wall > cut:
            break
        i = int(np.searchsorted(h[:, 0], wall, side="right")) - 1
        age = 1000 * (wall - h[i, 0])
        fresh = 0 <= age <= 25
        if fresh:
            fk, sim_s, age = snapshot(d, h, wall)
        delta = (np.array(x[:3]) - ref[:3]) * 1000
        current.append(
            dict(
                run=run,
                wall=wall,
                ms=(wall - t0) * 1000,
                controller_s=stamp,
                sim_s=sim_s if fresh else None,
                fk_age_ms=age,
                visible=wall >= receipt,
                B=wall >= tb,
                dx_mm=delta[0],
                dy_mm=delta[1],
                dz_mm=delta[2],
                error_mm=mm(x, ref),
                angle_deg=math.degrees(angle(x[3:], ref[3:])),
                fk_mm=mm(fk[:3, 3], ref) if fresh else None,
                fk_z_mm=1000 * (fk[2, 3] - ref[2]) if fresh else None,
                ee_fk_mm=mm(x, fk[:3, 3]) if fresh else None,
                B_drift_mm=mm(x, b_pose) if wall >= tb else None,
            )
        )
    rows(out / (run + "-actual.csv"), current)
    moments = []
    for row in bridge:
        if row[1] > cut:
            break
        fk, sim_s, age = snapshot(d, h, row[1])

        def z(arm, mount, d=d):
            return (arm_fk(d, arm, mount)[2] - ref[2]) * 1000

        moments.append(
            dict(
                ms=(row[1] - t0) * 1000,
                controller_s=row[4],
                selected=row[6],
                sim_s=sim_s,
                obs_z_mm=z(row[50:56], row[44:50]),
                nominal_z_mm=z(row[14:20], row[8:14]),
                ahead_z_mm=z(row[38:44], row[32:38]),
                fk_z_mm=(fk[2, 3] - ref[2]) * 1000,
            )
        )
    rows(out / (run + "-bridge.csv"), moments)
    layers = [v for v in lines(folder / "layers.jsonl") if tb <= v["t"] <= cut and v["payload"]]
    terms = np.asarray([v["world"] for v in layers])
    require(
        np.allclose(
            terms.sum(axis=1), 1000 * (np.array([v["tcp"] for v in layers]) - ref[:3]), atol=1e-5
        ),
        "layer join",
    )
    by_stamp = {v[0]: (t, v) for t, v in obs}
    pairs = [
        (max(t, by_stamp[v[0]][0]), v[0], v[1], by_stamp[v[0]][1])
        for t, v in ee
        if v[0] in by_stamp and abs(by_stamp[v[0]][0] - t) <= 0.025
    ]
    require(all(x[0] <= y[0] for x, y in zip(pairs, pairs[1:], strict=False)), "reordered pairs")
    first_wall = pairs[0][0]
    clocks = [x[1:] for x in pairs]
    require(clocks and clocks[0][0] == ee[0][1][0], "epoch")
    initial, start_s, _ = snapshot(d, h, first_wall)
    proxy = replay(a, initial, matrix(a, mount_pose(a, clocks[0][2]).as_state()), clocks)
    for point in proxy:
        point["after_precheck"] = point["controller_s"] > pre["controller"]
    rows(out / (run + "-counterfactual.csv"), proxy)

    def first(field, seq=current):
        return next((v["ms"] for v in seq if v[field] is not None and abs(v[field]) > 10), None)

    b = [v for v in current if v["B"]]
    x = current[-1]
    v0 = current[0]

    def delta(key):
        return (series(key)[0][0] - t0) * 1000

    return dict(
        run=run,
        source=sha(folder / "hashes.json"),
        n=len(current),
        stale_fk=sum(v["fk_mm"] is None for v in current),
        bridge_n=len(bridge),
        paired_n=len(pairs),
        skipped_pairs=len(ee) - len(pairs),
        anchor_s=epoch,
        first_s=v0["controller_s"],
        init_mm=v0["error_mm"],
        first_fk_mm=v0["fk_mm"],
        first_wall_ms=v0["ms"],
        visible_ms=(receipt - t0) * 1000,
        observed_ms=delta("obs"),
        first_ac_ms=delta("ac"),
        first_bc_ms=delta("bc"),
        first_bridge_ms=moments[0]["ms"],
        first_nominal_z_mm=moments[0]["nominal_z_mm"],
        first_ahead_z_mm=moments[0]["ahead_z_mm"],
        first_fk_z_mm=moments[0]["fk_z_mm"],
        min_z_mm=min(v["dz_mm"] for v in current),
        min_z_ms=min(current, key=lambda v: v["dz_mm"])["ms"],
        cross_ms=first("error_mm"),
        cross_fk_ms=first("fk_mm"),
        cross_nom_ms=first("nominal_z_mm", moments),
        cross_ahead_ms=first("ahead_z_mm", moments),
        B_ms=(tb - t0) * 1000,
        B_first_mm=b[0]["error_mm"],
        B_max_motion_mm=max(v["B_drift_mm"] for v in b),
        B_min_error_mm=min(v["error_mm"] for v in b),
        pre_ms=(cut - t0) * 1000,
        dx_mm=x["dx_mm"],
        dy_mm=x["dy_mm"],
        dz_mm=x["dz_mm"],
        pre_mm=x["error_mm"],
        pre_deg=x["angle_deg"],
        pre_fk_mm=x["fk_mm"],
        B_fk_ee_p95_mm=np.percentile([v["ee_fk_mm"] for v in b], 95),
        layers=len(terms),
        **dict(
            zip(
                ["nominal", "command_delta", "apply_delta", "physical_delta"],
                terms[:, :, 2].mean(axis=0),
                strict=True,
            )
        ),
        seed_mm=mm(initial[:3, 3], ref),
        sim_minus_controller_ms=(start_s - epoch) * 1000,
        installs=sum(v["renew"] for v in proxy[:128]),
        min_margin_ms=min(v["expiry_margin_ms"] for v in proxy),
        switch_mm=proxy[-1]["first_mm"],
        switch_peak_mm=proxy[-1]["max_mm"],
        jump_mm=proxy[-1]["jump_mm"],
        pre_window_violation=x["error_mm"] > 10,
        crossing_z=next(y["dz_mm"] for y in current if y["error_mm"] > 10),
        last_below_ms=max((y["ms"] for y in current if y["error_mm"] <= 10), default=None),
        first_renew_fail=next((y["atom"] for y in proxy if y["renew"] and y["max_mm"] > 10), None),
        first_fail_atom=next((y["atom"] for y in proxy if y["max_mm"] > 10), None),
        real_dispatch=0,
    )


def analyze(out):
    a = load()
    data = []
    for slot, run in enumerate(RUNS, 1):
        p = R6 / "runs" / read(R6 / f"slots/W0-{slot:02}/native.json")["run"]
        require(p.name.endswith(run), "cohort")
        data.append(study(a, p, out))
    rows(out / "summary.csv", data)
    return data


if __name__ == "__main__":
    dest = ROOT / "handoff"
    dest.mkdir()
    write(dest / "summary.json", analyze(dest))
