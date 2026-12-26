"""One compact, reproducible event-time figure from the sealed G3 XR F2 history."""

import json
import sys
from pathlib import Path

import numpy as np

from research.r35b.b2.intake import digest, require

HERE = Path(__file__).resolve().parents[2] / "reports/r36b"


def svg(folder):
    raw = folder / "states.bin"
    seal = json.loads((HERE / "blind/historical.json").read_bytes())[1]["files_sha256"]
    require(digest(raw) == seal["states.bin"], "wrong raw states")
    states = np.fromfile(raw, dtype="<f8").reshape(-1, 64)
    summary = json.loads((HERE / "history.json").read_bytes())["trials"][-1]
    require(summary["source"] == seal["hashes.json"], "different archive")
    data = summary["physical"]
    events = data["releases"]
    pulse = json.loads((HERE / "inputs/historical_g3.json").read_bytes())["disturbance"][0]
    require(pulse["first_step"] == events[0]["wrench_step"], "different disturbance anchor")
    dark = "#152944"
    soft = "#50627b"
    blue = "#1365b6"
    orange = "#ac4717"
    green = "#00735e"
    items = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 688" width="1120" height="688" role="img" aria-label="G3 F2 首次放手、再接触与重抓后放手的物理时序">',
        '<rect width="1120" height="688" fill="#f7f9fc"/>',
        '<g font-family="system-ui,Microsoft YaHei,sans-serif">',
    ]
    add = items.append

    def label(x, y, s, sz=15, color=dark, weight=400, align="start"):
        add(
            f'<text x="{x}" y="{y}" font-size="{sz}" fill="{color}" font-weight="{weight}" text-anchor="{align}">{s}</text>'
        )

    def line(x1, y1, x2, y2, color="#d9e1eb", style=""):
        add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" {style}/>')

    label(32, 40, "首次放稳后仍发生回触，重抓后才持续达标", 26, dark, 700)
    label(
        32, 69, "历史 G3 · XR F2  /  同一回合的两次开爪收包对齐至 0 ms  /  只比较事件顺序", 16, soft
    )
    for i, r in enumerate(events):
        left = 24 + 540 * i
        add(
            f'<rect x="{left}" y="92" width="530" height="475" rx="10" fill="white" stroke="#dce4ee"/>'
        )
        base = r["open_step"]
        label(
            left + 18,
            124,
            ("01   首次放手" if not i else "02   重抓后放手")
            + f"   ·   {r['relative_ms'] / 1000:.3f} s",
            18,
            dark,
            650,
        )
        label(
            left + 18,
            152,
            (
                "开爪时已有桌面支撑，+994 ms 再触垫"
                if not i
                else "脱垫后 26 ms 才获得桌面支撑，无再触垫"
            ),
            14,
            soft,
        )

        def x(k, left=left, base=base):
            return left + 104 + (k - base) * 0.64

        def y(v):
            return 362 - v * 3.6

        label(left + 18, 187, "水平误差  / mm", 14, blue, 650)
        for n in (0, 15, 30, 45):
            line(
                x(base),
                y(n),
                x(base + 625),
                y(n),
                orange if n == 15 else "#e0e6ee",
                'stroke-dasharray="4 3"' if n == 15 else "",
            )
            label(x(base) - 10, y(n) + 5, n, 13, orange if n == 15 else soft, 400, "end")
        for t in range(0, 1251, 250):
            pos = x(base + t / 2)
            line(pos, 200, pos, 504, "#e5eaf2")
            label(pos, 528, t, 13, soft, 400, "middle")
        for j, (key, name, color) in enumerate(
            [
                ("pad_runs", "指垫接触", blue),
                ("b_support_runs", "桌面支撑", green),
                ("windows", "合格窗末端", dark),
                ("wrench", "扰动生效", orange),
            ]
        ):
            top = 382 + 32 * j
            label(left + 12, top + 13, name, 13, color, 600)
            add(f'<rect x="{x(base)}" y="{top}" width="400" height="15" fill="#eef2f6"/>')
            if key == "windows":
                spans = data[key]
            elif key == "wrench":
                spans = (
                    [] if r["wrench_step"] is None else [[r["wrench_step"], pulse["end_exclusive"]]]
                )
            else:
                spans = r[key]
            for a, b in spans:
                a, b = max(a, base), min(b, base + 625)
                if a < b:
                    add(
                        f'<rect x="{x(a):.2f}" y="{top}" width="{(b - a) * 0.64:.2f}" height="15" fill="{color}"><title>{2 * (a - base)}–{2 * (b - base)} ms</title></rect>'
                    )
        err = (
            np.linalg.norm(states[base : base + 626, 49:51] - np.array(r["goal_xy"]), axis=1) * 1000
        )
        require(err.max() < 45, "adjust axis")
        points = " ".join(f"{x(base + n):.2f},{y(v):.2f}" for n, v in enumerate(err))
        add(f'<polyline points="{points}" fill="none" stroke="{blue}" stroke-width="2.5"/>')
        label(left + 16, 551, "相对时间  / ms", 13, soft)
        label(left + 504, 551, f"脱垫 +{r['pad_loss_delay_ms']} ms", 13, soft, 600, "end")
    label(32, 601, "事件间隔", 15, dark, 700)
    label(
        120,
        601,
        "首次开爪后 6.790 s 重新闭爪。第二次双垫悬空且达到 580 mm 持续 1.968 s。",
        15,
        dark,
    )
    label(
        32,
        635,
        "蓝线来自 500 Hz 物体世界坐标。虚线为 15 mm 门槛，完整验收还需抓持、抬升、支撑、脱垫、速度与安全证据。",
        14,
        soft,
    )
    label(
        32,
        660,
        "合格窗末端表示此前连续 200 ms 达标的右边界。此图不估计调度的因果效应，也不计入 R36 分母。",
        14,
        soft,
    )
    return "\n".join([*items, "</g></svg>"])


if __name__ == "__main__":
    print(svg(Path(sys.argv[1])))
