"""Evidence for actual 14D transport, historical clock support and exit coverage."""

import re
from pathlib import Path

import numpy as np
from r7_common import R6, WS, git, lines, read, require, rows, sha, write
from r12_boundary import HIST, PREV, ROOT, verify_inputs
from wbc_ledger import BIN

from rua.studio.native import SCENE, NativeModel
from rua.studio.native_stream import Reader

LEGACY = Path("../rua-loco-mani/outputs/E003/20261221T041352.919401Z_6235fcd4")
PINS = {
    "sim.bin": "ec119f4e94d1f080381e7f7c8f0759e5e740219d223e60354aef87b64535e373",
    "manifest.json": "a94e9844504d131bf9fb70d9f4380df268d9b37014f76999ff607ba02ac0caef",
    "ros.jsonl": "da8a1a874246ec80fa2e9388af1f5a1195c546243ea0145e04f964310314dd8f",
    "metrics.json": "745608c0474236bf87fee1e7540066d78123286cfa80e37c4290dee8ed4783ce",
    "frames.jsonl": "25ac47ec361f6547dac911766d0d34a7c6a357abe27f247d3fa83d49d2e84ad8",
}
BUILD_FILES = {
    "native_clock_build.py": "357a56f3de55cf96036cb88e5af0e6565a5a647c",
    "task_pause_receipt_build.py": "b916043b738f6d6a9b252d2b68d574dd69e49877",
    "task_quota_r1.hpp": "7498fb2ee65e1d6a619886c8ba4d935ba729203b",
    "task_pause_r1_build.py": "c8fd0ae5166bcf78f8c22ee0c0eed4dff14e1e7f",
}


def windows(events, start, end, key):
    result = []
    for t, k, v in events:
        if not start <= t < end or k != key + "_window":
            continue
        stamp, state = v
        if len(state[0]) != 14:
            continue
        require(
            np.asarray(state).shape == (len(stamp), 14)
            and np.isfinite(state).all()
            and np.isfinite(stamp).all()
            and np.all(np.diff(stamp) > 0),
            "malformed dual target",
        )
        result.append((t, v))
    return result


def capture(provider):
    require(all(sha(LEGACY / name) == v for name, v in PINS.items()), "unverified G")
    spec = read(LEGACY / "manifest.json")
    current = {Path(k).name: v for k, v in provider["inputs"].items()}
    matched = {k: v == current.get(k) for k, v in spec["inputs"].items()}
    require(
        len(matched) == 6 and all(matched.values()) and spec["trial"] == "base", "different task"
    )
    log = lines(LEGACY / "ros.jsonl")
    (start,) = [t for t, k, v in log if k == "send" and "base" in v]
    end = next(t for t, k, v in log if k == "phase" and v == "E_cancel" and t > start)
    target = windows(log, start, end, "target")
    policies = windows(log, start, end, "policy")
    report = read(LEGACY / "metrics.json")["G_base"]
    result = []
    for j, (t, v) in enumerate(target):
        hits = [a for a, b in policies if a >= t and b == v]
        result.append(
            dict(
                run="6235fcd4",
                seq=j,
                target_ms=1000 * (t - start),
                knots=len(v[0]),
                policy_ms=1000 * (hits[0] - start) if len(hits) == 1 else None,
                matches=len(hits),
                controller_s=v[0][0],
                horizon_s=v[0][-1] - v[0][0],
                first_mount_x_mm=1000 * v[1][0][7],
                last_mount_x_mm=1000 * v[1][-1][7],
                base_target_span_mm=1000 * (v[1][-1][7] - v[1][0][7]),
                selected_policy_id=None,
                matched_inputs=None,
            )
        )
    require(
        len(policies) == len(target) == report["matches"]
        and all(row["matches"] == 1 for row in result),
        "timed state match",
    )
    model = NativeModel(WS / SCENE)
    require(model.digest == spec["model"], "wrong FK model")
    begin = next(t for t, k, v in log if k == "phase" and v == "G_base")
    frames = [f for f in Reader(LEGACY, model).read(period=0.0) if begin <= f["wall"] < end]
    dx = 1000 * (frames[-1]["mount"][0] - frames[0]["mount"][0])
    require(
        abs(dx - report["progress_mm"]) < 1e-7 and all(v["mode"] == "WBC" for v in frames),
        "G physical frames",
    )
    return result, dict(
        run=LEGACY.name,
        source=PINS,
        match=matched,
        planned_after_B=True,
        mode="world_offset",
        target_windows=len(target),
        unique_matches=len(result),
        controller_selection="UNKNOWN",
        commanded_mm=report["requested_mm"],
        observed_mount_x_mm=dx,
        raw_samples=len(frames),
        qualified=report["qualified"],
        historical_timed_assist=False,
        arm_or_base_application_count_used=False,
        original_simulator=spec["native_build"]["binary"],
        sys0_simulator=provider["build"]["native"],
    )


