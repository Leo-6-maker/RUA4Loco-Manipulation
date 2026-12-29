"""Three static, data-driven plates. No browser, network, or third-party package."""

import argparse
from pathlib import Path

from .figures import ACCENT, AMBER, NAVY, QUIET, RUST, TEAL, Canvas
from .records import REPORT, check, create, rows


def dot(p, x, y, colour, r=4):
    p.content.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{colour}" />')


def curve(p, points, colour):
    xy = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    p.content.append(
        f'<polyline points="{xy}" fill="none" stroke="{colour}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round" />'
    )


def head(title, subtitle, ref, height):
    p = Canvas(title, subtitle, 1216, height)
    p.rect(0, 0, 1216, 6, TEAL)
    p.text(40, 38, "RUA   /   R37     ·     " + ref, 16, TEAL, 700)
    p.text(1176, 38, "Go2-X5     /     MuJoCo    ·    500 Hz", 15, QUIET, 500, "end")
    p.text(40, 84, title, 30, NAVY, 700)
    p.text(40, 118, subtitle, 17, QUIET)
    p.line(40, 139, 1176, 139)
    return p


def number(x, k):
    return float(x[k])


def incident(root):
    a = {int(r["ms"]): r for r in rows(root / "incident/motion.csv") if int(r["ms"]) >= 6000}
    check(sorted(a) == list(range(6000, 6130, 2)), "incident sampling")
    p = head(
        "计时结束后，腕部仍向 A 桌下降",
        "首次抓取。竖线标出实际事件，三条曲线共用时间轴。末帧仍无指垫接触，物体仍由 A 桌支撑。",
        "V05    /    第 17 格   ·   C3    /    保护停批",
        810,
    )

    def x(t):
        return round(122 + (t - 6000) * 7.93, 2)

    for t in range(6000, 6131, 10):
        p.text(x(t), 681, str(t), 14, QUIET, 500, "middle")
    lanes = [
        ("腕部到 A 桌", "wrist_mm", 0, 20, [0, 5, 10, 15, 20], TEAL, "mm"),
        ("腕部到方块", "cube_gap_mm", -1, 1, [-1, -0.5, 0, 0.5, 1], ACCENT, "mm"),
        ("TCP 竖直速度", "tip_vz_mm_s", -360, 40, [-300, -200, -100, 0], RUST, "mm/s"),
    ]
    for i, (label, key, low, high, axis, col, unit) in enumerate(lanes):
        top = 217 + 157 * i

        def y(v, origin=top, low_limit=low, h=high):
            return round(origin + (h - v) * 116 / (h - low_limit), 2)

        p.text(43, top - 12, label + "  /  " + unit, 15, col, 700)
        for v in axis:
            p.text(104, y(v) + 5, str(v), 13, QUIET, 500, "end")
            p.line(x(6000), y(v), x(6130), y(v), "#9db2c0" if v == 0 else "#e0eaf0")
        if i == 1:
            p.text(1154, top - 12, "负值表示几何重叠", 14, QUIET, 500, "end")
        for t, c in [(6050, AMBER), (6056, ACCENT), (6080, NAVY), (6130, RUST)]:
            p.line(x(t), top, x(t), top + 116, c, 1)
        q = [(x(t), y(number(r, key))) for t, r in a.items()]
        curve(p, q, col)
        for t in (6050, 6056, 6080, 6128):
            v = number(a[t], key)
            p.hint(f"{t} ms · {v:.5g} {unit}")
            dot(p, x(t), y(v), col, 4.5)
            p.content.append("</g>")
        if i == 0:
            for t, no, dy in [(6050, 2, -13), (6080, 2, 25), (6128, 4, -15)]:
                v = number(a[t], key)
                p.text(x(t) - 9, y(v) + dy, f"{v:.{no}f}", 16, TEAL, 700, "end")
    for t, text, c, align in [
        (6050, "6050  计时结束", AMBER, "end"),
        (6056, "6056  几何分离", ACCENT, "start"),
        (6080, "6080  收到闭爪", NAVY, "middle"),
        (6130, "6130  桌碰报警", RUST, "end"),
    ]:
        p.text(x(t), 178, text, 15, c, 700, align)
        p.line(x(t), 186, x(t), 204, c, 1.4)
    p.text(1175, 708, "距任务原点  /  ms", 14, QUIET, 500, "end")
    p.line(40, 722, 1176, 722)
    p.text(
        40,
        752,
        "从轨迹计时结束起，净空又减少 16.10 mm。速度为已记录 TCP 高度的 2 ms 后向差分。",
        16,
        NAVY,
        600,
    )
    p.text(
        40,
        781,
        "曲线到 6128 ms 为止。报警步缺少状态与碰撞体编号，几何重叠不能给出接触力或因果方向。",
        15,
        QUIET,
    )
    return p.finish()


