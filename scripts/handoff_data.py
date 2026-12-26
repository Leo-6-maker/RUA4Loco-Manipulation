"""Read complete Sys0 rows. Only use the legacy clock after proving row identity."""

import csv
from pathlib import Path

import mujoco as mj
import numpy as np
from check_e005 import lines, need, read, sha
from check_finger_fixture import asset_hashes
from review_sys0 import hand

from rua.evaluation.handoff import validate_layout
from rua.evaluation.r2 import table
from rua.studio.native import pose
from rua.studio.sample_v2 import decode_rows, layout

ROOT = Path("outputs/SYS0-R1")
BASE = Path("../rua-native-sys0/outputs/SYS0")
CFG = read(Path("configs/experiments/SYS0_R1.json"))
BENCH = BASE / "bench" / CFG["bench"]
OLD = read(Path("reports/SYS0/summary.json"))


def csvout(p, rows):
    with p.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def deg(q, r):
    a = np.array(q)
    b = np.array(r)
    return 2 * np.degrees(
        np.arccos(
            np.clip(
                abs(np.sum(a * b, axis=-1))
                / (np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1)),
                0,
                1,
            )
        )
    )


class Trace:
    def __init__(self, base, doc):
        self.key = doc["run"]
        folder = self.folder = base / "runs" / self.key
        d = base / "review" / doc["review"]
        need(sha(folder / "hashes.json") == doc["frozen"], "ledger")
        for k, v in read(folder / "hashes.json").items():
            need(sha(folder / k) == v, k)
        info = read(folder / "manifest.json")
        spec = read(d / "layout.json")
        validate_layout(spec)
        self.m = m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
        need(sha(BENCH / "go2_x5.xml") == info["sys0"]["model"] == spec["model"], "model")
        need(spec == layout(m, spec["model"], asset_hashes()), "layout")
        need(sha(d / "full.bin") == read(d / "result.json")["codec"], "codec")
        records = decode_rows((d / "full.bin").read_bytes(), spec)
        h = self.h = hand(folder)
        self.sim = s = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
        np.testing.assert_array_equal(s[:, 1], h[:, 1])
        np.testing.assert_array_equal(s[:, 7:], h[:, 16:41])
        self.wall = s[:, 0]
        self.v = np.array([r["sim"] for r in records])
        np.testing.assert_array_equal(self.v, h[:, 1])
        for name, j, k in [
            ("qpos", 16, 43),
            ("qvel", 43, 69),
            ("ctrl", 69, 89),
            ("actuator_force", 89, 109),
            ("sensors", 109, 181),
        ]:
            np.testing.assert_array_equal([r[name] for r in records], h[:, j:k])
        self.events = lines(folder / "ros.jsonl")
        self.times = {v: t for t, k, v in self.events if k == "phase"}
        self.a = a = table(folder, "sim2")
        self.c = c = a[a[:, 3] == 10]
        np.testing.assert_array_equal(c[:, 86], np.arange(1, len(h) + 1))
        np.testing.assert_array_equal(c[:, 20:26], h[:, 35:41])
        self.b = b = table(folder, "bridge")
        self.target = b[0, 76:83]
        need(np.all(b[:, 76:83] == self.target) and np.all(b[:, 83] == 1), "changing reference")
        self.start = a[a[:, 3] == 5][1, 1]
        self.first = a[(a[:, 3] == 9) & (a[:, 4] == 1)][0, 1]
        self.end = self.times["R1_drift"]
        d = mj.MjData(m)

        def calc(q):
            d.qpos[:] = q
            mj.mj_forward(m, d)
            return (
                pose(d.site("x5_ee")),
                pose(d.body("x5_base_link")),
                pose(d.body("base_link")),
                pose(d.site("imu")),
            )

        self.tcp, self.mount, self.body, self.imu = np.array(
            [calc(r["qpos"]) for r in records]
        ).transpose(1, 0, 2)
        self.p = self.tcp[:, :3]

    def near(self, t):
        return np.argmin(abs(self.wall - t))
