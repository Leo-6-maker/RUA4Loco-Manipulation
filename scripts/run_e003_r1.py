"""Launch one isolated cold-start R1 trial per condition. Never edit v1 outputs."""

import argparse
import fcntl
import json
import os
import signal
import subprocess
import time
import traceback
from pathlib import Path

import mujoco

from rua.evaluation.r1 import CFG, ROOT, V1, code, read_trial, sources
from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, NativeModel, digest
from rua.studio.native_stream import Reader, publish

OUT = ROOT / "outputs/E003-R1"
CONFIG = json.loads((ROOT / "configs/experiments/E003-R1.json").read_text())
INPUTS = [
    "install/lib/go2_x5_ocs2/go2_x5_ocs2_node",
    "install/lib/ocs2_mobile_manipulator_ros/mobile_manipulator_mpc_node",
    "install/share/go2_x5_ocs2/config/task_floating.info",
    "install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf",
    "src/ctrl/rl_sar/policy/go2_x5/base.yaml",
    "src/ctrl/rl_sar/policy/go2_x5/N1_s29_175632/config.yaml",
    "src/ctrl/rl_sar/policy/go2_x5/N1_s29_175632/policy.pt",
    "local_mujoco/env-local.sh",
    "run.sh",
    "env.sh",
]


def identity(ws, model):
    probe = Path.home() / ".cache/rua-e003"
    build = json.loads((probe / "build.json").read_text())
    binary = probe / "rl_sim_observed"
    v1 = json.loads((ROOT / "reports/E003_evidence.json").read_text())
    if (
        build != v1["build"]
        or digest(binary) != build["binary"]
        or digest(ws / "build/mujoco/bin/rl_sim_mujoco") != build["baseline"]
        or digest(ROOT / "scripts/native/build_probe.py") != build["probe"]
        or model.digest != v1["runs"][0]["model"]
    ):
        raise ValueError("Simulator identity mismatch")
    if digest(ROOT / "configs/experiments/E003.json") != CONFIG["limits_sha256"]:
        raise ValueError("Limits changed")
    for item in INPUTS:
        if digest(ws / item) != v1["native_hashes"][Path(item).name]:
            raise ValueError(item)
    files = [
        ws / f
        for f in [
            *INPUTS,
            "install/lib/go2_x5_planning/ee_trajectory_node",
            "install/share/go2_x5_ocs2/launch/go2_x5_ros_mpc.launch.py",
            "src/ctrl/rl_sar/src/rl_sar/src/rl_sim_mujoco.cpp",
            SCENE,
            str(Path(SCENE).with_name("go2_x5.xml")),
        ]
    ]
    files.extend(ws.glob("install/lib/python*/site-packages/go2_x5_planning/ee_trajectory*.py"))
    fingerprint = sources(ws, files)
    for k, h in CONFIG["planner"].items():
        if fingerprint[k] != h:
            raise ValueError(k)
    return binary, dict(
        **revision(),
        trial="hold",
        seed=None,
        config=CFG,
        model=model.digest,
        native_build=build,
        inputs=fingerprint,
        code=code(),
        mujoco=mujoco.__version__,
        joints=model.mapping,
        actuator_order=model.drives,
        timestep=model.model.opt.timestep,
        layout=V1,
        nq=25,
        nu=18,
        protocol=CONFIG,
        experiment_id="E003-R1",
        domain=72,
        render="Xvfb 800x600x24 software LP=2",
        policy="native DDP",
    )


def execute(folder, ws, binary, model):
    env = dict(
        os.environ,
        WBC_ROS_DOMAIN_ID="72",
        RUA_STATE_FILE=str(folder / "sim.bin"),
        GO2_FAST_VIEW="1",
        LIBGL_ALWAYS_SOFTWARE="1",
        LP_NUM_THREADS="2",
        ROS_LOG_DIR=str(folder / "logs"),
    )
    cmd = [
        "xvfb-run",
        "-a",
        "-s",
        "-screen 0 800x600x24",
        "bash",
        "-ec",
        'source local_mujoco/env-local.sh; exec /usr/bin/python3 -u "$@"',
        "ros-probe",
        str(ROOT / "scripts/native/r1_probe.py"),
        str(folder),
        str(binary),
    ]
    reader = Reader(folder, model)
    with (folder / "probe.log").open("x") as log:
        proc = subprocess.Popen(
            cmd, cwd=ws, env=env, start_new_session=True, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            while proc.poll() is None:
                frames = list(reader.read(0.035))
                if frames:
                    publish(folder, frames[-1])
                time.sleep(0.024)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGINT)
            rc = proc.wait()
    return rc


