"""Verify actual intersection via a point strictly interior to both solids."""

import mujoco as mj
import numpy as np
from review_sys0 import hand
from wbc_ledger import BENCH, ROOT, need, read


def cylinder_witness(folder):
    scene = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    d = mj.MjData(scene)
    h = hand(folder)
    geom = 7
    need(scene.geom_type[geom] == 5, "cylinder")
    parameters = read(__import__("pathlib").Path("configs/experiments/SYS0_R4_D.json"))
    half = np.array(parameters["table_half"])
    center = np.array(parameters["sites"][1][:3]) + np.array(
        [half[0] - parameters["front"], 0, -0.02 - half[2]]
    )
    radius, extent = scene.geom_size[geom, :2]
    best = None
    # Search only for an interior witness, never optimize an alternative scene.
    for row in h[h[:, 1] < 0.6]:
        d.qpos[:] = row[16:43]
        mj.mj_fwdPosition(scene, d)
        p = d.geom_xpos[geom]
        axis = d.geom_xmat[geom].reshape(3, 3)[:, 2]
        direction = np.array([1.0, 0.0, 0.0])
        normal = direction - axis * axis[0]
        if np.linalg.norm(normal) < 1e-9:
            continue
        normal /= np.linalg.norm(normal)
        for fraction in [0.99, 0.95, 0.9, 0.85]:
            for scale in np.linspace(-0.97, 0.97, 19):
                point = p + axis * extent * scale + normal * radius * fraction
                offset = point - p
                axial = offset @ axis
                margin = min(
                    extent - abs(axial),
                    radius - np.linalg.norm(offset - axial * axis),
                    min(half - abs(point - center)),
                )
                if best is None or margin > best["interior_m"]:
                    best = dict(
                        run=folder.name,
                        sim=row[1],
                        geom=geom,
                        interior_m=margin,
                        xyz=point.tolist(),
                        site=2,
                    )
    return best


def full():
    return [
        cylinder_witness(ROOT / "runs" / read(path)["run"])
        for path in sorted((ROOT / "slots").glob("W0-*/native.json"))
    ]
