"""Reintegrate complete R30 branches and test the first HOLD motor output in isolation."""

import subprocess
import sys
from pathlib import Path

import mujoco as mj
from branches import digest, here, lab, o, obj
from r7_common import BENCH

out = o / "recheck"
exe = out / "measure30"


def build():
    out.mkdir(exist_ok=True)
    lib = Path(mj.__file__).parent
    subprocess.run(
        [
            "c++",
            "-O3",
            "-std=c++17",
            "-I" + str(lib / "include"),
            str(here / "replay.cpp"),
            str(lib / "libmujoco.so.3.2.7"),
            "-Wl,-rpath," + str(lib),
            "-o",
            str(exe),
        ],
        check=True,
    )


def run(p):
    target = out / (p.name + ".csv")
    if target.exists():
        return
    stamp = obj(p / "scenario.json")
    assert digest(p / "expected.bin") == stamp["history_hash"]
    feed = "".join(f"{idx} {(1300 + stamp['shift'] + idx) * 5 // 2}\n" for idx in stamp["ids"])
    temp = target.with_suffix(".part")
    assert not temp.exists()
    subprocess.run(
        [exe, BENCH / "scene.xml", o / "timing/pairs.txt", temp, p],
        input=feed,
        text=True,
        check=True,
    )
    temp.rename(target)
    print(p.name, flush=True)


if __name__ == "__main__":
    for key in sys.argv[1:]:
        if key == "build":
            build()
        elif key == "pending":
            for f in sorted(lab.glob("*/outcomes.json")):
                run(f.parent)
        else:
            run(lab / key)
