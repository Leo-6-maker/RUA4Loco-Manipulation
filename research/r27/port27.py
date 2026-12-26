"""Replay V1 into the genuine installed ROS manager and solver, isolated from all actuators."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from paired import lines, obj
from r7_exit import ownership
from r12_life import PRIVATE
from r13_environment import island
from r17_batch import WS, legacy, own
from r17_island import MPC, TASK, URDF
from score27 import point, read

PROGRAM = (
    PRIVATE.split("lttng-sessiond")[0]
    + r"""
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
export OCS2_CODEGEN_DIR="$1/cache" OPENBLAS_NUM_THREADS=1
export PYTHONPATH="$2:$2/../src:$1/../tools:$PYTHONPATH"
test -z "$(ip route show)"
test -z "$(ls -A /dev/shm)"
/usr/bin/python3 -Bu "$1/../tools/owner.py"
"""
)


def write(p, v):
    p.write_text(json.dumps(v, allow_nan=False))


def prepare(o, out):
    f = Path(os.environ["F"])
    old = Path(os.environ["E"])
    for name, h in obj(f / "identity.json")["frozen"].items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == h
    out.mkdir()
    inputs = out / "inputs"
    inputs.mkdir()
    (out / "tools").mkdir()
    shutil.copyfile(old / "tools/frozen.py", out / "tools/frozen.py")
    shutil.copyfile(Path(__file__).with_name("owner27.py"), out / "tools/owner.py")
    rows = lines(f / "prior/V1/ros.jsonl")
    up = [x for h, k, x in rows if k == "ee" and x[2] == 1]
    obs = [x for h, k, x in rows if k == "obs"]
    sample = next(
        x
        for x in obj(f / "prior/binding.json")["inputs"]
        if x["tag"] == "V1" and x["label"] == "lastB"
    )
    assert up[0][0] == obs[0][0] and up[0][1] == sample["old"]
    write(
        inputs / "snapshot.json",
        dict(
            ee=up[0],
            obs=obs[0],
            input=[0.0] * 12,
            source="R25 V1 measured observations; zero input fixture",
        ),
    )
    commands = [
        point(v, "u").tolist() for v in read(o / "rig/P0010a/effect.csv") if v["event"] == "submit"
    ]
    hits = [
        next(i for i, x in enumerate(obs) if x[0] >= t)
        for t in [sample["epoch"], sample["epoch"] + 3.7]
    ]
    assert abs(hits[1] - hits[0]) > 1
    points = []
    for i in sorted(set(range(18, len(obs), 18)) | set(hits) | {len(obs) - 1}):
        if i not in hits and min(abs(i - j) for j in hits) < 7:
            continue
        item = dict(obs=obs[i])
        if i in hits:
            item.update(
                intent=hits.index(i) + 1,
                ee=next(e for e in up if e[1] == sample["pose"])
                if i == hits[0]
                else next(e for e in up if e[0] == obs[i][0]),
            )
        points.append(item)
    write(inputs / "exact.json", dict(points=points, increments=commands))


def launch(tag):
    out = Path(os.environ["O"]) / "port"
    if not out.exists():
        prepare(out.parent, out)
    assert (out / "tools/owner.py").read_bytes() == Path(__file__).with_name(
        "owner27.py"
    ).read_bytes()
    clean = dict(processes=[], released_after_check=3)
    assert ownership() == clean
    d = out / tag
    d.mkdir()
    write(
        d / "before.json",
        dict(
            outer={k: os.readlink("/proc/self/ns/" + k) for k in ("pid", "mnt", "net", "ipc")},
            ownership=ownership(),
        ),
    )
    try:
        with own(WS, legacy.native.r3.r2.OUT):
            island(
                d,
                Path("scripts"),
                tag,
                PROGRAM,
                dict(MPC=str(MPC), URDF=str(URDF), TASK=str(TASK), CELL=tag, TAG="WX"),
            )
    finally:
        write(d / "after.json", ownership())
        assert ownership() == clean
    print(tag, obj(d / "summary.json"))


if __name__ == "__main__":
    for key in sys.argv[1:]:
        launch(key)
