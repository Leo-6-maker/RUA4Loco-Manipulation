"""Pre-registered stationary unladen preflight only. No trajectory or base publisher."""

import argparse
import os
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import run_e003_r3 as r3
from build_sys0 import CACHE, HEADERS, WS
from check_e005 import need, read, sha
from check_finger_fixture import asset_hashes
from sys0_bench import CONFIG, ROOT

from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.feed import own

REPO = Path.cwd()


def execute(folder, ws, binary, old, *, overlay=None, private_cache=None):
    scene = ROOT / "bench" / read(folder / "manifest.json")["sys0"]["bench"] / "scene.xml"
    env = dict(
        os.environ,
        WBC_ROS_DOMAIN_ID="72",
        RUA_STATE_FILE=str(folder / "sim.bin"),
        GO2_FAST_VIEW="1",
        LIBGL_ALWAYS_SOFTWARE="1",
        LP_NUM_THREADS="2",
        ROS_LOG_DIR=str(folder / "logs"),
        RUA_TRACE=str(folder),
        RUA_OVERLAY=str(overlay or r3.r2.CACHE),
        SYS0_SCENE=str(scene.resolve()),
    )
    prefix = ""
    if private_cache is not None:
        private_cache.mkdir(parents=True, exist_ok=False)
        env["RUA_PRIVATE_CACHE"] = str(private_cache.resolve())
        prefix = 'export OCS2_CODEGEN_DIR="$RUA_PRIVATE_CACHE"; '
    cmd = [
        "xvfb-run",
        "-a",
        "-s",
        "-screen 0 800x600x24",
        "bash",
        "-ec",
        "source local_mujoco/env-local.sh; " + prefix + 'exec /usr/bin/python3 -u "$@"',
        "sys0",
        str(REPO / "scripts/native/sys0_probe.py"),
        str(folder),
        str(binary),
    ]
    stop = Event()
    with ThreadPoolExecutor(1) as pool, (folder / "probe.log").open("x") as log:
        drain = pool.submit(r3.drain, folder, stop)
        try:
            proc = subprocess.Popen(
                cmd, cwd=ws, env=env, start_new_session=True, stdout=log, stderr=subprocess.STDOUT
            )
            deadline = time.monotonic() + 210
            loaded = {}
            try:
                while proc.poll() is None:
                    if time.monotonic() > deadline:
                        raise TimeoutError("probe")
                    if (folder / "hand.map").exists() and len(loaded) < 4:
                        for p in Path("/proc").glob("[0-9]*/exe"):
                            try:
                                exe = p.resolve(strict=True)
                                if (
                                    exe.name
                                    in ("fixed", "go2_x5_ocs2_node", "mobile_manipulator_mpc_node")
                                    and exe.name not in loaded
                                ):
                                    loaded[exe.name] = dict(pid=p.parent.name, sha=sha(p))
                                    if exe.name == "fixed":
                                        maps = (p.parent / "maps").read_text().splitlines()
                                        for line in maps:
                                            if (
                                                "libmujoco.so" in line
                                                and Path(line.split()[-1]).is_file()
                                            ):
                                                loaded["libmujoco"] = sha(Path(line.split()[-1]))
                                                break
                            except (OSError, RuntimeError):
                                continue
                    time.sleep(0.25)
                write_json(folder / "loaded.json", loaded)
                return proc.returncode
            finally:
                for sig, sec in [(signal.SIGINT, 25), (signal.SIGTERM, 4), (signal.SIGKILL, 3)]:
                    if proc.poll() is not None:
                        break
                    os.killpg(proc.pid, sig)
                    try:
                        proc.wait(timeout=sec)
                    except subprocess.TimeoutExpired:
                        continue
        finally:
            stop.set()
            size = drain.result(timeout=5)
            write_json(folder / "buffer.json", dict(rows=size, capacity=65536, overflow=False))


def run(stage, bench, build, admission=None):
    reg = run_dir(ROOT, "registration")
    print(reg, flush=True)
    write_json(
        reg / "slot.json",
        dict(
            **revision(), stage=stage, bench=bench, build=build, admission=admission, config=CONFIG
        ),
    )
    with own(WS, r3.r2.OUT):
        spec = r3.state(WS)
        need(sha(ROOT / "plan.md") == CONFIG["plan_sha256"], "plan")
        need(sha(Path("configs/experiments/E003.json")) == CONFIG["limits_sha256"], "limits")
        model = ROOT / "bench" / bench
        results = read(model / "result.json")
        info = read(ROOT / "build" / build / "build.json")
        binary = CACHE / build / "fixed"
        need(
            info["original"] == spec["pair"]["products"]["fixed"] and sha(binary) == info["native"],
            "binary",
        )
        need(all(sha(p) == info["headers"][str(p)] for p in HEADERS), "hand")
        need(
            sha(model / "go2_x5.xml") == results["model"]["xml"]
            and results["model"]["assets"] == asset_hashes(),
            "assets",
        )
        need(
            sha(model / "scene.xml") == sha(WS / r3.SCENE)
            and len(results["tests"]) == 9
            and all(x["passed"] for x in results["tests"]),
            "fixture",
        )
        need(sha(CACHE / build / "receiver_test") == info["test"], "receipt tests")
        subprocess.run([CACHE / build / "receiver_test"], check=True)
        for proc in Path("/proc").glob("[0-9]*/exe"):
            try:
                if proc.resolve(strict=True).name == "fixed":
                    raise ValueError("Another simulator")
            except OSError:
                continue
        prior = sorted((ROOT / "runs").glob("*/manifest.json"))
        need(len(prior) < 2 and CONFIG["preflight"][len(prior)] == stage, "slot or order")
        if stage == "fingers":
            gate = read(ROOT / "review" / admission / "result.json")
            need(gate["unloaded_pass"] and gate["run"] == prior[0].parent.name, "stand")
            prev = read(prior[0])
            need(
                prev["sys0"]["build"] == build
                and prev["sys0"]["bench"] == bench
                and prev["git_commit"] == spec["git_commit"],
                "freeze",
            )
        meta = dict(
            stage=stage,
            bench=bench,
            build=build,
            binary=info["native"],
            model=results["model"]["xml"],
            projected="first 25 for R3 FK and arm checks only",
            config=CONFIG,
            code={
                str(p): sha(p)
                for p in [
                    Path(__file__),
                    Path("scripts/native/sys0_probe.py"),
                    Path("scripts/review_sys0.py"),
                    Path("docs/protocols/NATIVE_SYS0.md"),
                ]
            },
        )
        spec.update(sys0=meta, build_id=info["native"][:12], experiment_id="SYS0")
        result = r3.r2.run(
            WS,
            spec,
            binary,
            "H0",
            "preflight",
            len(prior) + 1,
            "batch",
            group=stage,
            executor=execute,
            count=2,
        )
        write_json(reg / "result.json", dict(run=result["run"], status=result["status"]))
        r3.state(WS)
    with own(WS, r3.r2.OUT):
        need(
            subprocess.run(["pgrep", "-x", "fixed"], stdout=subprocess.DEVNULL).returncode == 1,
            "cleanup",
        )
        write_json(
            reg / "cleanup.json",
            dict(locks_reacquired=True, checked=r3.state(WS)["pair"]["products"]),
        )
    print(result["run"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=CONFIG["preflight"])
    p.add_argument("bench")
    p.add_argument("build")
    p.add_argument("--admission")
    run(**vars(p.parse_args()))
