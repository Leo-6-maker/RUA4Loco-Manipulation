"""Bounded cold-SLQ comparison on archived inputs. No ROS or hardware endpoints."""

import os
import re
import subprocess
import traceback
from pathlib import Path

import mujoco as mj
import numpy as np
from check_e005 import need, read, sha
from grasp_build import ROOT
from handoff_data import BENCH, deg
from reach_backend import WS
from reach_nodes import TASK, URDF

from rua.evaluation.r1_request import request
from rua.evaluation.record import revision, run_dir, write_json

CFG = read(Path("configs/experiments/SYS0_R4.json"))
A3 = Path("../rua-sys0-r3/outputs/SYS0-R3/audit") / CFG["audit"]
EXE = ROOT / "predict-build/20261222T055709.977338Z_765ce8e7/node"


def fresh(stage):
    folder = run_dir(ROOT, stage)
    print(folder, flush=True)
    head = revision()
    write_json(
        folder / "registration.json",
        dict(
            **head,
            stage=stage,
            settings=CFG,
            model=sha(BENCH / "go2_x5.xml"),
            urdf=sha(URDF),
            task=sha(TASK),
            sim=mj.__version__,
        ),
    )
    need(not head["git_dirty"] and sha(TASK) == CFG["task_sha"], "freeze")
    return folder


def modified(original, mult):
    need(mult in CFG["multipliers"], "factor")
    regex = r"(?ms)(^endEffector\s*\{[^}]*?\bmuPosition\s+)([\d.]+)"
    parts = re.split(regex, original)
    need(len(parts) == 4 and parts[2] == "10.0", "ambiguous weight")
    parts[2] = str(10.0 * mult)
    return "".join(parts)


def execute(out, snapshot, mult, exe=EXE, *, transform=modified):
    s = read(A3 / (snapshot + ".json"))
    y, b = s["selected"], s["bridge"]
    d = out / f"{snapshot}_{mult}"
    d.mkdir()
    cfg = d / "task.info"
    cfg.write_text(transform(TASK.read_text(), mult))
    payload = [y[5], b[74], y[3], *y[56:68], *s["target"], *y[44:56], *y[20:32]]
    (d / "input.txt").write_text(" ".join(map(str, payload)) + "\n")
    write_json(
        d / "registered.json",
        dict(
            snapshot=snapshot,
            mult=mult,
            cold=True,
            mode=s["mode"],
            original=sha(TASK),
            candidate=sha(cfg),
            executable=sha(exe),
            input=sha(d / "input.txt"),
            source=sha(A3 / (snapshot + ".json")),
            cache="private",
            actuation=False,
        ),
    )
    env = {
        **os.environ,
        "LD_LIBRARY_PATH": str(WS / "install/lib") + ":/opt/ros/jazzy/lib",
        "AMENT_PREFIX_PATH": str(WS / "install"),
        "ROS_PACKAGE_PATH": str(WS / "install/share"),
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
    }
    with (d / "raw.log").open("x") as log, (d / "solver.log").open("x") as err:
        task = subprocess.run(
            [exe.resolve(), cfg.resolve(), (d / "codegen").resolve(), URDF],
            input=(d / "input.txt").read_bytes(),
            stdout=log,
            stderr=err,
            cwd=d,
            env=env,
            timeout=CFG["screen"]["timeout_s"],
        )
    write_json(
        d / "exit.json",
        dict(exit=task.returncode, raw=sha(d / "raw.log"), stderr=sha(d / "solver.log")),
    )
    need(task.returncode == 0, "solver exit")


def collect(exe=EXE):
    out = fresh("cold")
    build = read(exe.parent / "build.json")
    need(
        build["source"] == sha(Path("scripts/native/grasp_predict.cpp"))
        and not build["revision"]["git_dirty"],
        "predictor",
    )
    need(sha(URDF) == read(A3 / "inputs.json")[str(URDF.relative_to(WS))], "URDF")
    for label in CFG["snapshots"]:
        for factor in CFG["multipliers"]:
            try:
                execute(out, label, factor, exe)
                print(
                    label,
                    factor,
                    next(
                        v
                        for v in (out / f"{label}_{factor}/raw.log").read_text().splitlines()
                        if v.startswith("STATUS")
                    ),
                    flush=True,
                )
            except Exception:
                (out / f"{label}_{factor}_failure.txt").write_text(traceback.format_exc())
                print(traceback.format_exc(), flush=True)


def envelope(ee, m, r, direction=1, *, continuous=False):
    # C/E as separate hypotheses, never sent. Bind each against its own measured pose.
    doc = request("C2" if direction == 1 else "E2")
    doc["ee"]["frame"] = "world"
    for point in doc["ee"]["waypoints"]:
        point["position"] = (r[:3] + point["position"]).tolist()
        point["quaternion_xyzw"] = r[3:].tolist()
    obj = ee.TaskTrajectory.from_dict(doc).bind(ee.Pose.from_state(m), None, 0.0)
    if continuous:
        # Only the archived constant single-point target is eligible in this offline adapter.
        obj.ee.start_pose = ee.Pose.from_state(r)
    series = []
    for k in range(26):
        ts, points, _ = obj.window(k * 0.1, 2.0, 0.05)
        series.extend((t, p.as_state()) for t, p in zip(ts, points, strict=True))
    ts, q = zip(*series, strict=True)
    q = np.asarray(q)
    gap = np.linalg.norm(m[:3] - r[:3]) * 1000
    dist = np.linalg.norm(q[:, :3] - m[:3], axis=1) * 1000
    first = next((t for t, v in zip(ts, dist, strict=True) if v > 10 + 1e-6), None)
    return dict(
        start_mm=gap,
        second_mm=dist[1],
        end_mm=dist[-1],
        bound_mm=max(dist),
        continuous_mm=max(gap, max(dist)),
        rewrite_mm=np.linalg.norm(q[0, :3] - r[:3]) * 1000,
        angle_deg=deg(m[3:], r[3:]),
        bad_s=first,
    )


def parse(d, kind):
    lines = [
        line.split()[1:]
        for line in (d / "raw.log").read_text().splitlines()
        if line.startswith(kind + " ")
    ]
    v = np.asarray(lines, float)
    need(v.size > 0 and np.isfinite(v).all(), "missing values")
    return v


if __name__ == "__main__":
    import sys

    collect(ROOT / "predict-build" / sys.argv[1] / "node")
