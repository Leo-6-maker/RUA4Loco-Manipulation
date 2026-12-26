"""H0 only. Use isolated local binary pairs and the existing R2 lifecycle."""

import argparse
import mmap
import random
import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import run_e003_r2 as r2

from rua.evaluation.r1 import ROOT
from rua.evaluation.r3 import qualified
from rua.evaluation.record import write_json
from rua.studio.feed import own
from rua.studio.native import SCENE, NativeModel, digest

ROOT3 = ROOT / "outputs/E003-R3"
BUILD = Path.home() / ".cache/rua-e003-r3/pair1"
SPEC = r2.read(ROOT / "configs/experiments/E003-R3.json")


def drain(folder, done):
    path = folder / "samples.map"
    while not path.exists() or path.stat().st_size < (65536 + 1) * 256:
        if done.wait(0.01):
            raise ValueError("Missing state buffer")
    n = 0
    with (
        path.open("rb") as source,
        mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as buf,
        (folder / "sim.bin").open("xb", buffering=0) as out,
    ):
        while True:
            final = done.is_set()
            size, overflow = struct.unpack_from("<Qd", buf)
            if overflow or size > 65536 or size < n:
                raise ValueError("State buffer fault")
            if size > n:
                if out.write(buf[(n + 1) * 256 : (size + 1) * 256]) != (size - n) * 256:
                    raise OSError("Short drain")
                n = size
            if final:
                break
            done.wait(0.004)
    return n


def execute(folder, ws, binary, old):
    done = Event()
    with ThreadPoolExecutor(1) as pool:
        drain_job = pool.submit(drain, folder, done)
        try:
            return r2.execute(folder, ws, binary, old)
        finally:
            done.set()
            n = drain_job.result(timeout=5)
            write_json(folder / "buffer.json", dict(rows=n, capacity=65536, overflow=False))


def state(ws):
    if list(Path("/dev/input").glob("js*")):
        raise RuntimeError("Joystick present")
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = f.read_bytes().split(b"\0")
        except (PermissionError, FileNotFoundError, ProcessLookupError):
            continue
        if any(
            v == b"rua.studio.worker"
            or v.endswith(
                (
                    b"/rl_sim_mujoco",
                    b"/go2_x5_ocs2_node",
                    b"/mobile_manipulator_mpc_node",
                    b"/pair1/fixed",
                    b"/pair1/legacy",
                )
            )
            for v in args[:5]
        ):
            raise RuntimeError("Occupied")
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "if (Get-Process | Where-Object {$_.MainWindowTitle -like 'RUA Studio*'}) {exit 3}",
        ],
        check=True,
    )
    _, spec = r2.identity(ws, NativeModel(ws / SCENE), "E003-R3", False)
    if digest(BUILD / "build.json") != SPEC["build_sha256"]:
        raise ValueError("Pair changed")
    pair = r2.read(BUILD / "build.json")
    for d, k in ((ws, "inputs"), (BUILD, "products")):
        for f, h in pair[k].items():
            if digest(d / f) != h:
                raise ValueError(f)
    header = ROOT / "scripts/native/mailbox.hpp"
    if digest(header) != pair["header"] or digest(BUILD.parent / "build_local.py") != pair["probe"]:
        raise ValueError("Local implementation mismatch")
    spec["code"]["scripts/native/mailbox.hpp"] = digest(header)
    spec["pair"] = pair
    spec["r3"] = spec.pop("r2")
    return spec


def attempt(ws, stage):
    spec = state(ws)
    records = sorted((ROOT3 / "runs").glob("*/manifest.json"))
    rng = random.Random(SPEC["order_seed"])
    if [rng.sample(SPEC["pilot"], 2) for _ in range(5)] != SPEC["order"]:
        raise ValueError("Order")
    order = SPEC["pilot"] + sum(SPEC["order"], [])
    for i, p in enumerate(records):
        prev = r2.read(p)
        if (
            prev["git_commit"] != spec["git_commit"]
            or prev["group"] != order[i]
            or prev["code"] != spec["code"]
        ):
            raise ValueError("Frozen cohort mismatch")
        for f, h in r2.read(p.parent / "hashes.json").items():
            if digest(p.parent / f) != h:
                raise ValueError(f)
        if not r2.read(ROOT3 / "gates" / (p.parent.name + ".json"))["admit"]:
            raise ValueError("Stopped")
    n = len(records)
    if stage != ("pilot" if n < 2 else "confirm") or n >= len(order):
        raise ValueError("Budget or pilot")
    variant = order[n]
    spec["build_id"] = spec["pair"]["products"][variant][:12]
    result = r2.run(
        ws,
        spec,
        BUILD / variant,
        "H0",
        stage,
        n + 1 if n < 2 else n - 1,
        "batch",
        group=variant,
        executor=execute,
        count=2 if stage == "pilot" else 10,
    )
    folder = ROOT3 / "runs" / result["run"]
    gate = ROOT3 / "gates" / (folder.name + ".json")
    gate.parent.mkdir(exist_ok=True)
    try:
        check = qualified(folder, variant)
        state(ws)
        write_json(gate, dict(admit=True, **check))
        print(folder.name, variant, check["ms"], flush=True)
    except Exception as e:
        write_json(gate, dict(admit=False, error=str(e)))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("stage", choices=["pilot", "confirm"])
    args = parser.parse_args()
    ws = args.workspace.resolve()
    with own(ws, r2.OUT):
        attempt(ws, args.stage)