def score(result, fs, condition, events):
    v = result["v1"]
    ok = (
        v["reported"]
        and result["hold"]["strict"] == "PASS"
        and all(
            result["load"][k]
            for k in ("task_floating.info", "arx5_ac1_floating.urdf", "EE reference manager")
        )
    )
    outcome = "UNVERIFIED"
    m = result["motion"][0] if result["motion"] else {}
    if condition == "H0":
        h = [f for f in fs if f["skill"] == "R1_drift"]
        from rua.evaluation.r1 import movement

        result["natural"] = movement(h)
        outcome = (
            "PASS" if result["natural"]["peak_mm"] <= CFG["max_hold_tcp_drift_m"] * 1000 else "FAIL"
        )
    elif condition == "E2":
        a = next((v for _, k, v in events if k == "active_at_cancel"), None)
        result["cancel_phase"] = a
        if a and a["active"] and m.get("activity") and 1 <= a["controller"] - a["epoch"] < 2.5:
            outcome = result["hold"]["strict"]
    elif m.get("activity"):
        if condition in ("M0", "G0"):
            outcome = "PASS" if m["tracking"] and m["duration_s"] >= 3.5 else "FAIL"
        else:
            outcome = m["status"]
    result.update(
        evidence="PASS" if ok else "FAIL",
        physical=outcome,
        task_success=None,
        status=outcome if ok else "FAIL",
        condition=condition,
    )
    return bool(ok and (condition == "H0" or m.get("activity")))


def run(ws, condition, block, expected=None):
    model = NativeModel(ws / SCENE)
    binary, spec = identity(ws, model)
    if spec["git_dirty"] is not False:
        raise RuntimeError("Require clean frozen revision")
    if expected and spec != expected:
        raise RuntimeError("Execution identity changed")
    folder = run_dir(OUT, "runs")
    print(block, condition, folder.name, flush=True)
    write_json(
        folder / "manifest.json",
        dict(**spec, condition=condition, block=block, started=time.time(), mono=time.monotonic()),
    )
    result = dict(
        run=folder.name,
        condition=condition,
        status="TECHNICAL_ERROR",
        evidence="UNVERIFIED",
        physical="UNVERIFIED",
        task_success=None,
    )
    try:
        rc = execute(folder, ws, binary, model)
        write_json(
            folder / "exit.json", dict(returncode=rc, finished=time.time(), mono=time.monotonic())
        )
        if rc:
            print((folder / "probe.log").read_text()[-1200:], flush=True)
            raise RuntimeError("Native probe stopped")
        result, fs = read_trial(folder, model)
        events = [json.loads(s) for s in (folder / "ros.jsonl").read_text().splitlines()]
        result["ready"] = score(result, fs, condition, events)
        result["block"] = block
        from rua.evaluation.record import encode

        with (folder / "frames.jsonl").open("x") as out:
            for f in fs[::4]:
                out.write(encode(f) + "\n")
    except Exception:
        result.update(status="TECHNICAL_ERROR", ready=False, condition=condition)
        (folder / "failure.txt").write_text(traceback.format_exc())
        traceback.print_exc()
    finally:
        write_json(folder / "metrics.json", result)
        write_json(
            folder / "hashes.json", sources(folder, [p for p in folder.iterdir() if p.is_file()])
        )
    print(result["status"], "ready", result.get("ready"), flush=True)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workspace", type=Path)
    p.add_argument("stage", choices=["pilot", "confirm", "base-pilot", "base-confirm"])
    p.add_argument("--only", choices=["H0", "M0", "C2", "E2", "G0", "G+", "G-"])
    a = p.parse_args()
    ws = a.workspace.resolve()
    lock = (ROOT / "outputs/.native.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    _, spec = identity(ws, NativeModel(ws / SCENE))
    base = a.stage.startswith("base")
    blocks = CONFIG["base_blocks" if base else "confirm_blocks"]

    def past(stage, name, require_pass):
        for p in sorted((OUT / "runs").glob("*/manifest.json"), reverse=True):
            m = json.loads(p.read_text())
            if m["condition"] != name or m["block"] != stage:
                continue
            if not all(m[k] == v for k, v in spec.items()):
                continue
            r = json.loads((p.parent / "metrics.json").read_text())
            h = json.loads((p.parent / "hashes.json").read_text())
            if not all(digest(p.parent / n) == x for n, x in h.items()):
                raise RuntimeError("Changed evidence")
            if r.get("ready") and (not require_pass or r["status"] == "PASS"):
                return
            break
        raise RuntimeError(f"BLOCKED prerequisite: {stage} {name}")

    if base:
        for i in range(1, 4):
            for name in ("M0", "C2"):
                past("confirm" + str(i), name, True)
    if a.stage.endswith("pilot"):
        if a.only and a.only not in blocks[0]:
            raise ValueError("Wrong pilot")
        plan = [(a.stage, [a.only] if a.only else blocks[0])]
    else:
        if a.only:
            raise ValueError("Run interleaved blocks")
        for name in blocks[0]:
            past("base-pilot" if base else "pilot", name, False)
        plan = [(a.stage + str(i), b) for i, b in enumerate(blocks, 1)]
    passed = True
    for stage, names in plan:
        for name in names:
            result = run(ws, name, stage, spec)
            passed &= result["status"] == "PASS"
            if not result.get("ready"):
                return 2
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())
