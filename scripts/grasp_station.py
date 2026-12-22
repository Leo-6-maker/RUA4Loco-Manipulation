"""Pure FK queries on local mesh assets. Never integrate or publish a pose."""

import os
import subprocess
from itertools import combinations
from pathlib import Path
from xml.etree import ElementTree as ET

import mujoco as mj
import numpy as np
from check_e005 import need, read, sha
from check_finger_fixture import build, vector
from grasp_screen import ROOT, fresh
from handoff_data import BENCH, Trace, csvout
from reach_backend import WS
from reach_nodes import TASK, URDF
from run_grasp import R2, controls
from sys0_mount import rotation

from rua.evaluation.record import write_json

CONF = read(Path("configs/experiments/SYS0_R4_D.json"))
BIN = ROOT / "predict-build/20261222T060903.945138Z_fa640082/node"


def scene(center):
    text = build(xml_only=True)
    need(text == (BENCH / "go2_x5.xml").read_text(), "source")
    root = ET.fromstring(text)
    w = root.find("worldbody")
    size = CONF["table_half"]
    desk = center + np.array([size[0] - CONF["front"], 0, -0.02 - size[2]])
    ET.SubElement(w, "geom", name="desk", type="box", pos=vector(desk), size=vector(size))
    ET.SubElement(
        w, "geom", name="block", type="box", pos=vector(center), size=".02 .02 .02", mass=".05"
    )
    return mj.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))


def logrot(rot):
    quat = np.empty(4)
    vec = np.empty(3)
    mj.mju_mat2Quat(quat, np.ascontiguousarray(rot).reshape(-1))
    mj.mju_quat2Vel(vec, quat, 1.0)
    return vec


def exp(v):
    q = np.array([1.0, 0.0, 0.0, 0.0])
    r = np.empty(9)
    mj.mju_quatIntegrate(q, v, 1.0)
    mj.mju_quat2Mat(r, q)
    return r.reshape(3, 3)


def midpoint(d):
    return (d.site("left_inner").xpos + d.site("right_inner").xpos) * 0.5


def waypoints(d, center, ori, *, closed=0.019476):
    begin = midpoint(d)
    rot = d.site("x5_ee").xmat.copy().reshape(3, 3)
    plan = [
        ("open", begin, rot, 0.04, 0),
        ("pre", center + [0, 0, 0.04], ori, 0.04, 0),
        ("approach", center, ori, 0.04, 0),
        ("close", center, ori, closed, 0),
        ("lift", center + [0, 0, 0.03], ori, closed, 0.03),
        ("wait", center + [0, 0, 0.03], ori, closed, 0.03),
        ("lower", center, ori, closed, 0),
        ("release", center, ori, 0.04, 0),
        ("retract", center + [0, 0, 0.04], ori, 0.04, 0),
    ]
    q = d.qpos[25:27].copy()
    load = 0
    for name, p, mat, width, h in plan:
        v = logrot(mat @ rot.T)
        n = int(
            np.ceil(
                max(
                    1,
                    np.linalg.norm(v) / 0.02,
                    np.linalg.norm(begin - p) / 0.002,
                    np.max(abs(q - width)) / 0.002,
                )
            )
        )
        for f in np.arange(1, n + 1) / n:
            yield (
                name,
                begin + f * (p - begin),
                exp(f * v) @ rot,
                q + (width - q) * f,
                load + f * (h - load),
            )
        begin, rot, q, load = p, mat, np.full(2, width), h


def solve(m, d, point, ori):
    scale = CONF["jacobian_m_per_rad"]
    j = np.empty((6, m.nv))
    for _ in range(41):
        mj.mj_forward(m, d)
        pos = midpoint(d)
        mat = d.site("x5_ee").xmat.reshape(3, 3)
        p = point - pos
        v = logrot(ori @ mat.T)
        mj.mj_jac(m, d, j[:3], j[3:], pos, m.body("x5_link6").id)
        j[3:] *= scale
        a = j[:, 18:24]
        if (np.linalg.norm(p) < 1e-7 and np.linalg.norm(v) < 1e-6) or _ == 40:
            break
        dq = a.T @ np.linalg.solve(a @ a.T + CONF["lambda"] ** 2 * np.eye(6), np.r_[p, scale * v])
        d.qpos[19:25] += dq / max(1, np.linalg.norm(dq) / 0.05)
    return np.linalg.norm(p), np.linalg.norm(v), np.linalg.cond(a)


