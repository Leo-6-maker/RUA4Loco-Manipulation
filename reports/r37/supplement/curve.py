"""Render published V02 velocity, translation and contact timing without external assets."""

import argparse
from pathlib import Path

from .audit_contact import ROOT, read, require


def chart():
    x0 = 147
    width = 888

    def px(t):
        return x0 + t * width / 120

    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1140" height="770" viewBox="0 0 1140 770" role="img" aria-labelledby="title description">',
        '<title id="title">V02 施力时序与物体位移</title>',
        '<desc id="description">四臂均 KEEP。C2 从第 82 毫秒起左垫回触，速度下降。静态几何、接触位和动量都不能分离各接触的切向冲量。</desc>',
        '<rect width="1140" height="770" fill="#f8fafc"/>',
        '<g font-family="Segoe UI, Microsoft YaHei, Noto Sans CJK SC, sans-serif" fill="#15273b">',
    ]

    def text(x, y, s, size=15, anchor="start", color="#15273b", bold=400):
        out.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" fill="{color}" font-weight="{bold}">{s}</text>'
        )

    def rect(x, y, w, h, c):
        out.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" fill="{c}"/>')

    def line(x, y, u, v, c="#d0dae4", dash="none"):
        out.append(f'<path d="M{x:g} {y:g}L{u:g} {v:g}" stroke="{c}" stroke-dasharray="{dash}"/>')

    text(43, 42, "V02    四臂均保留原提议，回触时间与速度开始分岔", 24, bold=700)
    text(
        44,
        74,
        "按各自物体外力起点对齐  ·  +1.24 N × 120 ms  ·  每步 2 ms  ·  位移相对各自起点",
        16,
        color="#466078",
    )
    source = read(ROOT / "contact/force_steps.csv")
    cmap = [
        ("V-06", "C0", "#3568a7", "none"),
        ("V-08", "C1", "#6549ac", "7 3"),
        ("V-05", "C3", "#176356", "3 4"),
        ("V-07", "C2", "#bd4819", "none"),
    ]
    for j, (case, arm, c, dash) in enumerate(cmap):
        x = 150 + j * 211
        out.append(
            f'<path d="M{x} 108h45" stroke="{c}" stroke-width="3" stroke-dasharray="{dash}"/>'
        )
        text(x + 55, 113, arm + "    " + case, 15, color=c, bold=600)
    for title, top, low, high, marks, value, after in [
        ("Y 速度 (m/s)", 146, -0.10, 1.6, [0, 0.5, 1, 1.5], "vy_m_s", "vy_next_m_s"),
        ("Y 位移 (mm)", 365, -4, 88, [0, 20, 40, 60, 80], "y_mm", "y_next_mm"),
    ]:

        def py(u, top=top, low=low, high=high):
            return top + 162 * (1 - (u - low) / (high - low))

        text(45, top - 7, title, 15, bold=600)
        rect(x0, top, width, 162, "#ffffff")
        rect(px(82), top, px(86) - px(82), 162, "#ffebce")
        for t in marks:
            y = py(t)
            line(x0, y, px(120), y)
            text(x0 - 14, y + 5, str(t), 14, "end")
        for t in range(0, 121, 20):
            line(px(t), top, px(t), top + 162)
        for t in (82, 86):
            line(px(t), top, px(t), top + 162, "#a5744b", "3 3")
        for case, _arm, c, dash in cmap:
            seq = [r for r in source if r["name"] == case]
            require(len(seq) == 60, "complete curve")
            base = float(seq[0][value]) if value == "y_mm" else 0
            vals = [float(q[value]) - base for q in seq] + [float(seq[-1][after]) - base]
            coords = " ".join(f"{px(t * 2):.2f},{py(y):.2f}" for t, y in enumerate(vals))
            out.append(
                f'<polyline points="{coords}" stroke="{c}" stroke-width="2.6" fill="none" stroke-dasharray="{dash}"/>'
            )
        text(px(82) - 4, top + 179, "82", 13, "end", "#90452a")
        text(px(86) + 4, top + 179, "86", 13, color="#90452a")
    text(45, 572, "对齐后的接触位", 16, bold=600)
    rect(367, 558, 19, 13, "#397b89")
    text(396, 571, "B 桌", 15)
    rect(460, 558, 19, 13, "#c64e1f")
    text(490, 571, "左指垫", 15)
    for j, (case, arm, c, _dash) in enumerate(cmap):
        y = 591 + 25 * j
        text(x0 - 18, y + 14, arm, 15, "end", c, 600)
        seq = [q for q in source if q["name"] == case]
        rect(px(0), y, width, 18, "#e5ebf1")
        for t, q in enumerate(seq):
            if int(q["surface1"]) & 4:
                rect(px(t * 2), y, width / 60, 8, "#397b89")
            if int(q["pad1"]):
                rect(px(t * 2), y + 10, width / 60, 8, "#c64e1f")
        text(
            px(120) + 12, y + 15, str(2 * sum(int(q["pad1"]) > 0 for q in seq)) + " ms", 14, color=c
        )
    for t in range(0, 121, 20):
        text(px(t), 712, str(t), 14, "middle")
    text(1095, 712, "ms", 14, "middle")
    text(
        44,
        746,
        "接触取下一行以对齐该施力步。C0、C1、C3 曲线接近重合。标记给出接触时段，未记录逐对力矢量。",
        15,
        color="#466078",
    )
    return ("\n".join([*out, "</g>", "</svg>"]) + "\n").encode()


if __name__ == "__main__":
    opt = argparse.ArgumentParser(description=__doc__)
    opt.add_argument("--write", type=Path)
    dest = opt.parse_args().write
    if dest:
        with dest.open("xb") as f:
            f.write(chart())
    else:
        require((ROOT / "V02.svg").read_bytes() == chart(), "chart mismatch")