def divergence(root):
    c = rows(root / "D/choices.csv")
    w = rows(root / "D/placements.csv")
    outputs = {r["order"]: r for r in rows(root / "D/ledger.csv")}
    p = head(
        "同样提前识别风险，实际放手时机不同",
        "每行从第一条受理下降开始。实心点标记真实绑定，空心环标记额外等待。右侧读出本段首撤最小腕隙与整格按时声明。",
        "D   /   对照区组    ·    两种交接",
        861,
    )
    for i, (block, segment, lo, hi, subtitle) in enumerate(
        [
            (
                "D01",
                "1",
                19,
                25,
                "首次放置   ·   C2 与 C3 同拍等待，同拍转放手，比 C1 早 930 ms 开爪。",
            ),
            (
                "D04",
                "2",
                34,
                40,
                "再次放置   ·   C3 先等一拍，重复图像使它回退，最终比 C2 晚 2470 ms 开爪。",
            ),
        ]
    ):
        top = 177 + 299 * i
        p.text(40, top, block, 18, NAVY, 700)
        p.text(103, top, subtitle, 17, NAVY, 600)
        data = {q["arm"]: q for q in w if q["block_id"] == block and q["placement"] == segment}

        def x(t, first=lo):
            return round(139 + 109 * (float(t) * 0.001 - first), 2)

        for t in range(lo, hi + 1):
            xx = x(1000 * t)
            p.text(xx, top + 39, f"{t} s", 14, QUIET, 400, "middle")
            p.line(xx, top + 50, xx, top + 228, "#e6edf2")
        for xx, col in [(860, "开爪时刻"), (989, "最小腕隙"), (1117, "整格声明")]:
            p.text(xx, top + 39, col, 14, QUIET, 400, "middle")
        for j, arm in enumerate(["C0", "C1", "C2", "C3"]):
            y = top + 74 + j * 45
            r = data[arm]
            arm_color = [QUIET, QUIET, ACCENT, TEAL][j]
            p.text(40, y + 5, arm, 17, arm_color, 700)
            p.text(79, y + 5, r["real_moves"] + " 次", 14, QUIET)
            stop = x(r["open_ms"])
            p.line(x(r["first_bind_ms"]), y, stop, y, arm_color, 2)
            p.rect(stop - 4, y - 7, 8, 14, arm_color)
            p.line(stop, y, x(r["first_retract_ms"]), y, "#cddce4", 2)
            for action in [u for u in c if u["order"] == r["order"] and u["placement"] == segment]:
                if action["rx"] == "submit":
                    p.hint("受理 " + action["bind_ms"] + " ms · " + action["proposal_cid"])
                    dot(p, x(action["bind_ms"]), y, arm_color, 5.5)
                    p.content.append("</g>")
                if action["action"] == "WAIT":
                    p.hint("等待 " + action["ms"] + " ms")
                    dot(p, x(action["ms"]), y - 10, AMBER, 5)
                    dot(p, x(action["ms"]), y - 10, "white", 2.6)
                    p.content.append("</g>")
            p.text(860, y + 5, f"{number(r, 'open_ms') / 1000:.2f} s", 16, arm_color, 600, "middle")
            p.text(989, y + 5, f"{number(r, 'wrist_min_mm'):.2f} mm", 16, arm_color, 600, "middle")
            mark = outputs[r["order"]]["claim_ms"]
            p.text(
                1117,
                y + 5,
                "短拒绝" if mark == "NA" else f"{float(mark) / 1000:.2f} s",
                16,
                AMBER if mark == "NA" else arm_color,
                600,
                "middle",
            )
        p.line(40, top + 253, 1176, top + 253)
    p.text(
        40,
        770,
        "竖条为开爪接收，灰线到首次撤臂接收。实心点不包括撤回、等待及转入放手时的空拍。",
        15,
        QUIET,
    )
    p.text(
        40,
        803,
        "D01 的 C1 与 C3 在 21.55 s 的局部输入相同。D04 的 C2 与 C3 在 2.83 s 已出现物理差。",
        16,
        NAVY,
        600,
    )
    p.text(40, 831, "两组均未观察到 C3 将已知物理失败变成成功。D01 的 C0 没有完整末窗。", 15, QUIET)
    return p.finish()


