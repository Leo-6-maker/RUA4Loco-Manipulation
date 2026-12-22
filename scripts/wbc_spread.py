"""Descriptive endpoint decomposition. No new thresholds or changes to admission."""

from itertools import combinations

import mujoco
import numpy as np
from wbc_ledger import ROOT, check, log, need, read, sha
from wbc_plots import dot, line, start, text, write
from wbc_report import save

from rua.evaluation.r1 import restarts
from rua.evaluation.record import run_dir


def terms(final):
    m = final["mount"]
    mat = np.empty(9)
    mujoco.mju_quat2Mat(mat, np.array([m[6], *m[3:6]]))
    rot = mat.reshape(3, 3)
    mount = np.array(m[:3]) * 1000
    world = np.array(final["tcp"][:3]) * 1000
    return world, mount, rot, rot.T @ (world - mount)


def endpoints():
    check()
    out = run_dir(ROOT, "spread")
    selections = {}
    for e in log():
        if e["kind"] != "finish" or not e.get("run") or not e["slot"].startswith(("F0", "R0")):
            continue
        folder = ROOT / "runs" / e["run"]
        need(sha(folder / "metrics.json") == read(folder / "hashes.json")["metrics.json"], "source")
        selections[e["slot"]] = read(folder / "metrics.json")
    f = [k for k in selections if k.startswith("F0")]
    r = [k for k in selections if k.startswith("R0")]
    need(len(f) == 10 and len(r) == 8, "c02 completed starts")
    results = []
    for i, j in [*combinations(f, 2), *zip(r[::2], r[1::2], strict=True)]:
        a, b = [selections[k] for k in (i, j)]
        x, y = [terms(z["v1"]["B_hold"]["final"]) for z in (a, b)]
        parts = [y[1] - x[1], (y[2] - x[2]) @ x[3], y[2] @ (y[3] - x[3])]
        need(np.linalg.norm(sum(parts) - (y[0] - x[0])) < 1e-8, "decomposition")
        gate = restarts([a, b])[0]
        results.append(
            dict(
                first=i,
                second=j,
                status=gate["status"],
                tcp_mm=gate["xyz_mm"]["tcp"],
                translation_mm=np.linalg.norm(parts[0]),
                rotation_mm=np.linalg.norm(parts[1]),
                local_mm=np.linalg.norm(parts[2]),
                tcp_delta_xyz=(y[0] - x[0]).tolist(),
                translation_xyz=parts[0].tolist(),
                rotation_xyz=parts[1].tolist(),
                local_xyz=parts[2].tolist(),
            )
        )
    save(out / "components.csv", results)
    p = start(
        "同样取得观测，站立位置有多一致？   ·   F0 的 45 个组合",
        "每点比较两个冷启动 B 窗末的世界坐标。橙色为未通过 E003 F 的组合。各点共享回合，并非独立试次。",
    )

    def sx(v):
        return 100 + v * 10

    def sy(v):
        return 365 - v * 4.6

    for k in range(0, 61, 10):
        p.extend(
            [
                line(sx(k), sy(60), sx(k), 365),
                line(100, sy(k), 700, sy(k)),
                text(sx(k), 385, k, 13),
                text(85, sy(k) + 4, k, 13, "end"),
            ]
        )
    p.extend(
        [
            line(100, 365, 700, sy(60), "#7d96a9", 1.5),
            line(100, sy(20), 700, sy(20), "#a34022", 1.5),
            text(400, 412, "机械臂安装座平移距离（mm）", 15),
            text(66, 85, "TCP / mm", 13),
        ]
    )
    for row in results:
        if row["first"].startswith("F0"):
            p.append(
                dot(
                    sx(row["translation_mm"]),
                    sy(row["tcp_mm"]),
                    "#006990" if row["status"] == "PASS" else "#bb4c15",
                )
            )
    for k, label in enumerate(
        [
            "蓝色 · 通过三项位置及关节检查",
            "橙色 · 未通过位置检查",
            "水平线 · 20 mm 位置上限",
            "斜线 · 两个距离相等",
        ]
    ):
        p.append(text(733, 132 + 38 * k, label, 15, "start"))
    write(out, "spread", p)
    print(out)


if __name__ == "__main__":
    endpoints()
