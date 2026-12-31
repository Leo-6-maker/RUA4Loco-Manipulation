"""Rebuild the public H2 release contact map and the paired proxy counts."""

from __future__ import annotations

import argparse
import html
import math
from pathlib import Path

from .audit_io import check, parse, read_csv, table
from .support import bottom, height_estimate


def confusion(rows):
    for v in rows:
        p, q = parse(v["image_xyz_m"]), parse(v["image_wxyz"])
        check(
            int(v["height_B"]) == height_estimate(p)
            and math.isclose(float(v["estimated_bottom_mm"]), bottom(p[2], q), abs_tol=1e-9),
            "geometry disagreement",
        )
    out = []
    for split, sub in [
        ("placement", rows),
        ("release", [v for v in rows if v["decision"].startswith("release")]),
        ("H2", [v for v in rows if v["selector"] != "NA"]),
        ("WAIT", [v for v in rows if v["selector"] == "WAIT"]),
    ]:
        for key in (
            "height_B",
            "without_noise_B",
            "estimated_bottom_mm",
            "source_bottom_mm",
            "aligned_source_bottom_mm",
        ):
            for label in ("source_B", "decision_B"):
                counts = dict(TP=0, FP=0, FN=0, TN=0)
                for r in sub:
                    predicted = r[key] == "1" if key.endswith("_B") else float(r[key]) <= 0
                    truth = r[label] == "1"
                    counts[("T" if predicted == truth else "F") + ("P" if predicted else "N")] += 1
                out.append(dict(sample=split, n=len(sub), estimate=key, label=label, **counts))
    return out


def chart(directory):
    episodes = read_csv(directory / "release_support.csv")
    samples = read_csv(directory / "stable_sources.csv")
    rows = [v for v in episodes if v["h2_confirmed"] == "1"]
    check(len(rows) == 15 and len(samples) == 90, "source count")
    ink = "#163542"
    sub = "#4b646c"
    good = "#137869"
    bad = "#b84526"
    values = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="812" viewBox="0 0 1200 812" role="img" aria-labelledby="h2title h2desc">',
        '<title id="h2title">D2 稳定放手与物理接触</title>',
        '<desc id="h2desc">十五次按稳定条件沿用放手决定。七次末六个源拍均记录到桌面接触，七次均无，另外一次有四拍。所有源拍都记录到双垫接触。</desc>',
        '<g font-family="Segoe UI, Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
        '<rect width="1200" height="812" fill="#fff"/>',
    ]

    def label(x, y, s, size=16, color=ink, bold=False, anchor="start"):
        values.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{650 if bold else 400}" text-anchor="{anchor}">{html.escape(str(s))}</text>'
        )

    def mark(x, y, present):
        if present:
            values.append(
                f'<rect x="{x - 13}" y="{y - 11}" width="26" height="22" rx="4" fill="{good}"/>'
            )
            values.append(
                f'<path d="M{x - 6} {y}l4 4 8 -9" stroke="#fff" fill="none" stroke-width="2"/>'
            )
        else:
            values.append(
                f'<rect x="{x - 12}" y="{y - 10}" width="24" height="20" rx="4" fill="#fff2ea" stroke="{bad}"/>'
            )
            values.append(f'<path d="M{x - 5} {y}h10" stroke="{bad}" stroke-width="2"/>')

    label(30, 40, "H2 判定连续稳定后，物体接触桌面了吗？", 25, ink, True)
    label(
        30,
        74,
        "15 次放手决定  ·  全部通过六个不同视觉源的稳定条件  ·  下方逐拍显示原始 B 桌接触记录",
        16,
        sub,
    )
    mark(934, 36, True)
    label(957, 42, "有接触", 16, good, True)
    mark(1050, 36, False)
    label(1073, 42, "无接触", 16, bad, True)
    values.append('<rect x="24" y="96" width="1152" height="59" rx="6" fill="#edf4f2"/>')
    label(38, 132, "格号 · 臂", 16, ink, True)
    for col, title in [
        (186, "放手次序"),
        (281, "等待次数"),
        (507, "最后六个视觉源时刻的实际接触"),
        (721, "全段接触"),
        (854, "决定"),
        (936, "开爪"),
        (1018, "脱垫"),
        (1121, "无支撑"),
    ]:
        label(col, 119, title, 15, ink, True, "middle")
    for i in range(6):
        label(397 + i * 44, 144, str(-80 + i * 10), 14, sub, False, "middle")
    for col, title in [
        (186, "本任务内"),
        (281, "WAIT"),
        (721, "2 ms 帧数"),
        (854, "时刻 / s"),
        (936, "接收时"),
        (1018, "首次"),
        (1121, "脱垫后 / ms"),
    ]:
        label(col, 144, title, 13, sub, False, "middle")
    for j, e in enumerate(rows):
        k, t = e["order"], int(e["tick"])
        seq = [r for r in samples if r["order"] == k and r["attempt"] == e["attempt"]]
        check(
            [int(r["source_tick"]) for r in seq] == list(range(t - 8, t - 2))
            and all(int(r["pads_at_source"]) == 3 and r["b_est"] == "1" for r in seq)
            and sum(int(r["b_at_source"]) for r in seq) == int(e["n_last6_supported"]),
            "time alignment",
        )
        y = 176 + j * 35
        if j % 2:
            values.append(f'<rect x="24" y="{y - 17}" width="1152" height="35" fill="#f5f8f7"/>')
        label(38, y + 6, f"#{int(k):02d}  ·  {e['arm']}", 16, ink, True)
        label(186, y + 6, e["attempt"], 16, ink, False, "middle")
        label(281, y + 6, e["wait_actions"], 16, ink, False, "middle")
        for i, r in enumerate(seq):
            mark(397 + i * 44, y, r["b_at_source"] == "1")
        n = int(e["n_inclusive_2ms_supported"])
        label(
            721, y + 6, f"{n} / 26", 16, good if n == 26 else bad if n == 0 else sub, True, "middle"
        )
        label(854, y + 6, f"{t / 100:.2f}", 16, ink, False, "middle")
        mark(936, y, e["open_B"] == "1")
        mark(1018, y, e["detach_B"] == "1")
        dur = int(e["no_pad_no_support_after_detach_ms"])
        label(1121, y + 6, dur, 16, bad if dur else sub, bool(dur), "middle")
    values.append('<path d="M24 692H1176" stroke="#cdded9"/>')
    label(
        33,
        725,
        "7 次全段无桌面接触，7 次全段有接触，另 1 次断续接触。90 个源拍都记录到双垫接触。",
        18,
        ink,
        True,
    )
    label(
        33,
        758,
        "源拍时间相对放手决定，单位 ms。全段覆盖 −80 至 −30 ms，含两端共 26 帧。无支撑指脱垫后连续无垫且无桌面接触。",
        15,
        sub,
    )
    label(
        33,
        786,
        "接触位只说明几何接触，不能证明桌面已承重。第 7 格因可选动作受限而沿用 H1，未计入这 15 次。",
        15,
        sub,
    )
    return "\n".join(values + ["</g></svg>", ""])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence", type=Path)
    p.add_argument("directory", type=Path)
    a = p.parse_args()
    data = confusion(read_csv(a.evidence / "support_proxy.csv"))
    svg = chart(a.evidence)
    a.directory.mkdir(exist_ok=False)
    table(a.directory / "support_counts.csv", data)
    with (a.directory / "support.svg").open("x", encoding="utf-8", newline="") as f:
        f.write(svg)
