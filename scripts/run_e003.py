"""Launch a bounded local simulator trial without changing the original workspace."""

import argparse
import fcntl
import json
import os
import signal
import subprocess
import time
from pathlib import Path

import mujoco

from rua.evaluation.native import reduce_trial
from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, NativeModel, digest
from rua.studio.native_stream import Reader, publish

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/experiments/E003.json"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workspace", type=Path)
    p.add_argument("--probe", type=Path, default=Path.home() / ".cache/rua-e003")
    p.add_argument("--trial", choices=("hold", "track", "base"), default="hold")
    args = p.parse_args()
    lock_root = ROOT / "outputs"
    lock_root.mkdir(exist_ok=True)
    lock = (lock_root / ".native.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    ws = args.workspace.resolve()
    probe = args.probe.resolve()
    binary = probe / "rl_sim_observed"
    build = json.loads((probe / "build.json").read_text())
    if (
        digest(binary) != build["binary"]
        or digest(ws / "build/mujoco/bin/rl_sim_mujoco") != build["baseline"]
    ):
        raise RuntimeError("Build identity mismatch")
    native = NativeModel(ws / SCENE)
    files = [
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
    folder = run_dir(ROOT / "outputs", "E003")
    print(folder, flush=True)
    spec = {
        **revision(),
        "trial": args.trial,
        "seed": None,
        "config": json.loads(CONFIG.read_text()),
        "model": native.digest,
        "native_build": build,
        "inputs": {Path(f).name: digest(ws / f) for f in files},
        "code": {
            f.name: digest(f)
            for f in [
                Path(__file__),
                ROOT / "scripts/native/ros_probe.py",
                ROOT / "src/rua/studio/native.py",
                ROOT / "src/rua/studio/native_stream.py",
                ROOT / "src/rua/evaluation/native.py",
            ]
        },
        "mujoco": mujoco.__version__,
        "joints": native.mapping,
        "actuator_order": native.drives,
        "timestep": native.model.opt.timestep,
        "nmesh": native.model.nmesh,
        "started": time.time(),
    }
    write_json(folder / "manifest.json", spec)
    env = {
        **os.environ,
        "WBC_ROS_DOMAIN_ID": "72",
        "RUA_STATE_FILE": str(folder / "sim.bin"),
        "GO2_FAST_VIEW": "1",
        "LIBGL_ALWAYS_SOFTWARE": "1",
        "LP_NUM_THREADS": "2",
        "ROS_LOG_DIR": str(folder / "logs"),
    }
    cmd = [
        "xvfb-run",
        "-a",
        "-s",
        "-screen 0 800x600x24",
        "bash",
        "-ec",
        'source local_mujoco/env-local.sh; exec /usr/bin/python3 -u "$@"',
        "ros-probe",
        str(ROOT / "scripts/native/ros_probe.py"),
        str(folder),
        str(binary),
    ]
    proc = subprocess.Popen(cmd, cwd=ws, env=env, start_new_session=True)
    reader = Reader(folder, native)
    try:
        while proc.poll() is None:
            frames = list(reader.read(0.035))
            if frames:
                publish(folder, frames[-1])
            time.sleep(0.024)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGINT)
        code = proc.wait()
    write_json(folder / "exit.json", dict(returncode=code, finished=time.time()))
    if (folder / "ros.jsonl").exists():
        result = reduce_trial(folder, native)
        print(json.dumps(result, ensure_ascii=False))
        return code or int(not result["reported"])
    return code or 1


if __name__ == "__main__":
    raise SystemExit(main())
