"""Small SVGs from measured observations; no synthetic interpolation or rendering."""

from html import escape

import numpy as np
from check_e005 import lines, read
from review_sys0 import hand
from wbc_ledger import ROOT


def start(title, subtitle):
    return [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="430" viewBox="0 0 1000 430"><rect width="1000" height="430" fill="#fff"/><g font-family="Segoe UI,Microsoft YaHei,sans-serif" fill="#162540">',
        text(29, 38, title, 23, "start", bold=True),
        text(29, 66, subtitle, 15, "start", "#4c5e78"),
    ]


def text(x, y, value, size=14, align="middle", fill="#233144", bold=False):
    return f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{align}" font-weight="{600 if bold else 400}" fill="{fill}">{escape(str(value))}</text>'


def line(x, y, a, b, color="#d9e1ec", width=1):
    return f'<line x1="{x}" x2="{a}" y1="{y}" y2="{b}" stroke="{color}" stroke-width="{width}"/>'


def dot(x, y, color):
    return f'<circle cx="{x}" cy="{y}" r="5" fill="{color}" stroke="white" stroke-width="1"/>'


def write(out, tag, items):
    (out / (tag + ".svg")).write_text("".join(items) + "</g></svg>")


def panel(out, rows):
    data = [r for r in rows if r.get("run") and r["phase"] in ("F0", "R0")]
    title = "确认与配对实验   ·   从请求到判决"
    blue, orange = "#006990", "#b64b14"
    p = start(
        title,
        "每列一次独立冷启动。柱高为判定耗时。取 = 取得信息，拒 = 拒绝过期引用，取* = 取得信息后退出报错，整轮失败。",
    )
    top = max([20] + [float(r.get("lookup_ms", 0)) for r in data])
    for i in range(5):
        y = 315 - i * 50
        p.extend([line(65, y, 965, y), text(54, y + 4, f"{top * i / 4:.1f}", 13, "end")])
    p.append(text(24, 94, "ms"))
    for i, r in enumerate(data):
        label = r["slot"]
        x = 90 + 50 * i
        col = blue if r["truth"] == "PASS" else orange
        h = 200 * r.get("lookup_ms", 0) / top
        p.extend(
            [
                f'<rect x="{x - 11}" y="{315 - h}" height="{h}" width="22" fill="{col}"/>',
                text(x, 334, label[-2:], 12),
                text(x, 355, r["arm"] if i >= 10 else "·"),
                text(
                    x,
                    375,
                    ("取*" if r["native"] != "PASS" else "取") if col == blue else "拒",
                    14,
                    fill=orange if r["native"] != "PASS" else col,
                ),
            ]
        )
        if i in [10, 16]:
            p.append(line(x - 25, 98, x - 25, 381, "#8b9db3"))
    for x, v in ((315, "F0  无重读"), (715, "R0  正常引用"), (915, "R0  旧引用")):
        p.append(text(x, 404, v, 16, bold=True))
    write(out, "paired", p)


def paths(out):
    data = []
    for d in sorted((ROOT / "slots").glob("W0-*/api/path.json")):
        a = read(d)
        data.append((d.parents[1].name, *[1000 * x for x in a["offsets_m"]]))
    p = start(
        "WBC 触达为何未发送   ·   位置偏差（mm）",
        "蓝色为请求首点，橙色为安装版重绑后 50 ms 的第二点。绿色标记为重绑后的 0 ms 首点。",
    )
    for i in range(0, 41, 10):
        y = 356 - i * 6
        p.extend(
            [
                line(75, y, 950, y, "#ae3743" if i == 10 else "#dfe7ec", 2 if i == 10 else 1),
                text(63, y + 6, i, 15, "end"),
            ]
        )
    p.append(text(943, 288, "10 mm 上限", 14, "end", "#ae3743"))
    for i, (label, r, first, second, _peak) in enumerate(data):
        x = 186 + i * 207
        p.append(dot(x, 356 - first * 6, "#008460"))
        for j, (val, col) in enumerate(((r, "#006990"), (second, "#c15a1b"))):
            c = x + (-38 if not j else 38)
            p.append(
                f'<rect x="{c - 25}" y="{356 - val * 6}" height="{val * 6}" width="50" fill="{col}"/>'
            )
            p.append(text(c, 346 - 6 * val, f"{val:.4f}", 13, fill=col, bold=True))
        p.append(text(x, 389, label, 16, bold=True))
    write(out, "path", p)


def fingers(out):
    p = start(
        "双指开度   ·   W0-02 原生空载张闭张",
        "深蓝为实测开度，橙色为服务目标。灰点为原接口报告到位。横轴为第一次张开请求后的仿真秒。",
    )
    folder = ROOT / "runs" / read(ROOT / "slots/W0-02/native.json")["run"]
    h = hand(folder)
    ev = lines(folder / "ros.jsonl")
    start_t = next(t for t, k, v in ev if k == "hand_sent")
    sim = h[np.searchsorted(h[:, 0], start_t), 1]
    a = h[(h[:, 1] >= sim - 0.08) & (h[:, 1] < sim + 3.8)]

    def sx(t):
        return 90 + (t - sim) * 223

    def sy(v):
        return 360 - v * 3000

    for i in (0, 20, 40, 60, 80):
        y = sy(i * 0.001)
        p.extend([line(65, y, 952, y), text(57, y + 4, i, 14, "end")])
    p.append(text(42, 94, "mm"))
    for j in range(8):
        x = sx(sim + j * 0.5)
        p.extend([line(x, 95, x, 365), text(x, 388, "%.1f" % (j * 0.5), 14)])
    for values, col in ((a[:, 5] * 2 + 0.001048, "#c15a1b"), (a[:, 7], "#006990")):
        pts = " ".join(f"{sx(t):.2f},{sy(v):.2f}" for t, v in zip(a[:, 1], values, strict=True))
        p.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2.7"/>')
    for _, k, v in ev:
        if k == "hand_effect":
            p.append(dot(sx(v[1]), sy(v[7]), "#374b5a"))
    write(out, "fingers", p)
