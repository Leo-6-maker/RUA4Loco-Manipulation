"""Run the unmodified asynchronous nodes on recorded input, with no motion consumer."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
from paired import load, obj
from port27 import MPC, PROGRAM, TASK, URDF, WS, island, legacy, own, ownership, write


def execute(o, name):
    root = o / "mrt"
    root.mkdir(exist_ok=True)
    source = root / "source.json"
    if not source.exists():
        a = load(o / "rig/P0010aS")[0]
        i = (1300 + 8) * 5 // 2
        # qpos floating base, measured joint sensors. No motion consumer receives these samples.
        rows = a[i : i + 6005 : 5]
        assert len(rows) == 1201
        write(
            source,
            dict(
                trace="P0010aS",
                raw_start=i,
                stride=5,
                trajectory=np.c_[rows[:, 6:13], rows[:, 79:91]].tolist(),
                increments=obj(o / "port/inputs/exact.json")["increments"],
            ),
        )
    frozen = obj(Path(os.environ["F"]) / "identity.json")["frozen"]
    bridge = next(k for k in frozen if k.endswith("/go2_x5_ocs2_node"))
    for path, h in frozen.items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == h
    d = root / name
    d.mkdir()
    shutil.copyfile(Path(__file__).with_name("mrt27.py"), d / "mrt27.py")
    command = PROGRAM.replace("$1/../tools/owner.py", "$1/mrt27.py")
    params = dict(
        TASK=str(TASK), URDF=str(URDF), MPC=str(MPC), BRIDGE=bridge, ARM=name.split("_")[0]
    )
    clean = dict(processes=[], released_after_check=3)
    assert ownership() == clean
    write(
        d / "before.json",
        dict(
            ownership=clean, env=params, source_sha=hashlib.sha256(source.read_bytes()).hexdigest()
        ),
    )
    try:
        with own(WS, legacy.native.r3.r2.OUT):
            island(d, Path("scripts"), name, command, params)
    finally:
        write(d / "after.json", ownership())
        assert ownership() == clean
    print(name, obj(d / "events.json")[-3:])


def compare(o, key):
    data = []
    for role in ("active", "silent"):
        root = o / "mrt" / (role + "_" + key)
        ev = obj(root / "events.json")
        assert ev[-3][1] == "complete"
        send = next(t for t, n, *_ in ev if n == "send")
        decision = next(t for t, n, *v in ev if n == "decision" and v[0] == 770)
        commands = obj(root / "commands.json")
        series = np.array([[t - decision, *q, *dq] for t, q, dq in commands])
        np.savetxt(root / "command.csv", series, delimiter=",", fmt="%.10f")
        data.append(
            dict(
                arm=role,
                count=len(commands),
                gap=decision - send,
                policies=len(obj(root / "policies.json")),
                matched=[v for v in ev if v[1] == "matched"],
                pre=series[(series[:, 0] >= -0.5) & (series[:, 0] < 0), 1:7].mean(0),
                post=series[(series[:, 0] >= 2.6) & (series[:, 0] <= 3.6), 1:7].mean(0),
            )
        )
    for d in data:
        assert np.isfinite(d["pre"]).all() and np.isfinite(d["post"]).all()
    a, b = data
    result = dict(
        rows=data,
        before_rad=np.linalg.norm(a["pre"] - b["pre"]),
        after_rad=np.linalg.norm(a["post"] - b["post"]),
    )
    (o / "mrt" / (key + ".json")).write_text(
        json.dumps(result, default=lambda a: a.tolist(), indent=2, allow_nan=False)
    )
    print(result["before_rad"], result["after_rad"])


if __name__ == "__main__":
    out = Path(os.environ["O"])
    if sys.argv[1] == "compare":
        compare(out, sys.argv[2])
    else:
        for k in sys.argv[1:]:
            execute(out, k)
