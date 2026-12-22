"""Recompute historical evidence. Only unintegrated FK scratch data are used."""

import csv
import json
from pathlib import Path

import grasp_station as g
import mujoco as mj
import numpy as np
from first_build import SPEC, need, register, sha, write_json
from handoff_data import BENCH, csvout
from native.first_math import angular, correction
from review_sys0 import hand
from run_grasp import R2

R4 = Path("../rua-sys0-r4/outputs/SYS0-R4")
BUILD = "20261222T065558.205655Z_1977723e"


def loadrows(file):
    with file.open() as fp:
        return list(csv.DictReader(fp))


def sample(m, q):
    d = mj.MjData(m)
    d.qpos[:] = q
    mj.mj_forward(m, d)
    a = d.body("x5_base_link")
    site = d.site("x5_ee")
    r = np.zeros(112)
    r[8:32] = np.r_[site.xpos, site.xmat, a.xpos, a.xmat]
    jp = np.empty((3, m.nv))
    jr = np.empty_like(jp)
    mj.mj_jacSite(m, d, jp, jr, site.id)
    r[35:71] = np.vstack((jp[:, 18:24], jr[:, 18:24])).flatten()
    r[71:77] = d.qfrc_bias[18:24]
    r[77:83] = q[19:25]
    v = a.xmat.reshape(3, 3)
    angles = np.array(
        [np.arctan2(v[1, 0], v[0, 0]), np.arcsin(-v[2, 0]), np.arctan2(v[2, 1], v[2, 2])]
    )
    return r, np.r_[a.xpos, angles, r[77:83]], g.midpoint(d)


def check(m, q):
    r, state, pad = sample(m, q)
    pos = r[8:11]
    rot = r[11:20].reshape(3, 3)
    j = r[35:71].reshape(6, 6)
    err = 0
    for k in range(6):
        h = np.eye(27)[19 + k] * 1e-6
        a, b = [sample(m, q + delta)[0] for delta in (h, -h)]
        diff = (
            np.r_[a[8:11] - b[8:11], angular(a[11:20].reshape(3, 3) @ b[11:20].reshape(3, 3).T)]
            / 2e-6
        )
        err = max(err, np.max(abs(j[:, k] - diff)))
    zero = correction(r, pos, rot)[0]
    move, _, _, cond = correction(r, pos + [0, 0, 0.001], rot)
    perturbed = q.copy()
    perturbed[2] -= 0.001
    moved = sample(m, perturbed)[0]
    need(np.allclose(correction(moved, pos, rot)[0], move, atol=1e-10), "world compensation")
    need(err < 1e-7 and np.max(abs(zero)) < 1e-10 and j[2] @ move > 0.0009, "FK/DLS")
    return (
        state,
        pos,
        dict(
            jacobian=err,
            condition=cond,
            response_mm=j[2] @ move * 1000,
            pad_local=(rot.T @ (pad - pos)).tolist(),
        ),
    )


def ownership(m, out):
    rows = []
    mapping = [3, 4, 5, 0, 1, 2, 9, 10, 11, 6, 7, 8, *range(12, 20)]
    for i in range(20):
        joint = m.joint(m.actuator_trnid[i, 0])
        need(
            m.jnt_qposadr[joint.id] == mapping[i] + 7 and m.jnt_dofadr[joint.id] == mapping[i] + 6,
            "indices",
        )
        group = 0 if i < 12 else 1 if i < 18 else 2
        rows.append(
            dict(
                joint=joint.name,
                actuator=m.actuator(i).name,
                ctrl=i,
                logical=mapping[i],
                qpos=mapping[i] + 7,
                qvel=mapping[i] + 6,
                startup=["FSM", "damping/HOME", "receiver"][group],
                tracking=["RL", "B exclusive", "receiver"][group],
                cancel=["RL", "HOLD", "receiver"][group],
                protection=["native FSM", "latch/HOLD or damping", "travel/rate"][group],
                exit="process stop",
                consumer="SetCommand" if i < 18 else "sys0 capture",
                feedback="native sensors",
                sequence=["inference", "owner.used", "receiver.last"][group],
            )
        )
    csvout(out / "ownership.csv", rows)


def main():
    out = register("B0")
    g.BIN = R4 / "predict-build" / g.BIN.parent.name / "node"
    m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    need(sha(BENCH / "go2_x5.xml") == SPEC["model"], "model")
    ownership(m, out)
    base = Path("reports/SYS0_R4")
    cases = loadrows(base / "retreat.csv")
    need(len(cases) == 15 and all(z["status"] == "PASS" for z in cases), "R4")
    result = []
    samples = []
    xyz = []
    for row in loadrows(base / "runs.csv"):
        p = (R2 if row["factor"] == "1" else R4) / "runs" / row["run"]
        need(sha(p / "hashes.json") == row["raw_ledger"], "seal")
        for name, digest in g.read(p / "hashes.json").items():
            need(sha(p / name) == digest, name)
        with (p / "ros.jsonl").open() as fp:
            pre = next(json.loads(s)[2] for s in fp if '"precheck"' in s)
        a, b = map(np.array, (pre["actual"], pre["reference_window"][1][0][:7]))
        gap = 1000 * np.linalg.norm(a[:3] - b[:3])
        angle = 2 * np.degrees(
            np.arccos(min(1, abs(a[3:] @ b[3:]) / (np.linalg.norm(a[3:]) * np.linalg.norm(b[3:]))))
        )
        print(p.name, gap, angle)
        need(
            abs(gap - float(row["gap_mm"])) < 1e-6
            and abs(angle - float(row["precheck_deg"])) < 1e-5,
            "precheck",
        )
        h = hand(p)
        i = np.searchsorted(h[:, 1], 8.95)
        state, pos, info = check(m, h[i, 16:43].copy())
        result.append(dict(run=p.name, gap_mm=gap, angle=angle, **info))
        xyz.append(pos)
        samples.append(state)
    for i, v in enumerate(g.urdf(out, samples)):
        result[i]["fk_mm"] = np.linalg.norm(v[25:28] - xyz[i]) * 1000
        result[i]["margin"] = v[31]
    need(len(result) == 4 and all(z["fk_mm"] < 0.1 and z["margin"] > 0 for z in result), "geometry")
    write_json(
        out / "pass.json",
        dict(
            results=result,
            retreat=min(float(z["table"]) for z in cases),
            model=SPEC["model"],
            build=BUILD,
            station=g.CONF["sites"][0],
        ),
    )


if __name__ == "__main__":
    main()
