"""Isolated E003-R2 / S1 attempts. A single native owner and a single HOLD request."""

import argparse
import json
import os
import signal
import subprocess
import time
import traceback
from pathlib import Path

import run_e003_r1 as baseline

from rua.evaluation.r1 import ROOT, read_trial, sources
from rua.evaluation.r2 import hold_chain, layers, response
from rua.evaluation.record import encode, run_dir, write_json
from rua.studio.feed import Broadcast, own
from rua.studio.native import SCENE, NativeModel, digest

CACHE = Path.home() / ".cache/rua-e003-r2"
OUT = ROOT / "outputs"


def read(path):
    return json.loads(path.read_text())


def identity(ws, model, experiment, old):
    exe, spec = baseline.identity(ws, model)
    if spec["git_dirty"] is not False:
        raise RuntimeError("Require clean tree")
    build = read(CACHE / "build.json")
    if build["probe"] != digest(ROOT / "scripts/native/build_r2.py"):
        raise ValueError("Probe mismatch")
    for prefix, key in ((ws, "inputs"), (CACHE, "products")):
        for name, h in build[key].items():
            if digest(prefix / name) != h:
                raise ValueError(name)
    f = ROOT / "configs/experiments" / (experiment + ".json")
    spec["code"].update(
        sources(ROOT, [f, ROOT / "docs/protocols" / (experiment.replace("-", "_") + ".md")])
    )
    spec.update(
        experiment_id=experiment,
        build_id=("v1" if old else build["products"]["sim"][:12]),
        trace_build=build,
        r2=read(f),
        layout2="mmap-88x65536-v1",
        trial="hold",
        host=os.uname().release,
    )
    return (exe if old else CACHE / "sim"), spec


def execute(folder, ws, binary, old):
    env = dict(
        os.environ,
        WBC_ROS_DOMAIN_ID="72",
        RUA_STATE_FILE=str(folder / "sim.bin"),
        GO2_FAST_VIEW="1",
        LIBGL_ALWAYS_SOFTWARE="1",
        LP_NUM_THREADS="2",
        ROS_LOG_DIR=str(folder / "logs"),
    )
    if not old:
        env.update(RUA_TRACE=str(folder), RUA_OVERLAY=str(CACHE))
    cmd = [
        "xvfb-run",
        "-a",
        "-s",
        "-screen 0 800x600x24",
        "bash",
        "-ec",
        'source local_mujoco/env-local.sh; exec /usr/bin/python3 -u "$@"',
        "r2-probe",
        str(ROOT / "scripts/native/r2_probe.py"),
        str(folder),
        str(binary),
    ]
    with (folder / "probe.log").open("x") as log:
        proc = subprocess.Popen(
            cmd, cwd=ws, env=env, start_new_session=True, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            return proc.wait(timeout=210)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGINT)
                proc.wait(timeout=25)