def separations(root):
    windows = rows(root / "outgoing/departures.csv")
    series = rows(root / "outgoing/aligned.csv")
    cases = [
        ("J1-22", "2", "J1    #22", RUST),
        ("D34_F4_switch_plus_nudge_s0_H1", "2", "R34    F4 / s0", AMBER),
        ("D34_F5_carry_slip_table_a_s4_H1", "1", "R34    F5 / s4", TEAL),
    ]
    p = head(
        "撤臂时参考端点更低，也可能保有净空",
        "三次首撤臂按腕部与方块分离时刻对齐。两例保护、一例交付。线段只连接留存的实测采样点，不延伸至报警帧。",
        "历史对照   /   B 桌撤臂    ·    事后几何检查",
        769,
    )

    def y(q):
        return round(491 - q * 10.8, 2)

    def x(t):
        return round(110 + (t + 100) * 3.0, 2)

    for a in range(0, 26, 5):
        p.line(x(-100), y(a), x(145), y(a), "#dfebf2")
        p.text(94, y(a) + 5, a, 14, QUIET, 500, "end")
    for a in [-100, -50, 0, 50, 100, 140]:
        p.text(x(a), 519, a, 14, QUIET, 500, "middle")
    p.text(42, 181, "腕部到 B 桌  /  mm", 16, NAVY, 600)
    p.line(x(0), 196, x(0), y(0), NAVY, 1)
    p.text(x(0), 182, "几何分离", 15, QUIET, 600, "middle")
    p.text(x(144), 551, "相对分离时间  /  ms", 14, QUIET, 500, "end")
    for i, (name, seg, label, col) in enumerate(cases):
        w = next(r for r in windows if r["name"] == name and r["segment"] == seg)
        t = int(w["separated_ms"])
        q = [
            r
            for r in series
            if r["name"] == name
            and r["segment"] == seg
            and -100 <= int(r["relative_ms"]) - t <= 145
        ]
        check(q and len(q) > 5, "outgoing window")
        seq = [(x(int(r["relative_ms"]) - t), y(number(r, "wrist_mm"))) for r in q]
        curve(p, seq, col)
        for key in (t, int(w["until_min_ms"])):
            row = next(z for z in q if int(z["relative_ms"]) == key)
            v = number(row, "wrist_mm")
            p.hint(f"{label} · 首撤后 {key} ms · {v:.3f} mm")
            dot(p, x(key - t), y(v), col, 5)
            p.content.append("</g>")
        status = "桌碰" if w["table_alarm"] == "1" else "交付兼实退"
        y0 = 206 + 120 * i
        p.rect(880, y0 - 14, 8, 19, col, 2)
        p.text(901, y0, label, 17, col, 700)
        p.text(1176, y0, status, 15, col, 600, "end")
        p.text(901, y0 + 27, f"首撤端点余量  {number(w, 'margin_mm'):.2f} mm", 15, NAVY)
        p.text(
            901,
            y0 + 52,
            f"分离后 {int(w['after_separation_to_min_ms'])} ms 到达记录最低点",
            15,
            QUIET,
        )
        p.text(901, y0 + 77, f"最小腕隙  {number(w, 'wrist_min_mm'):.3f} mm", 15, col, 600)
    p.line(42, 580, 1176, 580)
    p.text(42, 617, "同一现象并不足以预测碰撞", 19, NAVY, 700)
    p.text(
        42,
        650,
        "三条记录在首撤接收时指垫均已脱离，腕部与方块仍有几何重叠。起始净空、下降幅度和分离时间各不相同。",
        16,
        NAVY,
    )
    p.text(
        42,
        685,
        "分离取间距首次从负转为非负的实测帧。相对首撤接收，三例分别晚 122、274、496 ms。",
        15,
        QUIET,
    )
    p.text(
        42,
        719,
        "首撤端点余量是新安装参考末端高度减接收时实际 TCP 高度。未记录腕部与物体的接触力。",
        15,
        QUIET,
    )
    return p.finish()