def clocks(provider):
    for k, v in BUILD_FILES.items():
        require(git("hash-object", str(ROOT / "source" / k)) == v, k)
    controller = Path.home() / ".cache/rua-e003-r2/lib/go2_x5_ocs2/go2_x5_ocs2_node"
    actual = read(ROOT / "boundary/input.json")["actual"]
    loader = {
        "fixed": BIN,
        "go2_x5_ocs2_node": controller,
        "mobile_manipulator_mpc_node": WS
        / "install/lib/ocs2_mobile_manipulator_ros/mobile_manipulator_mpc_node",
    }
    require(all(sha(p) == actual[name] for name, p in loader.items()), "loaded binary mismatch")
    tags = [
        "GR00T_TASK_STEP_QUOTA",
        "GR00T_TASK_PAUSE_ACK",
        "GR00T_TASK_QUOTA_BINDING",
        "PI0294SimNs",
        "PauseTaskClock",
    ]
    payload = BIN.read_bytes()
    node = WS / "src/ctrl/go2_x5_ocs2/src/go2_x5_ocs2_node.cpp"
    physics = WS / "src/ctrl/rl_sar/src/rl_sar/library/thirdparty/mujoco_simulate/mujoco_utils.hpp"
    cfg = WS / "install/share/go2_x5_ocs2/config/task_floating.info"
    launch = WS / "install/share/go2_x5_ocs2/launch/go2_x5_ros_mpc.launch.py"
    manager = WS / "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory_node.py"
    cost = (
        WS
        / "src/ctrl/ocs2_ros2/basic examples/ocs2_mobile_manipulator/include/ocs2_mobile_manipulator/cost/FloatingBaseTrackingCost.h"
    )
    block = cfg.read_text().split("\nbaseTracking\n")[1].split("}")[0]
    weights = [
        float(re.search(r"\b" + axis + r"Weight\s+([\d.]+)", block)[1])
        for axis in ("x", "y", "z", "yaw", "pitch", "roll")
    ]
    require(
        "activate      true" in block
        and weights == [5, 5, 0, 2, 0, 0]
        and "EE_AND_BASE_DIM = 14" in cost.read_text(),
        "config",
    )
    return dict(
        loaded=actual,
        inputs=len(provider["inputs"]),
        build_git_blobs=BUILD_FILES,
        companion_sources={
            str(p.relative_to(WS)): sha(p) for p in (node, physics, cfg, launch, manager, cost)
        },
        literal_matches={key: key.encode() in payload for key in tags},
        initial_reset="resetMpcNode" in node.read_text(),
        wall_timer="create_wall_timer" in node.read_text(),
        simulation_time_launch="use_sim_time" in launch.read_text(),
        weights_xyz_ypr=weights,
        local_use_of_historical_pause_ack="UNPROVEN",
        manager_has_legacy_sequence="_pi0294" in manager.read_text(),
        local_native_authorized=False,
    )


def exits():
    # A historical completed result was conditional on clean exits, but does
    # not export those individual process records or prove the current version.
    runner = (HIST / "mobile_boundary_runner_v1.py").read_text()
    provider = (HIST / "target_sequential.py").read_text()
    pins = read(HIST / "SOURCE_FILES.json")["source_files"]
    require(
        "and clean and count==expected" in runner
        and "and all(r['exit_code']==0" in runner
        and "reversed(self.processes)" in provider,
        "unsupported history",
    )
    hist = read(HIST / "FINAL_RESULT.json")
    expert = [d for d in hist["records"] if d["role"] == "EXPERT"]
    require(
        len(expert) == 8
        and all(d["source_sha"] == "be742f62e744b9322dbd1a6c2b86a86af83b10f7" for d in expert),
        "historical cohort",
    )
    prior = read(PREV / "review/gate.json")
    require(
        prior["online"] == "BLOCKED" and prior["ee_activity"] == "UNTESTED",
        "new qualification requires review",
    )
    (case,) = R6.glob("runs/*a995d665")
    require(sha(case / "wbc.log") == read(case / "hashes.json")["wbc.log"], "incident")
    raw = (case / "wbc.log").read_text()
    (code,) = re.findall(
        r"\[ee_trajectory_node-\d+\]: process has died \[pid \d+, exit code (-?\d+)", raw
    )
    require("sub.handle.take_message" in raw and int(code) != 0, "changed incident")
    return dict(
        history_completed=sum(r["completed"] for r in expert),
        published_exit_lists=sum("owned_process_exits" in r for r in expert),
        history_manifest={
            name: sha(HIST / name) in pins.values()
            for name in (
                "mobile_boundary_runner_v1.py",
                "target_sequential.py",
                "native_receiver.py",
                "receiver_lifecycle.py",
            )
        },
        current_rclpy=sha(Path("/opt/ros/jazzy/lib/python3.12/site-packages/rclpy/executors.py")),
        prior=prior,
        case="a995d665",
        failed_leaf=int(code),
        wrapper=read(case / "exit.json")["returncode"],
        same_provider_shutdown="UNPROVEN",
        independent_macro_exit="UNPROVEN",
        controller_graph_runs=0,
        macro_calls=0,
        physical_effect=None,
    )


def audit(out):
    provider = verify_inputs()
    detail, transport = capture(provider)
    timing = clocks(provider)
    gate = exits()
    out.mkdir()
    rows(out / "dual_windows.csv", detail)
    write(out / "transport.json", transport)
    write(out / "clock_support.json", timing)
    write(out / "lifecycle.json", gate)


if __name__ == "__main__":
    audit(ROOT / "interface")
