"""A passive scheduler witness only, with two counting callbacks."""

import csv
import subprocess
from pathlib import Path

from r7_common import R6, read, require, sha, write
from r13_registry import ORIGINAL, ROOT, reserve
from r13_slice import MODEL, TREE

SRC = TREE / "src/rl_sar"
CORE = SRC / "library/core"
HEADER = CORE / "loop/loop.hpp"
CPP = SRC / "src/rl_sim_mujoco.cpp"
WATCH = Path(__file__).parent / "runtime13/wall.cpp"


def main():
    folder = reserve(
        "scheduler-dev",
        "passive wall scheduling",
        [
            "Use the installed source LoopFunc at measured R6 periods with read-only counters on one passive frame",
            "Check whether stopping integration alone inhibits wall callbacks, independent of OCS2 or a policy",
            "If the same frame is revisited, a physics-only quota cannot qualify the existing callbacks.",
        ],
    )
    cfg = TREE / "policy/go2_x5/base.yaml"
    (run,) = R6.glob("runs/*83e643a0")
    log = (run / "sim.log").read_text(errors="replace")
    require(
        "loop_control, period: 5ms" in log
        and "loop_rl, period: 20ms" in log
        and "dt: 0.005" in cfg.read_text()
        and "decimation: 4" in cfg.read_text(),
        "scheduler period",
    )
    require(
        sha(HEADER) == "e70f369b402eb600937af357e7db6293d84de1a082297035b116749566fa5a05", "loop"
    )
    lib = MODEL / "lib/libmujoco.so.3.2.7"
    require(sha(lib) == read(ROOT / "B1/loaded.json")["lib"], "physics")
    exe = folder / "wall"
    cmd = [
        "c++",
        "-std=c++17",
        "-pthread",
        "-O2",
        "-I",
        str(CORE / "loop"),
        "-I",
        str(CORE / "logger"),
        "-I",
        str(MODEL / "include"),
        str(WATCH),
        str(lib),
        "-Wl,-rpath," + str(lib.parent.resolve()),
        "-o",
        str(exe),
    ]
    write(
        folder / "build.json",
        dict(
            cmd=cmd,
            pins={
                str(k): sha(k)
                for k in (
                    HEADER,
                    CPP,
                    cfg,
                    ORIGINAL,
                    CORE / "logger/logger.hpp",
                    WATCH,
                    lib,
                    run / "sim.log",
                )
            },
        ),
    )
    with (folder / "log.txt").open("x") as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=30)
        subprocess.run(
            [exe, ROOT / "B1-slice/plant.xml", folder / "calls.csv"],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=5,
        )
    with (folder / "calls.csv").open() as f:
        rows = list(csv.DictReader(f))
    require(len({(r["sim_s"], r["position_rad"], r["velocity_rad_s"]) for r in rows}) == 1, "drift")
    counts = {name: sum(r["role"] == name for r in rows) for name in ("fast", "slow")}
    result = dict(
        views=counts,
        wall_ms=(int(rows[-1]["wall_ns"]) - int(rows[0]["wall_ns"])) / 1e6,
        sim_s=float(rows[0]["sim_s"]),
        controller=False,
        policy=False,
        binary=sha(exe),
    )
    write(folder / "result.json", result)
    print(result)


if __name__ == "__main__":
    main()
