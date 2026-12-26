"""Recreate the vector figure from the derived (public) keyframe projection."""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path


def figure(source):
    data = json.loads(
        source.split('<script id="raw" type="application/json">', 1)[1].split("</script>", 1)[0]
    )
    examples = data["examples"][:2]
    elements = []
    add = elements.append
    ink = "#193647"
    sub = "#4d6573"
    red = "#b84124"
    mint = "#107567"
    blue = "#2465a0"
    add(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 824" width="1200" height="824" role="img" aria-labelledby="ttl dsc">'
    )
    add(
        '<title id="ttl">P05 放手与末次撤臂的实测对照</title><desc id="dsc">两臂均在外力期间回触。第 22 格末次开爪后，参考原点远低于 TCP，腕部净空在撤臂首 154 毫秒内降至 0.22 毫米。</desc>'
    )
    add(
        '<style>text{font-family:"Segoe UI","Microsoft YaHei","Noto Sans CJK SC",sans-serif;font-variant-numeric:tabular-nums}</style>'
    )

    def box(x, y, w, h, fill):
        add(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}"/>')

    def label(x, y, value, color=ink, size=16, strong=False, align="start"):
        add(
            f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" font-weight="{650 if strong else 400}" fill="{color}" text-anchor="{align}">{html.escape(str(value))}</text>'
        )

    def curve(points, color, width=2.7, dash="none"):
        coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        add(
            f'<polyline points="{coords}" stroke="{color}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="{dash}" fill="none"/>'
        )

    def axes(x, y, w, h, xr, yr, xt, yt, unit):
        def X(v):
            return x + (v - xr[0]) / (xr[1] - xr[0]) * w

        def Y(v):
            return y + h - (v - yr[0]) / (yr[1] - yr[0]) * h

        for v in xt:
            label(X(v), y + h + 24, v, sub, 14, align="middle")
        for v in yt:
            label(x - 12, Y(v) + 5, v, sub, 14, align="end")
            curve([(x, Y(v)), (x + w, Y(v))], "#dbe5e6", 1)
        label(x + w, y + h + 49, unit, sub, 14, align="end")
        return X, Y

    box(0, 0, 1200, 824, "#f5f8f7")
    box(0, 0, 1200, 98, "#112f3c")
    label(34, 42, "两次回触，一次保护停机", "white", 28, True)
    label(
        34,
        75,
        "RUA / SYSTEM0    ·    R36 J1    /    P05  ·  F2    /    异步 XR    /    额外时延 0 ms",
        "#c6dfe6",
        16,
    )
    for x, color, t in [
        (796, "#ffaf95", "#22    01 · H1 + R1"),
        (985, "#79e3c7", "#21    11 · H2 + R1"),
    ]:
        box(x, 39, 7, 19, color)
        label(x + 17, 55, t, color, 17, True)
    for start in (24, 610):
        box(start, 116, 566, 298, "#ffffff")
    label(45, 149, "1   首次放手后的双垫法向合力  /  N", ink, 19, True)
    peak = max(row[1] for s in examples for row in s["force"])
    if peak > 5:
        raise ValueError("unexpected force scale")
    X, Y = axes(
        84,
        174,
        476,
        169,
        (-20, 218),
        (0, 5),
        [-20, 0, 40, 80, 128, 180, 218],
        range(6),
        "相对外力施加 / ms",
    )
    box(X(0), Y(5), X(128) - X(0), Y(0) - Y(5), "#fff0d9")
    label(X(0) + 8, Y(4.3), "+Y 1.32 N", "#94600f", 14)
    label(X(0) + 8, Y(3.65), "128 ms", "#94600f", 14)
    for s, col in zip(examples, [red, mint], strict=True):
        curve([(X(t - s["milestones"]["外力开始"]), Y(v)) for t, v in s["force"]], col)
    label(631, 149, "2   第六连杆至 B 桌的几何间距  /  mm", ink, 19, True)
    X, Y = axes(
        678,
        174,
        454,
        169,
        (0, 154),
        (0, 30),
        [0, 40, 80, 120, 154],
        [0, 10, 20, 30],
        "相对重抓后首次撤臂绑定 / ms",
    )
    for s, col in zip(examples, [red, mint], strict=True):
        points = [
            (X(t - s["ret"]), Y(gap)) for t, _, _, gap in s["profile"] if 0 <= t - s["ret"] <= 154
        ]
        curve(points, col)
        end = points[-1]
        label(
            end[0] - (62 if s["alarm"] else 12),
            end[1] - (13 if s["alarm"] else -23),
            "0.220" if s["alarm"] else "26.021",
            col,
            15,
            True,
            "end",
        )
    box(24, 430, 1152, 328, "#ffffff")
    label(45, 463, "3   第 22 格重抓后的下降与撤臂  /  世界高度 mm", ink, 19, True)
    for x, col, t in [(731, red, "已绑定参考"), (904, blue, "TCP 实测"), (1052, mint, "物心实测")]:
        curve([(x, 457), (x + 27, 457)], col)
        label(x + 35, 462, t, col, 15)
    s = examples[0]
    X, Y = axes(
        86,
        493,
        1044,
        197,
        (32.6, 38.2),
        (330, 640),
        [33, 34, 35, 36, 37, 38],
        [350, 400, 450, 500, 550, 600],
        "任务时间 / s",
    )
    box(X(37.766), 493, X(38.2) - X(37.766), 197, "#e8eeee")
    curve([(X(32.6), Y(500)), (X(38.2), Y(500))], sub, 1, "4 5")
    label(X(32.7), Y(500) - 8, "桌面", sub, 14)
    for series, col, i in [
        (s["reference"], red, 1),
        (s["profile"], blue, 1),
        (s["profile"], mint, 2),
    ]:
        curve([(X(row[0] / 1000), Y(row[i])) for row in series], col)
    for value, name, height in [(37.26, "开爪", 607), (37.61, "撤臂", 577)]:
        curve([(X(value), Y(635)), (X(value), Y(340))], ink, 1.2, "3 4")
        label(X(value) - 6, Y(height), name, ink, 15, True, "end")
    label(X(37.98), Y(449), "缺测", sub, 16, False, "middle")
    label(X(37.1), Y(383), "参考起点 353.75", red, 15, True, "end")
    label(
        37,
        788,
        "三幅图的零点不同。第 22 格在 37.764 s 留下最后一个姿态，37.766 s 记录桌碰事件。报警位置没有补画。",
        ink,
        16,
        True,
    )
    label(
        37,
        812,
        "间距来自原始位姿和静态胶囊几何。没有报警当步的接触对，无法唯一定位碰撞部件。首差发生在 H2 改变选择之前。",
        sub,
        15,
    )
    add("</svg>")
    return "\n".join(elements) + "\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("figure", type=Path)
    a = p.parse_args()
    content = figure(a.source.read_text(encoding="utf-8"))
    with a.figure.open("x", encoding="utf-8", newline="") as handle:
        handle.write(content)
