"""NR02 handoff figure. Sample the sealed trajectories only, never integrate."""

import sys
from pathlib import Path

import numpy as np

from research.r36_j1_results import measure
from research.r37.records import check, create, data, rows, sha
from research.r38.design import REPORT, matrix, target

INK, SUB, CYAN, GRAY, RED = "#12293f", "#496377", "#007869", "#6b7198", "#ba392c"


def chart():
    curves = {}
    for c in matrix("38R1"):
        if c["block_id"] != "NR02":
            continue
        p = target(c["stage"]) / c["run_id"]
        (digest,) = [
            x["sha256"]
            for x in rows(REPORT / "groups/38R1/index.csv")
            if x["run_id"] == c["run_id"] and x["name"] == "states.bin"
        ]
        check(sha(p / "states.bin") == digest, "state bytes")
        curves[c["arm"]] = measure.states(p)[c["origin_step"] :]
    s = curves["REC"]
    proof = data(REPORT / "NR02_boundary.json")[0]
    check(
        proof["arm"] == "REC" and proof["last_200ms"]["dual_no_support"] == 100 and len(s) == 21300,
        "tail",
    )
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 672" width="1160" height="672">',
        "<title>NR02 的真实物体误差与接触时序</title>",
        '<rect width="1160" height="672" fill="white"/>',
        '<g font-family="Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif">',
    ]

    def text(x, y, t, n=15, color=INK, weight=400, anchor="start"):
        out.append(
            f'<text x="{x:.1f}" y="{y}" font-size="{n}" fill="{color}" font-weight="{weight}" text-anchor="{anchor}">{t}</text>'
        )

    def box(x, y, w, h, fill):
        out.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}"/>'
        )

    def x(t):
        return 112 + (t - 29500) * 748 / 13100

    def bar(a, b, y, h, color):
        box(x(a), y, x(b) - x(a), h, color)

    def band(t, top, height, low, high):
        return top + (high - t) * height / (high - low)

    text(36, 47, "NR02    对准之后，物体还在夹爪里", 29, INK, 700)
    text(36, 80, "两次独立冷启动  /  SL 任务  /  XR 增加 40 ms  /  曲线为实测物心", 16, SUB)
    for a, col, t in [(669, GRAY, "C2  交权保持"), (861, CYAN, "REC  放行一次重抓")]:
        box(a, 38, 28, 4, col)
        text(a + 38, 46, t, 16, col, 700)
    box(884, 112, 249, 482, "#f2f6f8")
    bar(42000, 42600, 123, 449, "#f0f2f6")
    bar(41800, 42000, 123, 449, "#fee3da")
    for t in range(30000, 42001, 2000):
        box(x(t), 134, 1, 439, "#dfe6ec")
        text(x(t), 598, str(t // 1000), 14, SUB, anchor="middle")
    for top, height, low, high, ticks, caption in [
        (153, 152, 0, 80, [0, 15, 40, 60, 80], "水平误差   mm"),
        (355, 138, 500, 620, [500, 540, 580, 620], "物心高度   mm"),
    ]:
        text(36, top - 21, caption, 16, INK, 700)
        for t in ticks:
            y = band(t, top, height, low, high)
            gate = t in (15, 580)
            box(112, y, 748, 1.2, "#d98e3f" if gate else "#dfe6ec")
            text(96, round(y + 5), str(t), 14, "#935019" if gate else SUB, anchor="end")
        for method, color in [("C2", GRAY), ("REC", CYAN)]:
            arr = curves[method]
            times = np.unique(np.r_[np.arange(14750, len(arr), 10), 20999, len(arr) - 1])
            y = (
                np.linalg.norm(arr[times, 49:51] - [0.425, 1.12], axis=1)
                if low == 0
                else arr[times, 51]
            ) * 1000
            pts = " ".join(
                f"{x(i * 2):.1f},{band(v, top, height, low, high):.1f}"
                for i, v in zip(times, y, strict=True)
            )
            out.append(
                f'<polyline points="{pts}" stroke="{color}" stroke-width="2.9" fill="none" stroke-linejoin="round"/>'
            )
    for at, label, dx, ty in [
        (30610, "30.61 施力", 21, 212),
        (32200, "32.20 s  决策分歧", 8, 231),
        (36230, "36.23 s  再闭爪", 8, 211),
    ]:
        box(x(at), 147, 1, 423, "#8ba3b4")
        text(x(at) + dx, ty, label, 13, SUB, 600, "end" if dx < 0 else "start")
    for name, mask, y, color in [
        ("双垫夹持", s[:, 59] == 3, 518, CYAN),
        ("B 桌接触", (s[:, 61].astype(int) & 4) != 0, 550, "#315e97"),
    ]:
        text(98, y + 14, name, 14, INK, 500, "end")
        box(112, y, 748, 16, "#e9eef1")
        for lo, hi in measure.intervals(mask[14750:]):
            bar(29500 + 2 * lo, 29500 + 2 * hi, y, 16, color)
    text(36, 598, "任务时间  s", 14, SUB)
    box(x(42000), 124, 2, 450, RED)
    text(x(42000) - 5, 115, "42.00 s 截止", 15, RED, 700, "end")
    text(622, 394, "REC", 14, CYAN, 700)
    text(624, 464, "C2", 14, GRAY, 700)
    for y, col, title, lines in [
        (150, INK, "同一主判，两个失败", ["C2 停在距目标 67.50 mm。", "REC 末帧仅偏 1.57 mm。"]),
        (
            260,
            CYAN,
            "REC 实际重新抬升",
            ["37.566 s 达到 580 mm。", "41.60 s 最后一次下降生效。", "42.05 s 忙位才解除。"],
        ),
        (
            402,
            RED,
            "末窗  41.80–42.00 s",
            ["100 帧全部在 15 mm 内。", "100 帧双垫接触、无支撑。", "没有再次张爪。"],
        ),
        (535, SUB, "灰色为排空段", ["42.24 s 首次重新触桌。", "此后仍夹持，且已超时。"]),
    ]:
        text(901, y, title, 16, col, 700)
        for i, t in enumerate(lines):
            text(901, y + 28 + i * 23, t, 14, SUB)
    text(
        36,
        641,
        "折线每 20 ms 取样并保留末帧。下方两条接触带仅示 REC，按原始 2 ms 记录绘制。橙线标示 15 mm 及 580 mm。",
        14,
        SUB,
    )
    return "\n".join(out + ["</g></svg>", ""]).encode()


if __name__ == "__main__":
    create(Path(sys.argv[1]), chart())
