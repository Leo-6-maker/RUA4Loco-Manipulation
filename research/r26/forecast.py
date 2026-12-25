"""OS-isolated read-only forecasts. No ROS, controller, or stop endpoint."""

import json
import os
import struct
import sys
import time
from pathlib import Path

import mujoco as mj
import numpy as np
import yaml
from r7_common import BENCH

PAD = (70, 72)
LINKS = (61, 63, 66, 68, 70, 72)
TIMES = np.arange(0, 2.011, 0.01)


def scene():
    return mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))


def get_gains(w):
    z = yaml.safe_load((w / "src/ctrl/rl_sar/policy/go2_x5/base.yaml").read_text())["go2_x5"]
    return [np.array(z["fixed_" + n][12:18], dtype=float) for n in ("kp", "kd")]


def floor_pad(m, d):
    return min(d.geom_xpos[i, 2] - np.abs(d.geom_xmat[i, 6:9]) @ m.geom_size[i] for i in PAD) * 1000


def pose(m, d, q):
    d.qpos[:] = q
    # Map geom/site local coordinates to world positions using the original model.
    mj.mj_fwdPosition(m, d)
    return np.r_[
        1000 * d.site("x5_ee").xpos, floor_pad(m, d), d.geom_xpos[list(LINKS)].flatten() * 1000
    ]


def trajectory(m, kp, kd, q, v):
    """Forward-only fixed-base linearization with gravity-corrected equilibrium."""
    d = mj.MjData(m)
    d.qpos[:] = q
    mj.mj_forward(m, d)
    mat = np.empty((26, 26))
    mj.mj_fullM(m, mat, d.qM)
    mat = mat[18:24, 18:24]
    eq = q[19:25].copy()
    for _ in range(28):
        d.qpos[19:25] = eq
        mj.mj_forward(m, d)
        new = q[19:25] - d.qfrc_bias[18:24] / kp
        if max(abs(eq - new)) < 1e-10:
            break
        eq = new
    else:
        raise RuntimeError("no equilibrium")
    a = np.zeros((12, 12))
    a[:6, 6:] = np.eye(6)
    a[6:, :] = -np.linalg.solve(mat, np.c_[np.diag(kp), np.diag(kd)])
    roots, basis = np.linalg.eig(a)
    assert np.max(roots.real) < 0
    weights = np.linalg.solve(basis, np.r_[q[19:25] - eq, v[18:24]])
    dynamic = eq + (np.exp(np.outer(TIMES, roots)) * (weights)).dot(basis[:6, :].T).real
    assert np.max(abs(dynamic[0] - q[19:25])) < 1e-9
    qs = np.tile(q, (len(TIMES) + 1, 1))
    qs[:-1, 19:25] = dynamic
    qs[-1, 19:25] = eq
    p = np.stack([pose(m, d, z) for z in qs])
    return p[:-1], p[-1], dynamic, eq


def live(out, slot):
    m = scene()
    kp, kd = get_gains(Path(os.environ["W"]))
    log = out / "pre.jsonl"
    start = time.monotonic()
    with log.open("x", buffering=1) as f:
        while time.monotonic() - start < 65 and not (out / "finished").exists():
            files = list(slot.glob("runs/*/hand.map"))
            if not files:
                time.sleep(0.08)
                continue
            with files[0].open("rb", buffering=0) as src:
                n, fault, pending = struct.unpack("<3Q", src.read(24))
                if n < 1850 or n > 4400 or fault or pending:
                    time.sleep(0.07)
                    continue
                src.seek(n * 224 * 8)
                h = np.frombuffer(src.read(69 * 8), dtype="<f8")
            at = time.monotonic()
            if not (
                0 <= at - h[0] <= 0.1
                and np.isfinite(h).all()
                and h[10] == 15
                and not h[11]
                and h[14] == 27
                and h[15] == 4
            ):
                time.sleep(0.08)
                continue
            path, eq, dynamic, qeq = trajectory(m, kp, kd, h[16:43], h[43:69])
            name = f"at{n}.npz"
            with (out / name).open("xb") as packed:
                np.savez(packed, source=h, curve=path, equilibrium=eq, joints=dynamic, qeq=qeq)
            record = dict(
                file=name,
                frame=n,
                source=h[0],
                at=at,
                done=time.monotonic(),
                sim=h[1],
                tip=path[0, :3].tolist(),
                end=eq[:3].tolist(),
                min_pad=float(path[:, 3].min()),
            )
            print(json.dumps(record), file=f, flush=True)
            os.fsync(f.fileno())
            time.sleep(0.12)


if __name__ == "__main__":
    os.nice(10)
    live(Path(sys.argv[1]), Path(sys.argv[2]))