def geometry(m):
    coll = [i for i in range(m.ngeom) if m.geom_contype[i]]
    arm = [i for i in coll if m.body(m.geom_bodyid[i]).name.startswith("x5_")]
    body = [i for i in coll if i not in arm and m.geom_bodyid[i]]
    pads = [m.geom(k + "_surface").id for k in ("left", "right")]
    need(len(arm) == 7 and pads == arm[-2:], "model")
    pairs = [
        (a, b) for a, b in combinations(arm, 2) if arm.index(b) - arm.index(a) > 1 and a != arm[4]
    ]
    pairs.extend((a, b) for a in arm[1:] for b in body)

    def query(d, h):
        # Pure static distance query only. Object height follows a geometry hypothesis.
        cube = m.geom("block").id
        d.geom_xpos[cube, 2] = m.geom_pos[cube, 2] + h

        def distance(a, b):
            if (
                np.linalg.norm(d.geom_xpos[a] - d.geom_xpos[b])
                > m.geom_rbound[a] + m.geom_rbound[b] + 0.05
            ):
                return 0.05
            return mj.mj_geomDistance(m, d, a, b, 0.05, None)

        return dict(
            table=min(distance(a, m.geom("desk").id) for a in arm + body),
            block=min(distance(a, cube) for a in arm[:-2] + body),
            self_min=min(distance(a, b) for a, b in pairs),
            left=distance(pads[0], cube),
            right=distance(pads[1], cube),
        )

    return query


def urdf(out, samples):
    need(
        sha(BIN) == "532abd3f7912808a6c1ae16f40ce070cecbb9833b7bf61709de5d8d7fddbcba1",
        "geometry program",
    )
    env = {
        **os.environ,
        "LD_LIBRARY_PATH": str(WS / "install/lib") + ":/opt/ros/jazzy/lib",
        "AMENT_PREFIX_PATH": str(WS / "install"),
        "ROS_PACKAGE_PATH": str(WS / "install/share"),
    }
    lines = ["0 0 0 " + "0 " * 12 + "0 0 0 0 0 0 1 " + "0 " * 24] + [
        str(i) + " " + " ".join(map(str, state)) for i, state in enumerate(samples)
    ]
    (out / "queries.txt").write_text("\n".join(lines) + "\n")
    with (
        (out / "queries.txt").open() as inp,
        (out / "urdf.log").open("x") as log,
        (out / "stderr.log").open("x") as err,
    ):
        subprocess.run(
            [
                BIN.resolve(),
                TASK.resolve(),
                (out / "codegen").resolve(),
                URDF.resolve(),
                "--geometry",
            ],
            env=env,
            cwd=out,
            stdin=inp,
            stdout=log,
            stderr=err,
            timeout=120,
            check=True,
        )
    return [
        np.fromstring(row[5:], sep=" ")
        for row in (out / "urdf.log").read_text().splitlines()
        if row.startswith("GEOM ")
    ]


