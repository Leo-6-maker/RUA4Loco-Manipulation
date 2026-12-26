"""Terminate after one offline fixture or native eligibility check. No motion publisher."""

import argparse
import traceback
from pathlib import Path

from check_e005 import need, read, sha
from handoff_data import csvout
from home_summary import rows
from reach_backend import R2, ROOT, SPEC, WS, synthetic
from reach_nodes import TASK, URDF
from run_home import BUILD, CACHE, clear, own, r3

from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.feed import busy


def sources(out):
    base = WS / "src/ctrl"
    lib = base / "ocs2_ros2"
    mm = lib / "basic examples/ocs2_mobile_manipulator"
    wbc = base / "go2_x5_ocs2"
    pl = WS / "src/planning/go2_x5_planning/go2_x5_planning"
    items = [
        (
            wbc / "config/task_floating.info",
            TASK,
            "manipulatorModelType     3",
            "useFeedbackPolicy               false",
        ),
        (base / "go2_x5_description/urdf/arx5_ac1_floating.urdf", URDF, "gripper_center", "joint8"),
        (
            wbc / "launch/go2_x5_ros_mpc.launch.py",
            WS / "install/share/go2_x5_ocs2/launch/go2_x5_ros_mpc.launch.py",
            "taskFile",
            "libFolder",
        ),
        (
            wbc / "src/WbcBridgeCore.cpp",
            None,
            "p_imu + R * config_.mount_offset",
            "arm_pose_lookahead_s",
        ),
        (wbc / "src/go2_x5_ocs2_node.cpp", None, "resetMpcNode", "core_->Evaluate"),
        (base / "rl_sar/src/rl_sar/src/rl_sim_mujoco.cpp", None, "use_target", "SetCommand"),
        (mm / "src/MobileManipulatorInterface.cpp", None, "baseTracking", "armNominalPosture"),
        (
            mm / "src/constraint/EndEffectorConstraint.cpp",
            None,
            "stateTrajectory.front().segment<4>(3)",
            "lhs.segment<4>(3)",
        ),
        (
            mm / "src/dynamics/FullyActuatedFloatingArmManipulatorDynamics.cpp",
            None,
            "systemFlowMap",
            "return input",
        ),
        (lib / "mpc/ocs2_mpc/src/MRT_BASE.cpp", None, "computeInput", "interpolate"),
        (
            lib / "core/ocs2_oc/src/synchronized_module/ReferenceManager.cpp",
            None,
            "preSolverRun",
            "targetTrajectories_.updateFromBuffer",
        ),
        (
            lib / "core/ocs2_core/src/control/FeedforwardController.cpp",
            None,
            "computeInput",
            "timeStamp_, uffArray_",
        ),
        (
            pl / "ee_trajectory.py",
            WS / "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory.py",
            "hold_pose",
            "def bind",
        ),
        (
            pl / "ee_trajectory_node.py",
            WS / "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory_node.py",
            "trajectory_source.bind",
            "self._send",
        ),
        (
            Path("scripts/native/r1_probe.py"),
            None,
            'self.cfg["move_m"]',
            'self.cfg["max_track_peak_m"]',
        ),
        (Path("src/rua/evaluation/r1_request.py"), None, "def preview", "def request"),
    ]
    data = []
    for src, installed, *keys in items:
        lines = src.read_text().splitlines()
        matches = [[i for i, s in enumerate(lines, 1) if k in s] for k in keys]
        data.append(
            dict(
                file=src.name,
                sha=sha(src),
                matches=matches,
                installed=sha(installed) if installed else "",
            )
        )
        need(all(matches) and (not installed or sha(src) == sha(installed)), src.name)
    csvout(out / "sources.csv", data)
    cache = WS / ".cache/ocs2/go2_x5_ocs2/auto_generated/pinocchio-4.1.0/arx5_ac1_floating"
    proof = read(R2 / "build" / BUILD / "proof.json")
    for path, h in proof["products"].items():
        need(sha(CACHE / BUILD / path) == h, path)
    files = [*cache.rglob("*.so"), *sorted((WS / "install/lib").glob("libocs2*.a"))]
    need(len(list(cache.rglob("*.so"))) == 3, "codegen")
    write_json(out / "libraries.json", {file.name: sha(file) for file in files})
    fields = read(next((R2 / "runs").glob("*d05d4d47/manifest.json")))
    need(
        sha(TASK) == fields["inputs"]["install/share/go2_x5_ocs2/config/task_floating.info"], "task"
    )
    for folder in (R2 / "runs").iterdir():
        log = (folder / "wbc.log").read_text(errors="replace")
        need(all(str(p) in log for p in (TASK, URDF, cache, "Publishing SLQ-MPC")), "loaded paths")
        m = read(folder / "manifest.json")
        need(
            m["inputs"] == fields["inputs"] and m["domain"] == 72 and m["runner_mode"] == "batch",
            "profile",
        )
    for name, h in fields["inputs"].items():
        need(sha(WS / name) == h, name)
    with own(WS, r3.r2.OUT):
        need(busy(), "unlocked")
        try:
            with own(WS, r3.r2.OUT):
                raise RuntimeError("second owner")
        except BlockingIOError:
            pass
        state = clear()
        need(state["inputs"] == fields["inputs"], "identity")
    need(not busy(), "release")