def run(
    ws,
    spec,
    binary,
    condition,
    stage,
    slot,
    mode,
    old=False,
    group=None,
    *,
    executor=execute,
    count=None,
):
    model = NativeModel(ws / SCENE)
    folder = run_dir(OUT / spec["experiment_id"], "runs")
    print(stage, slot, condition, group, folder.name, flush=True)
    spec = dict(
        spec,
        condition=condition,
        block=stage,
        group=group,
        runner_mode=mode,
        index=slot,
        count=count or (15 if stage == "confirm" else 5 if stage == "pilot" else 1),
        started=time.time(),
        mono=time.monotonic(),
    )
    write_json(folder / "manifest.json", spec)
    result = dict(
        run=folder.name,
        status="TECHNICAL_ERROR",
        condition=condition,
        technical="TECHNICAL_ERROR",
        evidence="UNVERIFIED",
        physical="UNVERIFIED",
        task_success=None,
        ready=False,
    )
    live = Broadcast(OUT, folder, spec, model)
    last = None
    reason = ""
    try:
        rc = executor(folder, ws, binary, old)
        write_json(
            folder / "exit.json", dict(returncode=rc, mono=time.monotonic(), unix=time.time())
        )
        ev = [json.loads(s) for s in (folder / "ros.jsonl").read_text().splitlines()]
        chain = {"class": "UNVERIFIED"} if old else hold_chain(folder, ev)
        result["chain"] = chain
        result["exits"] = [v for t, k, v in ev if k == "exit"]
        if rc or result["exits"] != [0, 0]:
            print((folder / "probe.log").read_text()[-700:], flush=True)
            raise RuntimeError("Probe or native child stopped")
        parsed, fs = read_trial(folder, model)
        ok = baseline.score(parsed, fs, condition, ev)
        result.update(parsed)
        result["technical"] = "PASS"
        result["response"] = response(fs, result)
        if not old:
            result["layers"] = layers(folder, model, fs, ev)
            ok = (
                ok
                and chain["class"] == "PASS"
                and chain["callbacks"] == 1
                and chain["cycles"] == result["layers"]["control_samples"]
            )
        result["ready"] = bool(ok)
        if not ok:
            result.update(status="FAIL", evidence="FAIL")
        last = fs[-1]
        last["state"] = "done" if result["status"] == "PASS" else "failed"
        with (folder / "frames.jsonl").open("x") as out:
            for f in [*fs[:-1:4], last]:
                out.write(encode(f) + "\n")
        reason = chain["class"] if not ok else "complete"
    except Exception as exc:
        reason = str(exc)
        result.update(status="TECHNICAL_ERROR", technical="TECHNICAL_ERROR", ready=False)
        (folder / "failure.txt").write_text(traceback.format_exc())
        traceback.print_exc()
    finally:
        result.update(block=stage, group=group)
        result["display"] = live.close(result["status"], reason, last)
        write_json(folder / "metrics.json", result)
        write_json(
            folder / "hashes.json", sources(folder, [p for p in folder.iterdir() if p.is_file()])
        )
    print(result["status"], result.get("chain", {}).get("class"), result["ready"], flush=True)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ws", type=Path)
    p.add_argument("stage", choices=["debug", "baseline", "recheck", "pilot", "confirm"])
    p.add_argument("--mode", choices=["batch", "observe"], default="batch")
    p.add_argument("--s1", choices=list("ABCDE"))
    p.add_argument("--slot", type=int)
    p.add_argument("--screen", type=Path)
    a = p.parse_args()
    ws = a.ws.resolve()
    experiment = "E003-S1" if a.s1 else "E003-R2"
    old = a.stage == "baseline"
    with own(ws, OUT):
        binary, spec = identity(ws, NativeModel(ws / SCENE), experiment, old)
        order = spec["r2"]["order"]
        schedule = (
            order[0] if a.stage == "pilot" else sum(order, []) if a.stage == "confirm" else ["H0"]
        )
        if a.stage in ("pilot", "confirm") and not a.s1:
            if a.mode != "batch":
                raise ValueError("Batch only")
            screen = read(a.screen)
            if (
                not screen["valid"]
                or screen["model"] != spec["model"]
                or screen["code"] != digest(ROOT / "scripts/check_r2_path.py")
            ):
                raise ValueError("Negative path blocked")
        for slot, key in enumerate(schedule, 1):
            if a.slot and slot != a.slot:
                continue
            if a.s1 and a.stage in ("pilot", "confirm") and a.s1 != key:
                continue
            paths = sorted((OUT / experiment / "runs").glob("*/manifest.json"))
            records = [(read(f), f.parent) for f in paths]
            if a.stage in ("pilot", "confirm"):
                if a.s1 and a.mode != ("batch" if key == "A" else "observe"):
                    raise ValueError("Mismatched S1 mode")
                if any(
                    m["block"] == a.stage
                    and m["index"] == slot
                    and m["git_commit"] == spec["git_commit"]
                    for m, _ in records
                ):
                    raise ValueError("Attempt already recorded")
                if a.stage == "confirm" and sum(m["block"] == "confirm" for m, _ in records) >= 15:
                    raise ValueError("Budget")
                if records and not read(records[-1][1] / "metrics.json")["ready"]:
                    raise ValueError("Stop, diagnose and recheck H0")
                if a.stage == "confirm":
                    for label in order[0]:
                        if not any(
                            m["block"] == "pilot"
                            and (m["group"] or m["condition"]) == label
                            and m["git_commit"] == spec["git_commit"]
                            and read(f / "metrics.json")["ready"]
                            for m, f in records
                        ):
                            raise ValueError("Missing technical pilot: " + label)
                if not records and (a.stage != "pilot" or slot != 1):
                    raise ValueError("First H0 required")
            r = run(ws, spec, binary, "H0" if a.s1 else key, a.stage, slot, a.mode, old, a.s1)
            if not r["ready"]:
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
