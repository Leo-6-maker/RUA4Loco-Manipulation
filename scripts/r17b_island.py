"""Offline-only work queue. No simulator, controller, hardware or outside ROS graph."""

import sys
from pathlib import Path

from r7_common import git, read, require, sha, write
from r12_life import PRIVATE
from r13_environment import island
from r17_close import inspect
from r17_island import MPC, TASK, URDF

BASE = "076c37a1a64200b80241a75654d059d1da45edf7"
OLD = Path("../rua-sys0-r17/outputs/SYS0-R17")
ROOT = Path("outputs/SYS0-R17B/b01")
PLAN = "88b8ef29eb2c58ede3b4f98a69d47009ec42ac03adc80c6f4e9a3dbaf85aaa1e"


def validate():
    require(git("-C", str(OLD), "rev-parse", "HEAD") == BASE, "old tree moved")
    seal = OLD / "seal.json"
    require(sha(seal) == "bfeaf2b3776107533c6398000a39a62ee8ce532bc6f2a1b4b58e3d498cff5d9c", "seal")
    for k, v in read(seal).items():
        require(sha(OLD / k) == v, k)
    require(inspect() == read(OLD / "verified/source_map.json"), "installation drift")
    require(sha(ROOT / "inputs/SYS0-R17B-Codex-Plan.md") == PLAN, "plan")
    for name in ("assist.json", "snapshot.json"):
        require(sha(ROOT / "inputs" / name) == sha(OLD / "c01/inputs" / name), name)
    return next((OLD / "c02/G2/runs").glob("*/ros.jsonl")).resolve()


def run(case, group):
    require(case in ("WX", "F") and group in ("dev", "check"), "no native path")
    require(not git("status", "--porcelain"), "dirty")
    history = validate()
    src = Path("scripts")
    directory = ROOT / (case + "-" + group)
    directory.mkdir()
    write(
        directory / "manifest.json",
        dict(
            version=git("rev-parse", "HEAD"),
            base=BASE,
            scope="private",
            run=case,
            inputs={
                str(p): sha(p)
                for p in [
                    history,
                    TASK,
                    MPC,
                    URDF,
                    *src.glob("r17*.py"),
                    Path("src/rua/harness/handoff_window.py"),
                ]
            },
        ),
    )
    program = (
        PRIVATE.split("lttng-sessiond")[0]
        + """
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
export OCS2_CODEGEN_DIR="$1/cache" OPENBLAS_NUM_THREADS=1
/usr/bin/python3 -Bu "$2/$3.py"
"""
    )
    island(
        directory,
        src,
        "r17b_windows" if case == "WX" else "r17b_worker",
        program,
        dict(TAG=case, TASK=str(TASK), MPC=str(MPC), URDF=str(URDF), R17_G2=str(history)),
    )
    print(read(directory / "summary.json"))


if __name__ == "__main__":
    run(*sys.argv[1:])
