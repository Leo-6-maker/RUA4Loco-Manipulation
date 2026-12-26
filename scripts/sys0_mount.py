"""Offline same-arm comparison of predicted and observed mounts. No control changes."""

import csv
import sys
from collections import defaultdict

import mujoco as mj
import numpy as np
from check_e005 import lines, need, read, sha
from review_sys0 import hand
from sys0_bench import ROOT

from rua.evaluation.r2 import table
from rua.evaluation.record import run_dir


def rotation(yaw, pitch, roll):
    z, y, x = np.cos([yaw, pitch, roll])
    s, t, u = np.sin([yaw, pitch, roll])
    return np.array(
        [
            [z * y, z * t * u - s * x, z * t * x + s * u],
            [s * y, s * t * u + z * x, s * t * x - z * u],
            [-t, y * u, y * x],
        ]
    )


def process(doc, index, out):
    key = doc["run"]
    folder = ROOT / "runs" / key
    need(sha(folder / "hashes.json") == doc["frozen"], key)
    for k, h in read(folder / "hashes.json").items():
        need(sha(folder / k) == h, k)
    scene = ROOT / "bench" / index[key]["bench"]
    need(sha(scene / "go2_x5.xml") == doc["model"], key)
    m = mj.MjModel.from_xml_path(str(scene / "scene.xml"))
    d = mj.MjData(m)
    mount = d.body("x5_base_link")
    tcp = d.site("x5_ee")
    h = hand(folder)
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    np.testing.assert_array_equal(sim[:, 1], h[:, 1])
    np.testing.assert_array_equal(sim[:, 7:], h[:, 16:41])
    b = table(folder, "bridge")
    by = defaultdict(list)
    for a in b:
        by[(a[4], a[5], a[6])].append(a)
    layers = lines(folder / "layers.jsonl")
    times = doc["actual"]["phase_wall"]
    rows = []

    def fk(a, state):
        d.qpos[19:25] = a
        mj.mj_forward(m, d)
        local = mount.xmat.reshape(3, 3).T @ (tcp.xpos - mount.xpos)
        return state[:3] + rotation(*state[3:6]) @ local

    need(np.all(b[:, 83] == 1) and np.all(b[:, 76:83] == b[0, 76:83]), "stationary target")
    milestones = []
    for dt in [0, 0.05, 0.1, 0.25, 0.5, 1.0]:
        a = b[np.searchsorted(b[:, 1], b[0, 1] + dt)]
        near = h[np.argmin(abs(h[:, 0] - a[1]))]
        d.qpos[:] = near[16:43]
        target = a[76:79]
        opt = fk(a[14:20], a[8:14])
        lookahead = fk(a[38:44], a[32:38])
        obs = fk(a[50:56], a[44:50])
        d.qpos[:] = near[16:43]
        mj.mj_forward(m, d)
        milestones.append(
            dict(
                run=key,
                wall_since_first=a[1] - b[0, 1],
                near_ms=(near[0] - a[1]) * 1000,
                target_z=1000 * target[2],
                obs_z=1000 * (obs - target)[2],
                opt_z=1000 * (opt - target)[2],
                lookahead_z=1000 * (lookahead - target)[2],
                tcp_z=1000 * (tcp.xpos - target)[2],
                tcp_3d=1000 * np.linalg.norm(tcp.xpos - target),
            )
        )
    with (out / (key + "_startup.csv")).open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(milestones[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(milestones)
    for row in layers:
        (a,) = by[(row["obs"], row["eval"], row["selected"])]
        i = row["index"]
        need(sim[i, 0] == row["t"] and row["payload"], "alignment")
        d.qpos[:] = h[i, 16:43]
        target = a[76:79]
        np.testing.assert_allclose(row["target"], target, atol=1e-8)
        opt = fk(a[14:20], a[8:14])
        measured_mount = tcp.xpos.copy()
        np.testing.assert_allclose(measured_mount, row["opt"], atol=1e-8)
        ahead = fk(a[38:44], a[32:38])
        obs = fk(a[50:56], a[44:50])
        near = h[np.argmin(abs(h[:, 0] - a[1]))]
        d.qpos[:] = near[16:43]
        mj.mj_forward(m, d)
        rows.append(
            dict(
                wall=row["t"],
                obs_vs_raw_mm=1000 * np.linalg.norm(obs - tcp.xpos),
                mount_obs_vs_raw_mm=1000 * np.linalg.norm(a[44:47] - mount.xpos),
                mount_rot_deg=np.degrees(
                    np.arccos(
                        np.clip(
                            (np.trace(rotation(*a[47:50]).T @ mount.xmat.reshape(3, 3)) - 1) / 2,
                            -1,
                            1,
                        )
                    )
                ),
                target_to_pred_z=1000 * (opt - target)[2],
                pred_to_measured_mount_z=1000 * (measured_mount - opt)[2],
                target_to_lookahead_z=1000 * (ahead - target)[2],
                opt_3d_mm=1000 * np.linalg.norm(opt - target),
                lookahead_3d_mm=1000 * np.linalg.norm(ahead - target),
                measured_mount_opt_3d_mm=1000 * np.linalg.norm(measured_mount - target),
                measured_3d_mm=1000 * np.linalg.norm(row["tcp"] - target),
            )
        )
    with (out / (key + ".csv")).open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for window, start, finish in [
        ("B", times["B_hold"], times["R1_drift"]),
        ("B_last_s", times["R1_drift"] - 1, times["R1_drift"]),
        ("unloaded", times["R1_drift"], times["E_cancel"]),
    ]:
        selected = [x for x in rows if start <= x["wall"] < finish]
        yield dict(
            run=key,
            window=window,
            n=len(selected),
            **{k: float(np.mean([x[k] for x in selected])) for k in rows[0] if k != "wall"},
        )


if __name__ == "__main__":
    archive = ROOT / "archive" / sys.argv[1]
    out = run_dir(ROOT, "mount")
    print(out, flush=True)
    idx = read(archive / "index.json")
    rows = [x for doc in read(archive / "summary.json") for x in process(doc, idx, out)]
    with (out / "means.csv").open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
