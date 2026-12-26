"""Passive local IK screen of the existing R1 quintic, mirrored along world Z."""

import argparse
import json
from pathlib import Path

import mujoco as mj
import numpy as np

from rua.evaluation.r1_request import request
from rua.evaluation.record import write_json
from rua.studio.native import SCENE, NativeModel, digest


def screen(model, q, direction):
    # Only this offline MjData is ever modified.
    m, d = model.model, model.data
    origin = model.read(q)["tcp"]
    q = np.array(q).copy()
    rot = d.site("x5_ee").xmat.copy()
    jac = np.empty((6, m.nv))
    pts = request(direction)["ee"]["waypoints"]
    qseq = []
    gap = 1.0
    worst = 0.0
    angle = 0.0
    for p in pts:
        goal = np.array(origin[:3]) + p["position"]
        for _ in range(4):
            fk = model.read(q)["tcp"]
            mj.mj_jacSite(m, d, jac[:3], jac[3:], m.site("x5_ee").id)
            q[19:] += np.linalg.lstsq(jac[:, 18:], np.r_[goal - fk[:3], np.zeros(3)], rcond=None)[0]
        x = model.read(q)["tcp"]
        worst = max(worst, np.linalg.norm(np.subtract(x[:3], goal)))
        angle = max(angle, np.linalg.norm(d.site("x5_ee").xmat - rot))
        if any(max(m.geom_bodyid[c.geom]) >= m.body("x5_base_link").id for c in d.contact):
            raise ValueError("Arm contact")
        qseq.append(q[19:].copy())
        gap = min(gap, min(q[19:] - m.jnt_range[-6:, 0]), min(m.jnt_range[-6:, 1] - q[19:]))
    qv = np.diff(qseq, axis=0) / 0.05
    v = np.diff([p["position"] for p in pts], axis=0) / 0.05
    peak = np.max(np.abs(v))
    acc = np.max(np.abs(np.diff(v, axis=0) / 0.05))
    ok = (
        gap > 0
        and worst < 1e-5
        and angle < 0.001
        and np.all(np.max(abs(qv), axis=0) < [5.5, 5.5, 5.5, 20, 20, 20])
        and peak <= 0.01 * 1.875 / 2.5
        and acc <= 0.01 * 10 / np.sqrt(3) / 2.5**2
        and origin[2] > 0.02
    )
    return dict(
        valid=bool(ok),
        max_v=peak,
        max_a=acc,
        q_margin=gap,
        max_qv=np.max(abs(qv)),
        max_fk_error=worst,
        rotation_residual=angle,
        min_z=origin[2] - 0.01,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("workspace", type=Path)
    p.add_argument("audit", type=Path)
    a = p.parse_args()
    model = NativeModel(a.workspace / SCENE)
    data = json.loads((a.audit / "audit.json").read_text())
    cases = {}
    for r in data["records"]:
        if "B_end" not in r["timeline"]:
            continue
        raw = np.fromfile(Path("outputs/E003-R1/runs") / r["run"] / "sim.bin", dtype="<f8").reshape(
            -1, 32
        )
        q = raw[raw[:, 0] == r["timeline"]["B_end"]["wall"]][0, 7:]
        cases[r["run"]] = {k: screen(model, q, k) for k in ("E2", "C2")}
    ok = all(x["valid"] for v in cases.values() for x in v.values())
    dst = a.audit / "screen.json"
    if dst.exists():
        raise FileExistsError(dst)
    write_json(dst, dict(valid=ok, model=model.digest, code=digest(Path(__file__)), cases=cases))
    print(len(cases), ok, next(iter(cases.values())))