def stations(out, offset=0.0):
    samples = []
    paths = []
    groups = []
    write_json(out / "plan.json", dict(CONF, face_offset_x=offset))
    for p, _ in controls():
        x = Trace(R2, read(p / "record.json"))
        q = x.h[np.searchsorted(x.wall, x.end) - 1, 16:43]
        for k, site in enumerate(CONF["sites"], 1):
            center = np.array(site[:3])
            rot = rotation(0, site[3], 0)
            m = scene(center)
            d = mj.MjData(m)
            query = geometry(m)
            d.qpos[:] = q
            mj.mj_forward(m, d)
            chain = []
            for name, pt, r, gap, h in waypoints(d, center + [offset, 0, 0], rot):
                d.qpos[25:27] = gap
                err, angle, cond = solve(m, d, pt, r)
                joints = d.qpos[19:25]
                limits = m.jnt_range[13:19]
                arm = min(min(joints - limits[:, 0]), min(limits[:, 1] - joints))
                mount = d.body("x5_base_link")
                a = mount.xmat.reshape(3, 3)
                y, pit, roll = (
                    np.arctan2(a[1, 0], a[0, 0]),
                    np.arcsin(-a[2, 0]),
                    np.arctan2(a[2, 1], a[2, 2]),
                )
                samples.append(np.r_[mount.xpos, y, pit, roll, joints])
                tcp = d.site("x5_ee").xpos
                row = dict(
                    run=x.key[-8:],
                    station=k,
                    id=len(paths),
                    phase=name,
                    x=tcp[0],
                    y=tcp[1],
                    z=tcp[2],
                    position=err,
                    angle=angle,
                    condition=cond,
                    margin=arm,
                    **query(d, h),
                    **{f"j{i + 1}": v for i, v in enumerate(joints)},
                )
                chain.append(row)
                paths.append(row)
            groups.append(chain)
            print(x.key[-8:], k, len(chain), flush=True)
    for v, row in zip(urdf(out, samples), paths, strict=True):
        need(v[0] == row["id"], "URDF pairing")
        row["frame_mm"] = np.linalg.norm(v[25:28] - [row[j] for j in "xyz"]) * 1000
        row["urdf_margin"] = v[31]
        reasons = []
        if row["position"] > 0.0001 or row["angle"] > 0.001 or row["frame_mm"] > 0.1:
            reasons.append("IK")
        if row["margin"] < 0.02:
            reasons.append("joint")
        if row["condition"] > 150:
            reasons.append("condition")
        if min(row["table"], row["block"]) < 0.003:
            reasons.append("desk/block")
        if row["self_min"] <= 0 or v[31] < 0:
            reasons.append("self")
        if min(row["left"], row["right"]) < -0.0001 or (
            row["phase"] in ("lift", "wait", "lower") and max(row["left"], row["right"]) > 0.0001
        ):
            reasons.append("pads")
        row["fail"] = " ".join(reasons)
    csvout(out / "ik.csv", paths)
    summary = []
    for chain in groups:
        bad = next((q for q in chain if q["fail"]), None)
        item = dict(
            run=chain[0]["run"],
            station=chain[0]["station"],
            samples=len(chain),
            status="FAIL" if bad else "PASS",
            first=bad["phase"] if bad else "",
            reason=bad["fail"] if bad else "",
            **{
                k: min(r[k] for r in chain)
                for k in ["table", "block", "self_min", "urdf_margin", "margin"]
            },
            **{k: max(r[k] for r in chain) for k in ["angle", "position", "frame_mm", "condition"]},
        )
        summary.append(item)
    csvout(out / "stations.csv", summary)

    def rank(k):
        group = [r for r in summary if r["station"] == k]
        return (
            sum(r["status"] == "PASS" for r in group),
            min(min(r["table"], r["block"], r["self_min"], r["urdf_margin"]) for r in group),
            min(r["margin"] for r in group),
            -max(r["condition"] for r in group),
        )

    best = max(range(1, len(CONF["sites"]) + 1), key=rank)
    write_json(
        out / "station.json",
        dict(
            offline=True,
            selected=best if rank(best)[0] == 3 else None,
            ranking=[rank(k) for k in range(1, len(CONF["sites"]) + 1)],
            motion=False,
        ),
    )


if __name__ == "__main__":
    import argparse

    options = argparse.ArgumentParser()
    options.add_argument("--offset", action="store_true")
    options.add_argument("--retreat", action="store_true")
    args = options.parse_args()
    need(not (args.offset and args.retreat), "one face offset")
    if args.retreat:
        stations(fresh("retreat"), -0.004)
    else:
        stations(fresh("inset" if args.offset else "geometry"), 0.004 if args.offset else 0.0)
