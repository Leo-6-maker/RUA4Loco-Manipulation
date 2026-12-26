"""Reintegrate E002 recorded controls without the gate, scheduler or policy labels."""

import json
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from outcomes import writecsv

from rua.backends.mobile import MobileBackend
from rua.core.types import Command, Pose, SkillRequest


def replay(o, path, seed):
    a = np.load(path)["trace"]
    schedule = json.loads((o / "bmain" / f"{seed}_clean_XC.json").read_text())[0][-1]
    b = MobileBackend(seed)
    data = b.data
    assert not b.start(
        Command(SkillRequest("prep", "approach_object"), Pose(**schedule[-1]["goal"]))
    )
    while b.pending:
        assert not b.step().failure
    x = np.empty_like(a[:, :44])
    for i, r in enumerate(a):
        if i:
            data.ctrl[:] = r[35:44]
            mj.mj_step(b.model, data, nstep=10)
            mj.mj_forward(b.model, data)
        x[i, 0] = data.time
        x[i, 1:4] = data.site("tcp").xpos
        x[i, 4:20] = data.qpos
        x[i, 20:35] = data.qvel
        x[i, 35:44] = data.ctrl
    b.shutdown()
    if not np.array_equal(x, a[:, :44]):
        raise ValueError(path)
    return dict(
        trace=str(path.relative_to(o)),
        ticks=len(x) - 1,
        max_difference=float(np.max(abs(x - a[:, :44]))),
    )


def main(o):
    rows = []
    for group in ["bmain", "brake"]:
        for f in sorted((o / group).glob("*.npz")):
            rows.append(replay(o, f, int(f.stem.split("_")[0])))
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    assert len(rows) == 1500
    writecsv(o / "e002_replay.csv", rows)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("requires assertions")
    main(Path(sys.argv[1]))
