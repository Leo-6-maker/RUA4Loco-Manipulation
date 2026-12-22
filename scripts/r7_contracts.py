"""Audit existing WBC contracts and old requests once, offline. No ROS or new targets."""

import ast
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import (
    BENCH,
    R6,
    WS,
    finish,
    lines,
    read,
    require,
    rows,
    sha,
    source,
    stage_dir,
    write,
)
from review_sys0 import hand
from wbc_prefix import installed, preview

from rua.harness.evidence import canonical

PKG = "install/lib/python3.12/site-packages/go2_x5_planning/"
SRC = "src/planning/go2_x5_planning/go2_x5_planning/"
LAUNCH = "go2_x5_ros_mpc.launch.py"


def audit_source(meta):
    pairs = [(SRC + f, PKG + f) for f in ("ee_trajectory.py", "ee_trajectory_node.py")]
    pairs.append(
        ("src/ctrl/go2_x5_ocs2/launch/" + LAUNCH, "install/share/go2_x5_ocs2/launch/" + LAUNCH)
    )
    scope = {}
    for src, app in pairs:
        current = sha(WS / app)
        recorded = meta["inputs"][app]
        scope[Path(src).name] = dict(
            source=sha(WS / src),
            effective=current,
            manifest=recorded,
            same_source=current == sha(WS / src),
            same_install=current == recorded,
        )
        require(current == recorded, app)
    tree = ast.parse((WS / PKG / "ee_trajectory_node.py").read_text())
    lines_ = {
        n.name: [n.lineno, n.end_lineno]
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef)
        and n.name
        in (
            "publish_trajectory",
            "publish_goal",
            "on_trajectory_json",
            "on_goal",
            "on_ee_state",
            "_arm_trajectory",
            "publish",
            "main",
        )
    }
    params = {
        n.args[0].value: n.args[1].value
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "declare_parameter"
        and all(isinstance(z, ast.Constant) for z in n.args[:2])
    }
    return dict(
        files=scope,
        lines=lines_,
        run_sh=sha(WS / "run.sh"),
        parameters=params,
        expert_inventory={
            k: [
                str(f.relative_to(WS))
                for f in (WS / k).rglob("*")
                if any(s in f.name.lower() for s in ("teacher", "expert", "grasp"))
            ]
            for k in ("src", "install")
        },
    )


def scalar_cases(api):
    def z(mm):
        return api.Pose((0, 0, mm / 1000), (0, 0, 0, 1))

    for gap in (32.811, 32.838, 32.742, 32.494):
        for frame, lead in (("world", 0), ("world", 0.25), ("world_offset", 0)):
            points = []
            for i in range(51):
                u = i / 50
                dz = 10 * (10 * u**3 - 15 * u**4 + 6 * u**5)
                points.append(api.Waypoint(i / 20, z(dz - (gap if frame == "world" else 0))))
            path = api.EETrajectory(points, frame, lead_in=lead).bind(z(0))
            times, poses = path.window(0, 3, 0.05)
            mm = [p.position[2] * 1000 for p in poses]
            yield dict(
                source="SYNTHETIC_SCALAR",
                gap_mm=gap,
                frame=frame,
                lead_in=lead,
                first_s=times[0],
                first_mm=mm[0],
                second_s=times[1],
                second_mm=mm[1],
                peak_mm=max(map(abs, mm)),
                old_to_first_mm=mm[0] + gap,
                end_mm=mm[-1],
                dispatched=False,
            )


def enabled_ee(message):
    require(
        len(message) == 3 and len(message[1]) == 7 and message[2] == 1, "inactive or incomplete EE"
    )
    return message[0], message[1]


