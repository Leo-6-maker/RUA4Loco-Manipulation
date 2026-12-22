"""Read-only static projections at the retained feedback samples. No online model edit."""

from pathlib import Path

import mujoco as mj
import numpy as np
from check_e005 import lines
from review_sys0 import hand
from wbc_ledger import BENCH, ROOT, need, read


def boxes(points, rot, size, c, half):
    # All 15 axes. Negative denotes overlap. Positive is a separation lower bound.
    xyz = np.eye(3)
    axes = np.broadcast_to(xyz, (len(points), 3, 3))
    v = rot.swapaxes(1, 2)
    cross = np.cross(axes[:, :, None], v[:, None, :]).reshape(-1, 9, 3)
    all_axes = np.concatenate((axes, v, cross), axis=1)
    n = np.linalg.norm(all_axes, axis=2)
    all_axes /= np.maximum(n, 1e-11)[:, :, None]
    gap = (
        np.abs(np.einsum("nij,nj->ni", all_axes, points - c))
        - np.abs(all_axes @ rot) @ size
        - np.abs(all_axes) @ half
    )
    gap[n < 1e-10] = -np.inf
    return gap.max(axis=1)


def inspect(folder):
    params = read(Path("configs/experiments/SYS0_R4_D.json"))
    m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    ids = np.flatnonzero((m.geom_bodyid > 0) & ((m.geom_contype > 0) | (m.geom_conaffinity > 0)))
    d = mj.MjData(m)
    h = hand(folder)
    pos = np.empty((len(h), len(ids), 3))
    mat = np.empty((*pos.shape, 3))
    for i, q in enumerate(h[:, 16:43]):
        d.qpos[:] = q
        mj.mj_fwdPosition(m, d)
        pos[i] = d.geom_xpos[ids]
        mat[i] = d.geom_xmat[ids].reshape(-1, 3, 3)
    times = h[:, 1]
    phases = [(t, v) for t, k, v in lines(folder / "ros.jsonl") if k == "phase"]
    b = next(t for t, v in phases if v == "B_hold")
    upper = m.jnt_range[13:19, 1] - h[:, 35:41]
    lower = h[:, 35:41] - m.jnt_range[13:19, 0]
    margin = np.minimum(lower, upper)
    need(len(h) > 1 and len(ids) > 10 and not h[h[:, 0] >= b, 11].any(), "hand samples")
    rows = []
    for index, site in enumerate(params["sites"], 1):
        target = np.array(site[:3])
        table = np.array(params["table_half"])
        for obj, c, half in [
            ("desk", target + [table[0] - params["front"], 0, -0.02 - table[2]], table),
            ("cube", target, np.full(3, 0.02)),
        ]:
            for j, k in enumerate(ids):
                p = pos[:, j]
                r = mat[:, j]
                size = m.geom_size[k]
                shape = m.geom_type[k]
                if shape == 6:
                    gap = boxes(p, r, size, c, half)
                    method = "OBB-SAT"
                else:
                    need(shape in (2, 3, 5), "shape")
                    # Coordinate axes of the AABB. Cylinder extent is exact per axis.
                    z = np.abs(r[:, :, 2])
                    radius = size[0] * np.sqrt(np.maximum(0, 1 - z * z)) if shape == 5 else size[0]
                    ext = z * size[1] + radius if shape != 2 else radius
                    gap = np.max(abs(p - c) - ext - half, axis=1)
                    method = "axis-bound"
                i = int(np.argmin(gap))
                phase = next((s for t, s in reversed(phases) if t <= h[i, 0]), "init")
                rows.append(
                    dict(
                        run=folder.name,
                        site=index,
                        object=obj,
                        geom=int(k),
                        link=m.body(m.geom_bodyid[k]).name,
                        method=method,
                        separation_mm=float(1000 * gap[i]),
                        sim_s=float(times[i]),
                        phase=phase,
                    )
                )
    return dict(
        run=folder.name,
        rows=rows,
        minimum_joint_rad=margin.min(axis=0).tolist(),
        B_to_end_joint_rad=margin[h[:, 0] >= b].min(axis=0).tolist(),
        n=len(h),
        max_gap_s=float(np.diff(times).max()),
        loaded=False,
        continuous_coverage=False,
        status="BLOCKED",
        reason="control samples only; no qualifying reach/exit/loaded provider",
    )


def sweep():
    return [
        inspect(p)
        for p in sorted((ROOT / "runs").glob("*"))
        if read(p / "manifest.json")["group"] == "W0"
    ]
