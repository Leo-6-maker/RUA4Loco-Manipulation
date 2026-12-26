"""Reorder ONE real inactive packet at the owner boundary. No motion consumer exists."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from paired import load, obj
from port27 import MPC, PROGRAM, TASK, URDF, WS, island, legacy, own, ownership, write

src = Path(__file__).parent
root = Path(os.environ["O"]) / "wire"


def prepare():
    root.mkdir()
    before = (src.parents[0] / "r27/mrt27.py").read_text()
    a = before.index('        mode.publish(String(data="OCS2"))')
    b = before.index("    finally:", a)
    s = before[:a] + (src / "stream.inc").read_text() + before[b:]
    (root / "probe.py").write_text(s)
    f = Path(os.environ["P28"]) / "line/14_37_2_3_12_H"
    raw, _ = load(f)
    k = int(
        next(
            x for x in (f / "markers.csv").read_text().splitlines() if x.endswith("reset_OCS2")
        ).split(",")[0]
    )
    # Reproduce identical observed pre-enable history in all arms. No consumers.
    import mujoco as mj
    from forecast import scene

    m = scene()
    z = mj.MjData(m)
    v = []
    for j in [k, k - 2, k + 14]:
        z.qpos[:] = raw[j - 1, 6:33]
        z.qvel[:] = raw[j - 1, 33:59]
        mj.mj_forward(m, z)
        t = z.sensordata
        v.append([*t[64:67], *t[54:58], *t[12:18], *t[30:36]])
    write(root / "source.json", dict(origin=f.name, steps=[k, k - 2, k + 14], trajectory=v))


def run(name):
    frozen = obj(Path(os.environ["P28"]) / "identity.json")["frozen"]
    assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == h for p, h in frozen.items())
    bridge = next(k for k in frozen if k.endswith("/go2_x5_ocs2_node"))
    d = root / name
    d.mkdir()
    for p in (src / "guard29.py", root / "probe.py"):
        shutil.copyfile(p, d / p.name)
    cmd = PROGRAM.replace("$1/../tools/owner.py", "$1/probe.py")
    params = dict(TASK=str(TASK), URDF=str(URDF), MPC=str(MPC), BRIDGE=bridge, ARM=name)
    clean = dict(processes=[], released_after_check=3)
    assert ownership() == clean
    write(
        d / "before.json",
        dict(
            env=params,
            commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        ),
    )
    try:
        with own(WS, legacy.native.r3.r2.OUT):
            island(d, Path("scripts"), name, cmd, params)
    finally:
        write(d / "after.json", ownership())
        assert ownership() == clean
    print(name, obj(d / "events.json")[-3:], flush=True)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        if name == "build":
            prepare()
        else:
            run(name)