def metrics(scene, slot, api):
    directory = R6 / "slots" / slot
    root = R6 / "runs" / read(directory / "native.json")["run"]
    raw = lines(root / "ros.jsonl")
    pre, record = next((t, v) for t, k, v in raw if k == "precheck")
    proof = read(directory / "api/refusal.json")
    doc = read(directory / "api/path.json")
    meta = read(root / "manifest.json")
    require(
        "EE reference manager -> /mobile_manipulator_mpc_target (marker)"
        in (root / "wbc.log").read_text(errors="replace"),
        "active mode",
    )
    for name in (
        PKG + "ee_trajectory.py",
        PKG + "ee_trajectory_node.py",
        "install/share/go2_x5_ocs2/launch/" + LAUNCH,
    ):
        require(sha(WS / name) == meta["inputs"][name], "planner")
    require(canonical(doc) == canonical(preview(record, api)), "window equality")
    denied = proof["result"]
    require(
        denied["dispatch"] == "NONE"
        and denied["reason"] == "REFERENCE_OUT_OF_BOUNDS"
        and not proof["active_motion"],
        "historical decision",
    )
    cache = {
        k: (t, v) for t, k, v in raw if t <= pre and k in ("policy_window", "ee", "obs", "policy")
    }
    te, message = cache["ee"]
    ct, ee = enabled_ee(message)
    tp, policy = cache["policy_window"]
    require(
        ee == doc["M"] and policy == record["reference_window"] and ct == doc["epoch"], "alignment"
    )
    trace = hand(root)
    i = int(trace[:, 0].searchsorted(te, side="right")) - 1
    data = mj.MjData(scene)
    data.qpos[:] = trace[i, 16:43]
    mj.mj_fwdPosition(scene, data)
    mount = data.body("x5_base_link")
    rot = mount.xmat.reshape(3, 3)
    m, r, goal = [np.array(doc[k][:3]) for k in ("M", "R", "D")]

    def norm(x):
        return 1000 * float(np.linalg.norm(x))

    diff = norm(r - m)
    local = norm(rot.T @ (r - mount.xpos) - rot.T @ (m - mount.xpos))
    require(abs(local - diff) < 1e-8, "common SE3")
    all_points = np.array([v[:3] for _, window in doc["effective"] for v in window])
    times = doc["effective"][0][0]
    first, second = all_points[:2]
    peak = np.linalg.norm(all_points - m, axis=1).max() * 1000
    points = doc["request"]["ee"]["waypoints"]
    last = np.array(points[-1]["position"])
    require(
        len(points) == 51 and np.allclose(last, all_points[-1], rtol=0, atol=1e-10),
        "unmodified endpoint",
    )
    return dict(
        slot=slot,
        run=root.name,
        source="R6_UNSENT_PREVIEW",
        mode="marker",
        precheck_s=pre,
        ee_s=te,
        ee_controller_s=ct,
        obs_controller_s=cache["obs"][1][0],
        preview_minus_observation_ms=1000 * (ct - cache["obs"][1][0]),
        ref_origin_s=doc["controller_origin"],
        ref_window_changed_s=tp,
        latest_policy_s=cache["policy"][0],
        mount_preceding_row=i,
        mount_skew_ms=1000 * (te - trace[i, 0]),
        mount_sim_s=trace[i, 1],
        R_xyz_m=r.tolist(),
        M_xyz_m=m.tolist(),
        D_xyz_m=goal.tolist(),
        R_minus_M_mm=((r - m) * 1000).tolist(),
        measured_goal_mm=norm(goal - m),
        effective_final_xyz_m=last.tolist(),
        request_amplitude_mm=norm(last - r),
        reference_gap_world_mm=diff,
        reference_gap_mount_mm=local,
        reference_angle_rad=doc["rotation_rad"],
        first_s=times[0] - ct,
        R_to_first_mm=norm(first - r),
        M_to_first_mm=norm(first - m),
        second_s=times[1] - ct,
        M_to_second_mm=norm(second - m),
        second_xyz_m=second.tolist(),
        full_envelope_mm=peak,
        D_to_effective_end_mm=norm(last - goal),
        windows=len(doc["effective"]),
        samples=len(all_points),
        denial=denied["reason"],
        dispatch=denied["dispatch"],
        tracking_rmse_mm="NA",
        tracking_peak_mm="NA",
        path_sha256=sha(directory / "api/path.json"),
    )


def main():
    x = read(source("X0audit") / "boundary.json")
    require(not x["native_permitted"], "unexpected exit state")
    out = stage_dir("W2")
    m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    initial = R6 / "runs" / read(R6 / "slots/W0-01/native.json")["run"]
    meta = read(initial / "manifest.json")
    inventory = audit_source(meta)
    write(out / "installation.json", inventory)
    api = installed(meta)
    results = [metrics(m, f"W0-{i:02}", api) for i in range(1, 5)]
    rows(out / "reference.csv", results)
    samples = list(scalar_cases(api))
    require(
        len(samples) == 12 and abs(samples[0]["second_mm"] + 32.810223808) < 1e-6,
        "univariate example",
    )
    rows(out / "semantic_examples.csv", samples)
    matrix = dict(
        availability="OFFLINE_ONLY",
        new_starts=0,
        unused_W2=2,
        origins=dict(
            WBC="standing, frozen MPC + RL support",
            fingers="independent native two-drive mailbox",
            episode="one fingers preflight, three internal calls",
            exposed_step_gate=False,
        ),
        entries=[
            dict(
                skill="legacy_expert",
                state="HISTORY_ONLY",
                review="docs/research/EXPERT_REUSE_AUDIT.md",
                reason="historical identity, scene and three binaries not established here",
            ),
            dict(
                skill="standard_pose",
                state="IN_SOURCE_NOT_AUTHORIZED",
                topic=inventory["parameters"]["goal_topic"],
                start="PoseStamped in native coordinates, no TF lookup",
                first="one pose at observation time",
                second=None,
                expiry="no TTL, marker persists and republishes",
                stop="selection, replacement or native mode change, no demonstrated action cancel",
            ),
            dict(
                skill="trajectory",
                state="REJECTED_BEFORE_DISPATCH",
                topic=inventory["parameters"]["trajectory_json_topic"],
                start="last EE at first timer tick, observation epoch",
                orientation="world xyzw, measured",
                first="measured",
                second="50 ms world interpolation",
                expiry="past end stops publishing, no proof of motion stop",
                stop="no admitted active cancel",
                reference_windows=4,
                denied=4,
                angular_authority=False,
                selected_id="unknown",
            ),
            dict(
                skill="empty_fingers",
                state="HISTORICAL_PHYSICS_ONLY",
                independent_steps=False,
                reason="mandatory trajectory node failed at exit, no R7 dispatch",
            ),
            dict(skill="reobserve_once", state="OFFLINE_DECISION_ONLY", pre_dispatch=True),
            dict(skill="exit", state="BLOCKED", evidence=x["incident"]),
            dict(
                skill="station",
                state="GEOMETRY_ONLY",
                **read(source("W2geometry") / "summary.json"),
            ),
        ],
        physical_success_rate="NA",
        admitted_reach=False,
        cancel_verified=False,
        limits=dict(
            amplitude_mm=10,
            minimum_progress_mm=4,
            rms_mm=10,
            peak_mm=20,
            complete_from_measured_mm=10,
            old_reference_change_mm=10,
            angular_permit=None,
        ),
    )
    write(out / "capabilities.json", matrix)
    finish(
        "W2", out, "BLOCKED", "原世界参考预演四次逐点一致，旧参考交接及全程包络超限。零触达或取消。"
    )


if __name__ == "__main__":
    main()
