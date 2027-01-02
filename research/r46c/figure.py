"""Render a portable SVG directly from the public R44 V projections."""

import argparse
from pathlib import Path
from xml.sax.saxutils import escape

from .recount import joined

COLORS = {
    "J": "#197261",
    "delivered_no_J": "#427da6",
    "settled_then_failed": "#929da9",
    "midgap": "#c74021",
}
LABELS = ["联合验收 J", "交付未达 J", "曾稳后失败", "早期触地"]


def draw(rows):
    data = [r for r in rows if r["cohort"] == "r44G2" and r["arm"] == "V" and r["walk_k"]]
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 770" width="1200" height="770" role="img">',
        "<title>R44 V 起步状态、目标切换与首次碰桌</title>",
        '<style>text{font-family:system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}</style>',
        '<rect width="1200" height="770" fill="#fbfaf7"/>',
    ]

    def text(x, y, s, size=16, color="#172e39", bold=400, anchor="start"):
        svg.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{bold}" text-anchor="{anchor}">{escape(str(s))}</text>'
        )

    def line(x, y, x2, y2, c="#d6dede", dash="none"):
        svg.append(
            f'<line x1="{x}" x2="{x2}" y1="{y}" y2="{y2}" stroke="{c}" stroke-dasharray="{dash}"/>'
        )

    text(48, 49, "前伸较长时，求解目标往往向后跳得更远", 30, bold=700)
    text(
        48,
        83,
        "R44 G2 · V　每点代表一次实际起步。140 次有起步，另 4 次此前终止。颜色表示原任务结局。",
        18,
    )
    for j, (k, c) in enumerate(COLORS.items()):
        x = 54 + j * 280
        svg.append(f'<circle cx="{x}" cy="121" r="6" fill="{c}"/>')
        text(x + 14, 127, LABELS[j] + "  " + str(sum(r["outcome"] == k for r in data)), 17)
    for i in range(2):
        left = 90 + 575 * i
        top, bot, width = 203, 493, 460
        xs, ys = (
            ([415, 425, 435, 445, 455, 465], [0, 20, 40, 60, 80, 100])
            if not i
            else ([0, 20, 40, 60, 80, 100], [-5, 5, 15, 25, 35, 45, 55])
        )

        def px(x, xs=xs, left=left, width=width):
            return round(left + width * (x - xs[0]) / (xs[-1] - xs[0]), 2)

        def py(y, ys=ys, bot=bot, top=top):
            return round(bot - (bot - top) * (y - ys[0]) / (ys[-1] - ys[0]), 2)

        text(
            left - 30,
            180,
            ["①  首个随行目标回缩量（mm）", "②  首碰 A 桌时的近侧余量（mm）"][i],
            19,
            bold=650,
        )
        for x in xs:
            line(px(x), top, px(x), bot)
            text(px(x), bot + 25, x, 15, anchor="middle")
        for y in ys:
            line(left, py(y), left + width, py(y))
            text(left - 12, py(y) + 5, y, 15, anchor="end")
        if not i:
            line(px(435), top, px(435), bot, "#845619", "5 4")
            text(px(435) + 9, 225, "S1 票 ≥435", 14, "#845619", 600)
        else:
            line(left, py(0), left + width, py(0), "#845619", "5 4")
        text(
            left + width / 2,
            bot + 57,
            ["可见 TCP 相对底盘的水平前伸投影（mm）", "首个随行目标回缩量（mm）"][i],
            17,
            anchor="middle",
        )
        for a in sorted(data, key=lambda r: r["outcome"] == "midgap"):
            jump = -float(a["target_dx"])
            x, y = (float(a["reach_mm"]), jump) if not i else (jump, float(a["edge_impact_mx"]))
            c = COLORS[a["outcome"]]
            rad = 5 if a["outcome"] == "midgap" else 4
            title = escape(f"{a['block']}  {x:.2f} / {y:.2f}  {a['outcome']}")
            svg.append(
                f'<circle cx="{px(x)}" cy="{py(y)}" r="{rad}" fill="{c}" stroke="white" stroke-width=".7" opacity=".85"><title>{title}</title></circle>'
            )
    line(48, 575, 1152, 575)
    for n, (key, title) in enumerate([("soft_start", "S1 减速票"), ("unchanged", "S1 保持票")]):
        group = [a for a in data if a["s1"] == key]
        y = 598 + 48 * n
        text(53, y + 22, f"{title} · {len(group)}", 18, bold=600)
        left = 245.0
        for k, c in COLORS.items():
            count = sum(r["outcome"] == k for r in group)
            if count:
                w = 895 * count / len(group)
                svg.append(f'<rect x="{left:.3f}" y="{y}" width="{w:.3f}" height="31" fill="{c}"/>')
                text(
                    round(left + w / 2, 2),
                    y + 22,
                    count,
                    17,
                    "white" if k != "settled_then_failed" else "#102731",
                    650,
                    "middle",
                )
                left += w
    text(53, 715, "第二图以物体中心 x 减去 390 mm。负值表示物心已出近边，接触仍可能存在。", 16)
    text(
        53,
        743,
        "减速票触及全部 18 次早期触地，也触及 25 次原交付。历史票不能估计减速后的救回或退化。",
        16,
    )
    return "\n".join([*svg, "</svg>", ""])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    with a.output.open("x", encoding="utf-8", newline="") as f:
        f.write(draw(joined(a.input)))
