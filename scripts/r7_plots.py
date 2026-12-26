"""Small reproducible SVG report figures, all from sealed local R7 tables."""

import csv
from pathlib import Path
from xml.etree import ElementTree

from r7_common import read, require, source
from wbc_plots import dot, line, start, text

INK = "#173950"
TEAL = "#007D73"
ORANGE = "#A84321"
BLUE = "#155A9E"
MUTED = "#4D6676"
GRID = "#DBE5EB"


def table(folder, name):
    with (folder / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


def rect(x, y, w, h, color):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="3" fill="{color}"/>'


def write(path, doc):
    svg = "\n".join([*doc, "</g></svg>"])
    ElementTree.fromstring(svg)
    path.write_text(svg + "\n", encoding="utf8")


def trajectory(out, folder):
    sample = [v for v in table(folder, "sample_truth") if v["slot"] == "W0-02"]
    states = [v for v in table(folder, "shadows") if v["slot"] == "W0-02"]
    doc = start(
        "闭合后立即再开，只有再开留下了 200 ms 采样窗",
        "R6 历史记录  ·  9b4a5c2a  ·  由原生关节重算指垫间距  ·  横轴为仿真时间（秒）",
    )

    def xp(t):
        return 78 + (t - 14.6) * 212

    def yp(y):
        return 333 - y * 2.68

    for step in (0, 20, 40, 60, 80):
        y = yp(step)
        doc.extend([line(78, y, 955, y), text(64, y + 5, step, 14, "end", MUTED)])
    doc.append(text(78, 98, "开度（mm）", 14, "start", MUTED))
    for step in [15, 15.5, 16, 16.5, 17, 17.5, 18, 18.5]:
        x = xp(step)
        doc.extend([line(x, 335, x, 340), text(x, 360, step, 14, "middle", MUTED)])
    coords = " ".join(
        f"{xp(float(r['sim'])):.1f},{yp(float(r['physical_mm'])):.2f}" for r in sample
    )
    doc.append(f'<polyline fill="none" stroke="{INK}" stroke-width="3" points="{coords}"/>')
    for r in states:
        if r["declaration"] != "REPORTED":
            continue
        who = r["judge"]
        x = xp(float(r["sim_s"]))
        y = yp(float(r["physical_gap_mm"]))
        name = {"P150": "P", "S": "S", "T": "T"}[who]
        color = {"S": BLUE, "P150": ORANGE, "T": TEAL}[who]
        doc.extend(
            [
                dot(x, y, color),
                text(
                    x + ({"T": 7, "P150": -5}.get(who, 0) if r["seq"] == "3" else 0),
                    y - 15,
                    name,
                    16,
                    "middle",
                    color,
                    True,
                ),
            ]
        )
    for x, k in [(150, "张开"), (408, "闭合"), (617, "再开")]:
        doc.append(text(x, 244, k, 16, "middle", MUTED, True))
    doc.extend(
        [
            rect(30, 378, 940, 39, "#EFF5F8"),
            text(49, 403, "S  首帧到位", 15, "start", BLUE, True),
            text(245, 403, "P  原服务完成（150 ms）", 15, "start", ORANGE, True),
            text(545, 403, "T  观测持续 200 ms，仅再开有足够证据", 15, "start", TEAL, True),
        ]
    )
    write(out / "trajectory.svg", doc)


def dwell(out, folder):
    actions = table(folder, "actions")
    doc = start(
        "三次闭合都在 200 ms 之前被下一条命令截断",
        "独立物理复核  ·  从首次符合条件到共同终点的末段连续时长（仿真毫秒）  ·  每行是一次历史启动",
    )
    x0 = 146
    for k in [0, 100, 200, 300, 400, 500, 600, 700, 800]:
        x = x0 + k * 0.95
        doc.extend(
            [
                line(x, 113, x, 347, INK if k == 200 else GRID, 2 if k == 200 else 1),
                text(x, 104, k, 13, "middle", INK if k == 200 else MUTED, k == 200),
            ]
        )
    for i, slot in enumerate(("W0-02", "W0-03", "W0-04")):
        a, b = [r for r in actions if r["slot"] == slot and r["action"] != "open"]
        y = 139 + i * 78
        doc.extend(
            [
                text(32, y + 7, slot, 16, "start", INK, True),
                text(32, y + 27, a["episode"][-8:], 13, "start", MUTED),
            ]
        )
        for j, row in enumerate((a, b)):
            v = round(float(row["actual_dwell_at_end_ms"]))
            w = v * 0.95
            color = TEAL if j else ORANGE
            doc.extend(
                [
                    rect(x0, y - 14 + j * 26, w, 17, color),
                    text(x0 + w + 7, y + j * 26, str(v), 14, "start", color, True),
                ]
            )
    doc.extend(
        [
            rect(36, 372, 16, 16, ORANGE),
            text(60, 386, "闭合（截断）", 15, "start", ORANGE),
            rect(244, 372, 16, 16, TEAL),
            text(269, 386, "再开（采样窗满足）", 15, "start", TEAL),
            text(960, 386, "200 ms 是研究附加要求，原服务约定 150 ms", 15, "end", MUTED),
            text(
                36,
                413,
                "没有连续 100 个 2 ms 区间。逐物理步的稳定性仍不可判定。",
                14,
                "start",
                MUTED,
            ),
        ]
    )
    write(out / "dwell.svg", doc)


def starts(out, folders):
    reg = table(folders["A0"], "endpoint_vectors")
    geometry = table(folders["W2geometry"], "station_relative")
    narrow = table(folders["W2bounds"], "narrow")
    fixed = {(v["slot"], v["site"]) for v in narrow if v["sampled_clearance_met"] == "True"}
    doc = start(
        "十次启动的世界位置复位与固定工位投影",
        "左图为 45 个共享启动的两两比较，右图为同一批轨迹对五个固定工位的采样检查。所有工位均未获运动准入。",
    )
    doc.extend(
        [
            text(34, 101, "原复位门槛  ·  失败 16 / 45", 16, "start", INK, True),
            text(510, 101, "工位号", 16, "start", INK, True),
            text(782, 101, "投影重叠次数", 16, "start", INK, True),
        ]
    )
    for i in range(1, 11):
        doc.extend(
            [
                text(50, 135 + i * 22, f"{i:02}", 13, "middle", MUTED),
                text(86 + (i - 1) * 32, 134, f"{i:02}", 13, "middle", MUTED),
                text(535, 135 + i * 22, f"{i:02}", 13, "middle", MUTED),
            ]
        )
    for i in range(1, 6):
        doc.append(text(570 + (i - 1) * 39, 134, i, 13, "middle", MUTED))
    for row in reg:
        i, j = [int(row[k][-2:]) for k in ("second", "first")]
        doc.append(
            rect(72 + (j - 1) * 32, 120 + i * 22, 29, 19, ORANGE if row["gate"] == "FAIL" else TEAL)
        )
    for r in geometry:
        i = int(r["slot"][-2:])
        j = int(r["site"])
        require(r["observations"] != "INSUFFICIENT" or (r["slot"], r["site"]) in fixed, "bounds")
        doc.append(
            rect(
                554 + (j - 1) * 39,
                120 + i * 22,
                34,
                19,
                ORANGE if r["observations"] == "OVERLAP" else TEAL,
            )
        )
    for k in range(1, 6):
        n = sum(v["observations"] == "OVERLAP" and v["site"] == str(k) for v in geometry)
        doc.extend(
            [
                text(784, 158 + (k - 1) * 33, "工位 " + str(k), 15, "start", MUTED),
                text(938, 158 + (k - 1) * 33, f"{n} / 10", 16, "end", ORANGE if n else TEAL, True),
            ]
        )
    doc.extend(
        [
            text(35, 389, "F0 编号   ·   同一对只画一次", 14, "start", MUTED),
            rect(390, 376, 16, 16, ORANGE),
            text(416, 389, "复位失败或投影重叠", 14, "start", ORANGE),
            rect(640, 376, 16, 16, TEAL),
            text(666, 389, "复位通过或采样点满足间距", 14, "start", TEAL),
            text(
                35,
                414,
                "F0-08 对工位 1 已核对临界点。空场轨迹缺少实际靠近、接触和持物，不能用作避碰成功率。",
                14,
                "start",
                MUTED,
            ),
        ]
    )
    write(out / "starts.svg", doc)


def exits(out, folder):
    runs = {r["slot"]: r for r in read(folder / "timeline.json")}
    doc = start(
        "两层退出状态不一致，R0-08 保留安全停止",
        "以 launch 记录中断的时刻为零点  ·  单位为毫秒  ·  两次都只有一条 HOLD，请求已确认，没有晚到采用",
    )

    def xp(t):
        return 242 + 2.48 * t

    for k in [0, 50, 100, 150, 200, 250]:
        doc.extend(
            [line(xp(k), 113, xp(k), 346), text(xp(k), 101, "+" + str(k), 13, "middle", MUTED)]
        )
    for i, slot in enumerate(("R0-06", "R0-08")):
        r = runs[slot]
        t = r["receipt_signals"][0]
        y = 151 + i * 117
        doc.extend(
            [
                text(34, y + 5, slot + "  " + r["run"][-8:], 16, "start", INK, True),
                text(34, y + 26, "轨迹节点", 14, "start", MUTED),
                text(34, y + 62, "上层两个退出码均为 0", 14, "start", MUTED),
            ]
        )
        manager = r["processes"]["ee_trajectory_node"]
        a, b = [1000 * (s - t) for s in (manager["signal"][0], manager["finished"])]
        color = TEAL if manager["exit"] == 0 else ORANGE
        doc.extend(
            [
                line(xp(a), y, xp(b), y, color, 4),
                dot(xp(a), y, color),
                dot(xp(b), y, color),
                text(
                    xp(b) + 9, y + 5, f"{b:.1f}  退出码 {manager['exit']}", 14, "start", color, True
                ),
                text(xp(a) + 4, y - 11, "收到 SIGINT", 13, "start", MUTED),
            ]
        )
        x1, x2 = [xp((v[0] - t) * 1000) for v in r["wrapper_exits"]]
        doc.extend(
            [line(x1, y + 55, x2, y + 55, BLUE, 2), dot(x1, y + 55, BLUE), dot(x2, y + 55, BLUE)]
        )
    doc.extend(
        [
            rect(30, 365, 940, 47, "#FCF0EA"),
            text(
                52,
                394,
                "R0-08 轨迹节点在 take_message 抛出异常。父进程返回 0，不能证明所有子节点正常结束。",
                16,
                "start",
                ORANGE,
                True,
            ),
        ]
    )
    write(out / "exit.svg", doc)


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    require(not args.folder.exists(), "choose an empty destination")
    args.folder.mkdir(parents=True)
    folders = {k: source(k) for k in ("A0", "H01", "X0audit", "W2geometry", "W2bounds")}
    trajectory(args.folder, folders["H01"])
    dwell(args.folder, folders["H01"])
    starts(args.folder, folders)
    exits(args.folder, folders["X0audit"])


if __name__ == "__main__":
    main()
