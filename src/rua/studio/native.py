"""Read-only FK and display metadata for the external simulated Go2-X5."""

import hashlib
from pathlib import Path

import mujoco as mj
import numpy as np

SCENE = "src/ctrl/rl_sar/src/rl_sar_zoo/go2_x5_description/mjcf/scene.xml"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fingerprint(scene):
    root = scene.parent
    assets = [scene, root / "go2_x5.xml", *sorted((root / "assets").glob("*.obj"))]
    return hashlib.sha256("".join(p.name + digest(p) for p in assets).encode()).hexdigest()


def pose(view):
    q = np.empty(4)
    mj.mju_mat2Quat(q, view.xmat)
    return [*view.xpos.tolist(), *q[1:].tolist(), float(q[0])]


class NativeModel:
    def __init__(self, scene):
        self.digest = fingerprint(scene)
        self.model = m = mj.MjModel.from_xml_path(str(scene))
        self.data = mj.MjData(m)
        names = [
            f"{leg}_{axis}_joint"
            for leg in ("FL", "FR", "RL", "RR")
            for axis in ("hip", "thigh", "calf")
        ]
        names.extend(f"x5_joint{i + 1}" for i in range(6))
        self.mapping = {name: int(m.joint(name).qposadr[0]) for name in names}
        self.drives = [m.joint(int(trn[0])).name for trn in m.actuator_trnid]
        if (
            m.nq != 25
            or m.nu != 18
            or list(self.mapping.values()) != list(range(7, 25))
            or sorted(self.drives) != sorted(names)
            or m.opt.timestep != 0.002
        ):
            raise ValueError("Unknown native model layout")
        np.testing.assert_allclose(
            m.body("x5_base_link").pos - m.site("imu").pos, [0.07557, 0, 0.05768], atol=1e-8
        )
        np.testing.assert_allclose(m.site("x5_ee").pos, [0.1424, 0, 0.0001057], atol=1e-8)

    def read(self, q):
        if len(q) != 25 or not np.isfinite(q).all() or abs(np.linalg.norm(q[3:7]) - 1) > 0.0001:
            raise ValueError("Invalid native pose")
        d = self.data
        d.qpos[:] = q
        mj.mj_forward(self.model, d)
        return {
            key: pose(view)
            for key, view in (
                ("tcp", d.site("x5_ee")),
                ("base", d.body("base_link")),
                ("mount", d.body("x5_base_link")),
                ("imu", d.site("imu")),
            )
        }
