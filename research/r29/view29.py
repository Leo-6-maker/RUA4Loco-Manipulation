"""Package the actual traces and original timestamps in one offline page."""

import json
from pathlib import Path

import numpy as np
from paired import norm, obj
from routes29 import R
from session29 import rotation
from sweep29 import o, out, prior


def extract():
    results = {}

    def add(key, g, r, h, marks, label, note):
        xyz = g[:, 1:4] * 1000 - np.array(r[:3]) * 1e3
        q = g[:, [5, 6, 7, 4]]
        j = int(g[0, 0])
        i = h - j
        ids = np.unique(
            np.r_[
                np.arange(0, len(g), 10),
                np.arange(max(i - 60, 0), min(i + 101, len(g))),
                len(g) - 1,
            ]
        )
        ang = np.array([rotation(t, r[3:]) for t in q[ids]])
        r0 = R(np.array([r[3:]]))[0]
        a = R(q[ids])
        x = np.c_[(ids - i) * 0.002, xyz[ids], norm(xyz[ids]), ang, g[ids, 14] * 1e3, a[:, :, 0]]
        results[key] = dict(
            rows=x.round(5).tolist(),
            events=[[(k - h) * 0.002, v] for v, k in marks if j <= k <= j + len(g)],
            label=label,
            note=note,
            axis=r0[:, 0].tolist(),
        )

    for path in sorted((o / "measures").glob("*.json")):
        s = obj(path)
        if not s["done"]:
            continue
        name = s["name"]
        k = name.removeprefix("line-")
        g = np.fromfile(out / (name + ".bin")).reshape(-1, 17)[:-1]
        marks = [(n, t) for n, t, _ in s["events"] if n in ("reset_OCS2", "B", "HOLD")]
        marks.extend(("S" + str(j + 1), v["step"]) for j, v in enumerate(s["moves"]))
        for t in s["epochs"]:
            if "offer" in t:
                marks.append(("安装", t["start"] + t["offer"] * 5 // 2))
        if s["agent"]:
            marks.append(("决策", s["first"] + 13300))
        add(
            k,
            g,
            s["reset"],
            s["h"],
            marks,
            ("历史副本" if not name.startswith("line-") else "安装版 ROS · 隔离副本")
            + (" / 退出超时" if s["end"] != "complete" else ""),
            f"末秒峰值 {s['tail_peak_mm']:.3f} mm · {s['tail_peak_deg']:.2f}°　{s['paths']} 段 · 指垫峰值 {s['pad_peak'][0]:.2f} / {s['pad_peak'][1]:.2f} mm",
        )
    for k, s in obj(o / "B1.json")["data"].items():
        name = "fork-" + k
        m = obj(out / (name + ".json"))["phases"]
        g = np.fromfile(out / (name + ".bin")).reshape(-1, 17)[:-1]
        add(
            k,
            g,
            s["reset"],
            next(t for n, t, _ in m if n == "HOLD"),
            [(n, t) for n, t, _ in m],
            "同步静态副本 · " + dict(N="自然保持", I="I7", P="I14")[k[0]],
            "B 段固定世界锚 RMS {:.3f} mm · 对安装点 {:.3f} mm".format(
                s["rms"], s["relabel"]["rms"]
            ),
        )
    for k in obj(o / "results.json")["early"]:
        d = o / "early" / k
        z = obj(d / "comparison.json")
        g = np.fromfile(out / ("early-" + k + ".bin")).reshape(-1, 17)[:-1]
        add(
            "H-" + k,
            g,
            obj(o / "measures" / ("line-" + k + ".json"))["reset"],
            z["k"],
            [("HOLD", z["k"])],
            "同步重放 · 同状态提前 HOLD",
            "首秒峰值　主动 {:.3f} mm · 释放 {:.3f} mm".format(
                z["active"]["sec"], z["hold"]["sec"]
            ),
        )
    z = obj(o / "A1-history.json")
    v = np.loadtxt(prior / "A1/physical.csv", delimiter=",", skiprows=1)
    axis = np.array(z["line"])
    p = v[:, 3:6] - np.array(z["reset"][:3]) * 1e3
    t = v[:, 1] - z["chain"]["publish"]
    results["A1"] = dict(
        rows=np.c_[t, p, norm(p), axis[:, 3], v[:, 7], np.zeros_like(p)].round(6).tolist(),
        events=[[z[x] - z["chain"]["publish"], x] for x in ("mode", "t_first", "B", "precheck")]
        + [[0, "HOLD"]],
        label="R28 · 原生历史 / 单调墙钟",
        note="A1 只显示指垫间距。姿态取同序关节正解。原生轨迹没有新写入。",
        axis=[0, 0, 0],
    )
    return results


if __name__ == "__main__":
    template = Path(__file__).with_name("trace.html").read_text()
    data = extract()
    (o / "Review.html").write_text(
        template.replace(
            "__TRACES__",
            json.dumps(data, separators=(",", ":"), allow_nan=False, ensure_ascii=False),
        )
    )
    print("views", len(data))
