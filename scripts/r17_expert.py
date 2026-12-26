"""Use only audited historical pure definitions for two private input documents."""

from pathlib import Path

import numpy as np
import r10_pure
from r7_common import read, require, write
from r10_shadow import shadow_path
from r17_island import OUT


def create():
    r10_pure.SRC = Path("../rua-sys0-r10/outputs/SYS0-R10/e01/source")
    a = r10_pure.load()
    snap = read(OUT / "inputs/snapshot.json")
    source, ee, _ = snap["ee"]
    mount = a.planner.Pose.from_base_state(snap["obs"][1]).as_state()
    first = r10_pure.matrix(a, ee)
    hold = np.repeat(
        np.r_[
            first[:3, 3],
            a.rotation_matrix_to_rot6d_rows(first[:3, :3]),
            a.WORKING_OPEN_M / a.MECHANICAL_TRAVEL_M,
        ][None],
        40,
        axis=0,
    )
    bases = np.repeat(r10_pure.matrix(a, mount)[None], 41, axis=0)
    goal = [*ee[:2], ee[2] + 0.01, *ee[3:]]
    doc = a.document(hold, mode="M_ASSIST", base_poses=bases)
    motion = a.document(shadow_path(a, ee, ee, goal).preview(0), mode="M_FREE")
    for name, payload in (("assist", doc), ("free", motion)):
        require(set(payload) <= {"ee", "base", "version"}, "non-pose field")
        path = a.planner.TaskTrajectory.from_dict(payload).bind(
            a.planner.Pose.from_state(ee), a.planner.Pose.from_state(mount), source
        )
        ts, poses, base = path.window(source, 2.0, 0.05)
        shift = np.array([v.as_state()[:3] for v in poses]) - ee[:3]
        require((base is not None) == (name == "assist"), "dimension")
        dist = np.linalg.norm(shift, axis=1)
        decision = "REJECT" if dist.max() > 0.010000001 else "PRIVATE_ONLY"
        path = (
            OUT
            / "inputs"
            / (name + ".json" if decision == "PRIVATE_ONLY" else name + ".rejected.json")
        )
        if path.exists():
            require(read(path) == payload, "changed document")
        else:
            write(path, payload)
        write(
            OUT / "inputs" / (name + ".audit.json"),
            dict(
                decision=decision,
                peak_mm=dist.max() * 1000,
                t_s=[x - source for x in ts],
                norm_mm=(dist * 1000).tolist(),
                first_excess_s=next(
                    (x - source for x, d in zip(ts, dist, strict=True) if d > 0.010000001), None
                ),
            ),
        )
        print(name, decision, len(poses), dist.max() * 1000)


if __name__ == "__main__":
    create()