def gate(out, d):
    sources(out)
    reg = read(d / "registration.json")
    need(not reg["git_dirty"] and reg["settings"] == SPEC, "freeze")
    trials = rows(d / "runs.csv")
    selected = [a for a in trials if a["variant"] == "A" and a["stage"] == "confirm"]
    pairs = [a for a in rows(d / "restart.csv") if a["variant"] == "A"]
    need(
        [v["run"] for v in selected] == ["d05d4d47", "f7371d60", "0d261cfb"] and len(pairs) == 3,
        "group",
    )
    limits = read(Path("configs/experiments/E003.json"))
    need(SPEC["variant"] == "A" and limits["move_m"] == 0.010, "baseline")
    violations = [
        v["run"]
        for v in selected
        if float(v["gap_mm"]) > 1000 * limits["move_m"]
        or float(v["bound_peak"]) > 1000 * limits["move_m"]
    ]
    failed = [p["a"] + "/" + p["b"] for p in pairs if p["status"] != "PASS"]
    decision = dict(
        stage="BLOCKED",
        previews=violations,
        F=failed,
        angle=SPEC["native_orientation_bound"],
        active_cancel=SPEC["active_cancel_qualified"],
        no_new_evidence=True,
        registered=False,
        starts=0,
        dispatches=0,
        armed=False,
        condition="no native transport until all gates reviewed",
        exclusive=True,
        released=True,
    )
    write_json(out / "decision.json", decision)
    csvout(
        out / "slots.csv",
        [
            dict(slot=s, result="NOT_RUN", reason=reason)
            for reason, slots in [
                ("no readiness correction or new evidence", ["cold1", "cold2", "cold3"]),
                ("F / measured envelope / orientation", ["C+"]),
                ("C+ / bounded active stop / scene", ["reach-pre", "reach1", "reach2", "reach3"]),
                ("C/E/F / load and contact", ["grasp", "lift", "hold"]),
            ]
            for s in slots
        ],
    )
    print(decision)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["fixture", "check"])
    p.add_argument("--audit", type=Path)
    a = p.parse_args()
    out = run_dir(ROOT, a.mode)
    print(out, flush=True)
    write_json(out / "registration.json", dict(**revision(), mode=a.mode, settings=SPEC, seed=None))
    try:
        if a.mode == "fixture":
            print(synthetic(out))
        else:
            need(a.audit and a.audit.resolve().parent == (ROOT / "audit").resolve(), "local audit")
            gate(out, a.audit)
    except BaseException:
        (out / "failure.txt").write_text(traceback.format_exc())
        raise