def terminal(root):
    import json

    panels = [
        q
        for q in rows(root / "diagnostics/terminal.csv")
        if q["physical_prior_200ms"] != q["observed_pass"]
    ]
    panels.sort(key=lambda r: r["stage"])
    check(len(panels) == 2, "changed conflicts")
    p = head(
        "两次提前拒绝都发生在临界观测上",
        "F4 换目标后，横轴为核验前最后 20 个不同图像源。蓝点是当时可见的物体位置误差，绿线为相应物理真值。",
        "终态核验   /   事后对照    ·    D08 与 V03",
        646,
    )
    for j, v in enumerate(panels):
        label = v["stage"] + "   #" + v["order"] + "    ·    " + v["arm"]
        t = int(v["tick"])
        x0 = 85 + 577 * j
        p.text(x0 - 35, 181, label, 20, NAVY, 700)
        p.text(x0 + 478, 181, f"第 {t} 拍   /   图像延迟 {v['lag_ms']} ms", 15, QUIET, 500, "end")
        check(abs(number(v, "source_xy_span_mm")) < 1e-9, "nonconstant ground truth")

        def y(z):
            return 411 - 10 * z

        for q in range(0, 21, 5):
            p.text(x0 - 10, y(q) + 4, q, 13, QUIET, 500, "end")
            p.line(x0, y(q), x0 + 478, y(q), RUST if q == 15 else "#dce9f1", 1.5 if q == 15 else 1)
        true = number(v, "current_truth_mm")
        p.line(x0, y(true), x0 + 478, y(true), TEAL, 2)
        for n, (z, src) in enumerate(
            zip(json.loads(v["prior_xy_mm"]), json.loads(v["source_ticks"]), strict=True)
        ):
            x = x0 + 25 * n
            p.hint(f"源拍 {src} · {z:.3f} mm")
            dot(p, x, y(z), RUST if z > 15 else ACCENT, 5 if n == 19 else 4)
            p.content.append("</g>")
            if n in [0, 5, 10, 15, 19]:
                p.text(x, 438, str(src), 13, QUIET, 500, "middle")
        p.text(x0 - 15, 469, f"实测 {true:.2f} mm", 15, TEAL, 600)
        p.text(x0 + 141, 469, f"当拍读数 {number(v, 'xy_mm'):.2f} mm", 15, RUST, 600)
        p.text(
            x0 + 482, 469, f"最近五图 {number(v, 'alternate_xy5_mm'):.2f} mm", 15, NAVY, 600, "end"
        )
    p.line(40, 497, 1176, 497)
    p.text(
        40,
        533,
        "纵轴为水平误差，单位 mm。红线为 15 mm，红点为超过这一门槛的单帧观测。",
        16,
        NAVY,
        600,
    )
    p.text(
        40,
        569,
        "两次核验时物体都已连续 200 ms 达标。五图读数取最近五个不同图像源的坐标中位数，其他条件保持原值。",
        15,
        QUIET,
    )
    p.text(
        40,
        604,
        "两次实际轨迹均在 42 秒前结束。图中没有替代分支的物理结果，不能将两次拒绝计作可救回的交付。",
        15,
        QUIET,
    )
    return p.finish()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reports", type=Path, default=REPORT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for figure in (divergence, incident, separations, terminal):
        create(args.output / (figure.__name__ + ".svg"), figure(args.reports))
