"""Portable audit figure. Data marks use the archived task clock, never wall time."""

import argparse
from pathlib import Path

from .audit_contact import ROOT, read, require


def render():
    state = read(ROOT / "grip/window.csv")
    w = {(r["name"], int(r["dt_ms"])): r for r in state}
    names = sorted({k for k, _ in w} - {"V-17"})
    pulses = [
        r
        for r in read(ROOT / "feedback/published.csv")
        if r["name"] == "V-17" and int(r["dt_ms"]) >= -110
    ]
    tlist = range(-110, 50, 2)
    require(len(names) == 70 and len(pulses) == 16, "figure population")
    ink = "#132f45"
    aux = "#476579"
    hot = "#b83e21"
    cold = "#006e73"
    pale = "#dbe7f0"
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1220" height="802" viewBox="0 0 1220 802" role="img" aria-labelledby="title desc">',
        '<title id="title">V05 第 17 格 · 首抓反馈和原生保护</title>',
        '<desc id="desc">腕部净空和间距变化率对齐首个闭爪受理时刻。物理帧每 2 毫秒记录，最后一个决策拍距保护 10 毫秒仿真时间。报警时没有常规物理帧。</desc>',
        '<rect width="1220" height="802" fill="#f7f9fc"/>',
        '<g font-family="Segoe UI, Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
    ]

    def tx(x, y, text, size=15, c=ink, b=400, anchor="start"):
        out.append(
            f'<text x="{x}" y="{y}" fill="{c}" font-size="{size}" font-weight="{b}" text-anchor="{anchor}">{text}</text>'
        )

    def px(t):
        return 120 + (t + 110) * 5

    def line(x, y, u, v, c="#d4e2eb", width=1, dash="none"):
        out.append(
            f'<path d="M{x} {y} L{u} {v}" fill="none" stroke="{c}" stroke-width="{width}" stroke-dasharray="{dash}"/>'
        )

    def ball(x, y, c, r=4, bg="white"):
        out.append(
            f'<circle cx="{x}" cy="{y:.2f}" r="{r}" stroke="{c}" stroke-width="2" fill="{bg}"/>'
        )

    def rect(x, y, width, height, c):
        out.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" fill="{c}"/>')

    tx(42, 43, "V05 第 17 格    闭爪后腕部仍在接近桌面", 26, ink, 700)
    tx(
        43,
        76,
        "按首个闭爪受理时刻对齐，局部放大 160 ms。图中时间均为仿真时间，间距变化率用过去 10 ms 计算。",
        16,
        aux,
    )
    rect(122, 103, 30, 12, pale)
    tx(164, 115, "70 条首抓对照的逐时范围")
    line(398, 109, 436, 109, cold, 3, "6 3")
    tx(449, 115, "D 第 5 格")
    line(554, 109, 592, 109, hot, 3)
    tx(605, 115, "V 第 17 格")
    ball(728, 109, hot, 4)
    tx(742, 115, "100 Hz 反馈")
    marks = [-100, -80, -60, -40, -20, 0, 20, 40]
    for field, top, lo, hi, labels, title in [
        ("wrist_mm", 165, -1, 30, (0, 5, 10, 15, 20, 25, 30), "腕部净空   mm"),
        (
            "wrist_rate_mm_s",
            406,
            -275,
            50,
            (-250, -200, -150, -100, -50, 0, 50),
            "间距变化率   mm/s",
        ),
    ]:

        def py(v, top=top, lo=lo, hi=hi):
            return top + 177 * (hi - v) / (hi - lo)

        tx(42, top - 16, title, 16, ink, 700)
        rect(120, top, 800, 177, "#ffffff")
        low = []
        high = []
        for t in tlist:
            vec = [float(w[n, t][field]) for n in names]
            low.append(f"{px(t)},{py(min(vec)):.2f}")
            high.append(f"{px(t)},{py(max(vec)):.2f}")
        pts = " ".join(low + high[::-1])
        out.append(f'<polygon points="{pts}" fill="{pale}"/>')
        for label in labels:
            line(120, py(label), 920, py(label), "#98abbb" if label == 0 else "#d2dfe8")
            tx(104, py(label) + 5, str(label), 14, aux, anchor="end")
        for t in marks:
            line(px(t), top, px(t), top + 177, "#94aabc" if not t else "#dae3eb")
        for n, col, dash in [("D-05", cold, "6 3"), ("V-17", hot, "none")]:
            pts = " ".join(f"{px(t)},{py(float(w[n, t][field])):.2f}" for t in tlist)
            out.append(
                f'<polyline points="{pts}" stroke="{col}" stroke-width="3" stroke-dasharray="{dash}" fill="none"/>'
            )
        for r in pulses:
            ball(px(int(r["dt_ms"])), py(float(r[field])), hot)
        ball(px(48), py(float(w["V-17", 48][field])), hot, 3, hot)
        line(920, top, 920, top + 177, hot, 2, "4 3")
    tx(42, 626, "选拍", 16, ink, 700)
    line(120, 621, 920, 621)
    for r in pulses:
        t = int(r["dt_ms"])
        ball(px(t), 621, ink, 5, ink if r["selected"] == "1" else "white")
    line(920, 604, 920, 632, hot, 2, "4 3")
    for t in marks:
        tx(px(t), 657, ("+" if t > 0 else "") + str(t), 15, ink, 600 if not t else 400, "middle")
    tx(520, 689, "相对闭爪受理时刻   ms", 15, aux, 400, "middle")
    rect(947, 145, 244, 540, "#eaf0f6")
    for i, (label, main, reason) in enumerate(
        [
            ("−20 ms    第 606 拍", "提议闭爪 1010", "−10 ms 最新反馈用于写前检查"),
            ("0 ms    第 608 拍", "闭爪已受理", "手臂仍执行 1009 的参考"),
            ("+10 ms    第 609 拍", "腕速 −249.6 mm/s", "此时已超出所有对照的范围"),
            ("+40 ms    最后正常选拍", "腕隙 1.746 mm", "末行 +48 ms 的 0.0145 mm 未发布"),
            ("+50 ms    原生保护", "table_collision", "无报警步位姿和接触体编号"),
        ]
    ):
        y = 177 + i * 106
        tx(962, y, label, 14, aux, 600)
        tx(962, y + 29, main, 19, hot if i >= 2 else ink, 700)
        tx(962, y + 54, reason, 13, ink)
        if i < 4:
            line(962, y + 75, 1176, y + 75, "#c7d9e6")
    line(44, 716, 1176, 716)
    tx(
        44,
        745,
        "底栏实心点为已选拍，空心点为只发布。曲线按 2 ms 物理记录绘制，点线在 +48 ms 截止，右侧红色虚线为保护时刻。",
        15,
        aux,
    )
    tx(
        44,
        774,
        "D 第 5 格在闭爪前腕隙更小，随后减速且实际抬升。单次报警不能确定撞击部位、停止所需时间或规则效果。",
        15,
        aux,
    )
    return ("\n".join([*out, "</g>", "</svg>"]) + "\n").encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", type=Path)
    path = cli.parse_args().write
    if path:
        with path.open("xb") as f:
            f.write(render())
    else:
        require((ROOT / "V17.svg").read_bytes() == render(), "V17 timing plot")
