"""Offline HTML. Historical evidence only, no runtime requests or assets."""

import argparse
from html import escape
from pathlib import Path

from research.r46c.archives import require
from research.r46c.onset import STATE, TICK, read_at, step

from .recount import OUT, rows
from .sources import g2_rows

HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>首次携物起步 · 16 源核对</title>
<style>
body{background:#f4f5f1;color:#162d38;font:16px/1.6 system-ui,sans-serif;max-width:1050px;margin:auto;padding:24px}
h1{font-size:clamp(24px,4vw,40px);margin:.3em 0}small{color:#456174;font-weight:600;letter-spacing:1px}
header{border-top:5px solid #205349;padding:18px 0}summary{display:flex;align-items:center;gap:14px;cursor:pointer;padding:14px 18px;flex-wrap:wrap}
summary b{color:#124b4d;font-size:19px}summary em{margin-left:auto;font-style:normal;background:#edf3f1;padding:3px 9px;border-radius:5px}
details{background:white;border:1px solid #d3dddb;margin:10px 0;border-radius:10px}details[open] summary{border-bottom:1px solid #d3dddb}
section{padding:10px 20px}svg{width:100%;font-size:14px}text{fill:#355264}strong{color:#a24929}
p{margin:10px 0}.trace{overflow:auto}.trace svg{min-width:690px}footer{color:#51676e;margin:28px 0}
</style><header><small>RUA　/　R46-C6　　 原始 R44 G2 · V　/　500 Hz</small>
<h1>离开指垫后，物体在哪里停下？</h1>
<p>展开源编号并排查阅。每条线只来自原 V。S1 为对历史前缀的建议，F 未启动。横轴从首条实际受理的携物 WALK 算起，16 源均与 SL 同拍。</p>
<p>可先比较 <b>023、113、037</b>。023 与 113 的首碰余量几乎相同，420 ms 时却已相差约 37 mm。037 更晚越边。原物理交付 11/16，交付且实退 8/16，J 为 8/16。</p></header>"""


def chart(lines, limit, lo, hi, marks):
    def x(t):
        return 60 + 840 * t / limit

    def y(v):
        return 24 + 164 * (hi - max(lo, min(v, hi))) / (hi - lo)

    def line(a, b, c, d, col, width=1):
        return (
            f'<path d="M{a:.1f},{b:.1f} L{c:.1f},{d:.1f}" stroke="{col}" stroke-width="{width}"/>'
        )

    s = '<svg viewBox="0 0 930 255" role="img" aria-label="时间毫秒与位置毫米">'
    if limit > 420:
        s += f'<rect x="{x(420)}" y="24" width="{x(490) - x(420)}" height="164" fill="#fff1cc"/>'
    for v in range(lo, hi + 1, 20):
        s += line(x(0), y(v), x(limit), y(v), "#cfdbdb" if v else "#849a9e")
        s += f'<text x="50" text-anchor="end" y="{y(v) + 5:.1f}">{v}</text>'
    for t in range(0, limit + 1, limit // 6 if limit == 300 else 100):
        s += f'<text x="{x(t):.1f}" y="210" text-anchor="middle">{t}</text>'
    for t, label in marks:
        if t is None or t > limit:
            continue
        s += line(x(t), 24, x(t), 188, "#bfa98c")
        s += f'<text x="{x(t):.1f}" text-anchor="middle" y="17">{escape(label)}</text>'
    for j, (xy, label, color) in enumerate(lines):
        pts = " ".join(f"{x(t):.2f},{y(v):.2f}" for t, v in xy if t <= limit)
        s += f'<polyline fill="none" stroke="{color}" points="{pts}" stroke-width="2.4"/>'
        z = 65 + j * 207
        s += (
            line(z, 237, z + 22, 237, color, 3)
            + f'<text x="{z + 29}" y="242">{escape(label)}</text>'
        )
    return s + "</svg>"


def piece(k, d, clock, truth, decision, tail):
    name = k["block"][-3:]
    a = int(clock["receipt_k"])
    dr = int(clock["drive_index"])
    with (d / "states.bin").open("rb") as s, (d / "ticks.bin").open("rb") as f:
        states = [read_at(s, STATE, a + i) for i in range(501)]
        ticks = [read_at(f, TICK, dr + i) for i in range(61)]
    target = []
    v0 = ticks[0][9]
    for j, t in enumerate(ticks):
        time = 2 * (step(dr + j) - a)
        if target:
            target.append((time, target[-1][1]))
        target.append((time, 1000 * (t[9] - v0)))

    def delta(channel):
        return [
            (i * 2, 1000 * (row[channel] - states[0][channel]))
            for i, row in enumerate(states[:151])
        ]

    def mm(field):
        return f"{float(truth[field]):+.2f}"

    off, tap = int(truth["off_ms"]), int(truth["tap_ms"])
    require(states[off // 2][59] == 0 and int(states[tap // 2][61]) & 1, "mark")
    bottom = int(truth["floor_2s_ms"]) if truth["floor_2s_ms"] else None
    labels = (
        "已交付且实退"
        if tail["joint_exit"] == "1"
        else "已交付，未实退"
        if tail["at42"] == "1"
        else f"{bottom} ms 触地"
        if bottom
        else "未交付"
    )
    option = "建议减速" if decision["mapped"] == "F" else "建议保持"
    box = f"""<details{" open" if name in ("023", "113") else ""}><summary><b>▸ {name}</b>
    <span>{option}　XR {decision["xr"]} ms　相对相位 {decision["relative"]}</span><span>离垫 {mm("off_vx")} mm/s　首碰 {mm("tap_mx")} mm</span><em>{labels}</em></summary>
    <section><p><b>前 300 ms　各自相对于起点的世界 X 变化</b>　单位 mm</p>
    <div class="trace">"""
    box += chart(
        [
            (target, "求解参考", "#9e4771"),
            (delta(15), "末端", "#0e7585"),
            (delta(49), "物心", "#b3511a"),
            (delta(8), "机身", "#687586"),
        ],
        300,
        -80,
        20,
        [(10, "切换"), (off, "离垫"), (tap, "碰 A")],
    )
    box += f"""</div><p>实际参考跳变 {float(clock["target_dx"]):+.2f} mm，重建目标转角 {float(truth["reset_angle_deg"]):.2f}°。首个推理机会 +{clock["rl_delay_ms"]} ms，最早应用下界 +{int(clock["apply_earliest_ms"]) - int(clock["accepted_ms"])} ms，首次电机响应未记录。WALK 在 +{clock["live_ms"]} ms 被替换。</p>
    <p><b>前 1,000 ms　物心到 A 桌近边的有符号余量</b>　单位 mm</p><div class="trace">"""
    # Break the line on leaving the plotting range; never flatten out-of-range values.
    series = []
    for i, r in enumerate(states):
        margin = r[49] * 1000 - 390
        if margin < -120 or margin > 60:
            break
        series.append((i * 2, margin))
    box += chart(
        [(series, "x − 390 mm", "#b3511a")],
        1000,
        -120,
        60,
        [(off, "离垫"), (tap, "碰 A"), (420, "外力"), (bottom, "触地")],
    )
    box += f"""</div><p>离垫 +{off} ms，首次碰 A +{tap} ms。外力施加前一刻余量 <strong>{mm("x420_mx")} mm</strong>。黄色区间为原脚本的 Y 向外力。"""
    if len(series) < 501:
        box += f"曲线从 +{2 * len(series)} ms 起超出图幅。"
    return box + f" 原历史 J = {truth['J']}。</p></section></details>"


def run(root, out):
    pieces = []
    for src, c, r, p, t in zip(
        g2_rows(root),
        *(
            rows(OUT / n)
            for n in ["v_clock.csv", "panel_v.csv", "prefix_check.csv", "panel_tail.csv"]
        ),
        strict=True,
    ):
        k, d, _, h, _ = src
        require(
            k["block"] == r["block"] == c["block"] == p["block"] == t["block"] and h == c["seal"],
            "binding",
        )
        pieces.append(piece(k, d, c, r, p, t))
    with out.open("x") as f:
        f.write(
            HEAD
            + "\n".join(pieces)
            + "<footer>横轴均为 ms。标记是档案首次记录行，可能已含碰撞响应。机身、物心取预积分位姿，末端使用原记录的缓存位姿。余量只表示物心投影。测量与因果限制见同目录 REPORT.md。</footer></html>\n"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    run(a.root, a.output)
