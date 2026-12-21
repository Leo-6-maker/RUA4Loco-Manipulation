"""Contrast archived EE observations with offline reference deviations. No renderer or simulation."""

import json
import math
import sys
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
from r4_custody import IDS, OUT, R2, need, read, sha
from summarize_e003_r4 import index

from rua.evaluation.record import run_dir, write_json
from rua.evaluation.rr import delta

NAVY = "#132b44"
RED = "#c74a24"
GREY = "#72859a"
GREEN = "#006e67"
FAINT = "#a8d9cf"


def readings(d, key):
    x = read(d / key / "snapshot.json")
    r = x["r"]
    run = R2 / x["run"]
    need(sha(run / "ros.jsonl") == read(run / "hashes.json")["ros.jsonl"], "EE archive")
    ev = [json.loads(s) for s in (run / "ros.jsonl").read_text().splitlines()]
    h = [
        (v[0] - x["t0"], delta(r, v[1]))
        for t, k, v in ev
        if k == "ee" and x["t0"] - 0.05 <= v[0] <= x["t0"] + 2.5
    ]

    def profile(arm):
        wins = read(d / key / (arm + ".json"))["windows"]
        profile = [(-0.05, delta(r, r)), (0, delta(r, r))]
        for i, w in enumerate(wins):
            cap = wins[i + 1]["t"][0] if i + 1 < len(wins) else x["t0"] + 2.5
            for t, p in zip(w["t"], w["p"], strict=True):
                if t < cap:
                    profile.append((t - x["t0"], delta(r, p)))
        profile.append((2.5, delta(r, wins[-1]["p"][-1])))
        return profile

    return h, profile("RR-stock"), profile("RR-keep")


def figure(data, zoom, file):
    fig, axs = plt.subplots(2, 3, figsize=(13.6, 6.7), sharey="row", sharex=True)
    fig.subplots_adjust(left=0.075, right=0.975, bottom=0.16, top=0.733, wspace=0.10, hspace=0.12)
    title = "前 50 ms 的首段偏移" if zoom else "2.5 s 验证窗内的参考偏差"
    fig.text(0.04, 0.925, "E003-R4   /   " + title, fontsize=20, color=NAVY)
    fig.text(
        0.04,
        0.873,
        "历史测量来自原 M0，离线曲线表示相对 N 的规划参考差。三列分别配对，时间原点为首次绑定。",
        fontsize=11,
        color=NAVY,
    )
    legend = [
        Line2D(
            [],
            [],
            color=GREY,
            marker=".",
            linestyle="none",
            markersize=9,
            label="历史 M0  ·  EE 实测相对 R",
        ),
        Line2D([], [], color=RED, lw=2.4, label="RR-stock  ·  离线"),
        Line2D([], [], color=GREEN, lw=2, linestyle="--", label="RR-keep  ·  离线"),
        Line2D([], [], color=FAINT, lw=6, label="N  ·  单点保持假设"),
    ]
    fig.legend(
        handles=legend,
        loc="upper left",
        bbox_to_anchor=(0.034, 0.86),
        ncol=4,
        frameon=False,
        fontsize=10,
    )
    for col, (key, (hist, stock, keep)) in enumerate(data.items()):
        axs[0, col].set_title(key, pad=8, color=NAVY, fontsize=12)
        for row, (field, unit, ymax) in enumerate(
            [("m", 1000, 41 if zoom else 50), ("rad", 180 / math.pi, 15 if zoom else 18)]
        ):
            ax = axs[row, col]
            scale = 1000 if zoom else 1
            upper = 0.105 if zoom else 2.5
            ax.axvspan(0, upper * scale, color="#eef6f8", zorder=0)
            ax.axvline(0, color="#768a9e", lw=0.9, ls=":")
            if zoom:
                ax.axvline(50, color="#768a9e", lw=0.9, ls=":")
            else:
                ax.axvline(2.5, color="#768a9e", lw=0.9, ls=":")
            ax.plot(
                [-0.05 * scale, upper * scale], [0, 0], color=FAINT, lw=6, solid_capstyle="butt"
            )
            for series, color, style in [(hist, GREY, "."), (stock, RED, "-"), (keep, GREEN, "--")]:
                ax.plot(
                    [t * scale for t, v in series],
                    [v[field] * unit for t, v in series],
                    style,
                    color=color,
                    ms=4 if zoom else 2.3,
                    lw=2 if color == RED else 1.6,
                    alpha=0.85 if color == GREY else 1,
                    zorder=4,
                )
            value = stock[2][1][field] * unit
            ax.scatter([0], [value], s=45, color=RED, edgecolor="white", zorder=5)
            if zoom:
                ax.scatter(
                    [50], [stock[3][1][field] * unit], s=45, color=RED, edgecolor="white", zorder=5
                )
                ax.text(
                    12,
                    value * 0.76,
                    f"{value:.3f}",
                    color=RED,
                    fontsize=11,
                    bbox=dict(facecolor="white", alpha=0.9, edgecolor="none", pad=1),
                )
            else:
                ax.text(0.38, ymax * 0.36, "RR-keep = N  (位姿)", color=GREEN, fontsize=11)
            ax.set_ylim(-ymax * 0.09, ymax)
            ax.set_xlim((-0.05 * scale, upper * scale) if zoom else (-0.075, 2.57))
            ax.set_xticks([-50, 0, 50, 100] if zoom else [0, 0.5, 1, 1.5, 2, 2.5])
            ax.grid(axis="y", color="#cedce5", lw=0.55, zorder=1)
            ax.spines[:].set_visible(False)
            ax.tick_params(length=0, pad=5, labelsize=9, colors=NAVY)
            if col == 0:
                ax.set_ylabel("位置差  (mm)" if not row else "旋转差  (°)", labelpad=10, color=NAVY)
    fig.text(0.525, 0.083, "相对绑定时刻  " + ("(ms)" if zoom else "(s)"), ha="center", color=NAVY)
    foot = (
        "红点标出首点和第二点。竖直线段为参考跳变，不能用于计算有限速度。"
        if zoom
        else "浅色区间为重发后比较范围。RR 在 2.5 s 到期，N 无新增截止时间。零偏差不代表实测 TCP 已到达参考。"
    )
    fig.text(0.04, 0.026, foot, fontsize=10, color="#456179")
    fig.savefig(file, dpi=155, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    src = OUT / "analysis" / sys.argv[1]
    meta = read(src / "E003_R4.json")
    d = OUT / "paired" / meta["paired"]
    need(index(d) == meta["file_sha256"], "unsealed bundle")
    out = run_dir(OUT, "figures")
    print(out)
    font = Path("/mnt/c/Windows/Fonts/msyh.ttc")
    font_manager.fontManager.addfont(str(font))
    mpl.rcParams.update(
        {
            "font.family": font_manager.FontProperties(fname=font).get_name(),
            "axes.unicode_minus": False,
        }
    )
    data = {key: readings(d, key) for key in IDS}
    for tag in ["seam", "window"]:
        figure(data, tag == "seam", out / f"r4_{tag}.png")
    write_json(
        out / "meta.json",
        dict(
            summary=sha(src / "E003_R4.json"),
            plot=sha(Path(__file__)),
            matplotlib=mpl.__version__,
            font=sha(font),
        ),
    )
