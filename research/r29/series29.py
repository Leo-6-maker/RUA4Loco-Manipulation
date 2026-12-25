"""Replay the protected consumer with the actual installed owner. Serialized only."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from adapt29 import source
from paired import obj
from port27 import MPC, PROGRAM, TASK, URDF, WS, island, legacy, own, ownership, write
from r7_common import BENCH

here = Path(__file__).parent
o = Path(os.environ["O"])
root = o / "line"
rig = Path(os.environ["P28"]) / "line"
design = obj(here / "design.json")


def run(name, op, p, shift, contract=""):
    frozen = obj(Path(os.environ["P28"]) / "identity.json")["frozen"]
    bridge = next(k for k in frozen if k.endswith("/go2_x5_ocs2_node"))
    for f, h in (frozen | obj(rig / "build/sha.json")).items():
        assert hashlib.sha256(Path(f).read_bytes()).hexdigest() == h
    root.mkdir(exist_ok=True)
    d = root / name
    if name.startswith("V"):
        from barrier29 import source as revised

        content = revised()
    else:
        content = source()
    d.mkdir()
    for item in ["guard29.py", "session29.py"]:
        shutil.copyfile(here / item, d / item)
    (d / "ros29.py").write_text(content)
    params = dict(
        R24_ISLAND="1",
        TASK=str(TASK),
        URDF=str(URDF),
        MPC=str(MPC),
        BRIDGE=bridge,
        EXE=str(rig / "build/testbed"),
        SCENE=str((BENCH / "scene.xml").resolve()),
        STUDY="14",
        WINDOW="37",
        ROUNDS="2",
        PH=str(p),
        SHIFT=str(shift),
        OP=op,
        EXTEND="6080",
        RUN=name,
        CONTRACT=contract,
    )
    clean = dict(processes=[], released_after_check=3)
    assert ownership() == clean
    write(
        d / "scenario.json",
        dict(
            ownership=clean,
            env=params,
            sources={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in d.glob("*.py")},
            commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            dirty=subprocess.check_output(["git", "status", "--porcelain"], text=True),
        ),
    )
    try:
        with own(WS, legacy.native.r3.r2.OUT):
            island(
                d,
                Path("scripts"),
                name,
                PROGRAM.replace("$1/../tools/owner.py", "$1/ros29.py"),
                params,
            )
    finally:
        write(d / "after.json", ownership())
        assert ownership() == clean
    print(name, obj(d / "events.json")[-3:], flush=True)


if __name__ == "__main__":
    jobs = {f"B{p}{k}": (k, p, shift) for p, shift, order in design["confirm"] for k in order}
    jobs.update(
        {f"C{k}": (op, 1, -28, k) for k, op in [("point", "Y"), ("pose", "D"), ("release", "Y")]}
    )
    jobs.update(dict(pilot=("Y", 1, 8), pilotD=("D", 1, 8)))
    jobs.update({"V" + k: v for k, v in list(jobs.items())})
    jobs.update({"V2" + k: (k, 2, 20) for k in "RYD"})
    jobs.update({"Vcheck": ("Y", 2, 20, "point")})
    jobs.update(
        {
            "Vpost": ("Y", 1, -28, "release"),
            "Vpost2": ("Y", 2, 20, "release"),
            "Vpoint2": ("Y", 1, -28, "point"),
        }
    )
    jobs.update(
        {
            f"V{letter}{k}": (k, p, shift)
            for letter, p, shift in [("a", 3, -24), ("b", 0, 8), ("c", 1, 4), ("d", 2, -10)]
            for k in "RY"
        }
    )
    for key in sys.argv[1:]:
        run(key, *jobs[key])
