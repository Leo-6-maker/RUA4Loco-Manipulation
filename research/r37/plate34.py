"""Two opposite first action differences on legacy noisy G1 branches."""

import argparse
from pathlib import Path

from .exhibits import curve, dot, head
from .figures import NAVY, QUIET, RUST, TEAL
from .records import REPORT, check, create, rows


def plot(folder):
    series = rows(folder / "samples.csv")
    points = {
        (a, b): [z for z in series if z["case"] == a and z["arm"] == b]
        for a in ("F3", "F6")
        for b in ("B1", "H1")
    }
    p = head(
        "同样是 B1 完成交付，放手先后却相反",
        "两对任务各自从相同的已测前缀分开。左图按首次动作差对齐，右图按各自开爪后 920 ms 的扰动起点对齐。",
        "R34    /    带噪同技能   ·   历史对照",
        758,
    )
    for i, (case, _arm, label, sub, tmax, key, lo, hi, axis) in enumerate(
        (
            (
                "F3",
                "B1",
                "F3  s0    /    B1 先放手",
                "实测 TCP 高度  /  mm",
                860,
                "tcp_z_mm",
                534,
                548,
                range(534, 549, 2),
            ),
            (
                "F6",
                "H1",
                "F6  s5    /    H1 先放手",
                "方块 Y 方向位移  /  mm",
                700,
                "dy_mm",
                -360,
                20,
                range(-350, 1, 50),
            ),
        )
    ):
        left = 40 + i * 578
        p.text(left, 180, label, 22, NAVY, 700)
        p.text(left, 214, sub, 16, QUIET)
        for j, (method, col) in enumerate((("B1", TEAL), ("H1", RUST))):
            p.rect(left + 379 + 90 * j, 201, 14, 14, col, 3)
            p.text(left + 400 + 90 * j, 214, method, 16, col, 700)

        def x(t, left=left, tmax=tmax):
            return round(left + 52 + 476 * t / tmax, 2)

        def y(v, hi=hi, lo=lo):
            return round(240 + 228 * (hi - v) / (hi - lo), 2)

        if i:
            p.rect(x(0), 240, x(120) - x(0), 228, "#fff1d9")
        for v in axis:
            p.text(x(0) - 10, y(v) + 4, v, 13, QUIET, 500, "end")
            p.line(x(0), y(v), x(tmax), y(v), "#c2d3df" if not v else "#e6edf2")
        p.line(x(0), 468, x(tmax), 468)
        for t in [0, 200, 400, 600, 800] if i == 0 else [0, 120, 300, 500, 700]:
            p.line(x(t), 468, x(t), 474)
            p.text(x(t), 492, t, 14, QUIET, 500, "middle")
        p.text(
            x(tmax),
            522,
            ("自 26.280 s 放置分歧" if not i else "自 Y 负向扰动开始") + "  /  ms",
            15,
            QUIET,
            500,
            "end",
        )
        for t in [10, 450, 852] if not i else [120, 674]:
            p.line(x(t), 240, x(t), 468, "#97a9b9")
        for which, col in (("B1", TEAL), ("H1", RUST)):
            q = points[case, which]
            check(
                [int(r["elapsed_ms"]) for r in q] == list(range(0, 2 * len(q), 2)),
                "truncated profile",
            )
            curve(p, [(x(int(row["elapsed_ms"])), y(float(row[key]))) for row in q], col)
            j = len(q) - 1 if not i or which == "B1" else 337
            t = 2 * j
            v = float(q[j][key])
            dot(p, x(t), y(v), col, 4.5)
            offset = 13 if (not i and which == "B1") else -30 if i and which == "H1" else -12
            p.text(x(t) - 9, y(v) + offset, f"{v:.1f}", 15, col, 700, "end")
        if i == 0:
            p.text(left, 556, "B1   26.29 s 开爪，完成交付并实退", 17, TEAL, 700)
            p.text(left, 587, "H1   继续两次，共再下发 −42.36 mm", 17, RUST, 700)
            p.text(left, 616, "实降仅 0.38 mm。27.132 s 失足保护。", 16, NAVY)
        else:
            p.text(left, 556, "B1   晚开爪 0.90 s，脉冲期间回触 30 ms", 17, TEAL, 700)
            p.text(left, 587, "H1   脉冲期间无回触，674 ms 后物体触地", 17, RUST, 700)
            p.text(left, 616, "浅色带为同样长的 120 ms 扰动。B1 后续再抓交付。", 16, NAVY)
    p.line(40, 653, 1176, 653)
    p.text(
        40,
        690,
        "记录分辨率 2 ms。左图 H1 曲线止于保护前一帧。右图的零点是各自动作触发时刻，绝对任务时刻相差 900 ms。",
        16,
        NAVY,
    )
    p.text(
        40,
        721,
        "这两对是实际测得的不同分支。后续策略和接触都可能随第一处分歧变化，无法识别单个动作独立造成的收益。",
        15,
        QUIET,
    )
    return p.finish()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--src", type=Path, default=REPORT / "forks34")
    a = parser.parse_args()
    create(a.dest, plot(a.src))
