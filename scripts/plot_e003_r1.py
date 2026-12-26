"""Rebuild the aggregate E003-R1 plots from local files. Never publish raw rows."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

from rua.evaluation.r1 import ROOT, read_trial
from rua.studio.native import SCENE, NativeModel

NAVY = "#122c45"
C = ["#7357b8", "#da8032", "#009e86", NAVY]
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "text.color": NAVY,
        "axes.labelcolor": NAVY,
        "axes.edgecolor": "#c7d3df",
        "xtick.color": NAVY,
        "ytick.color": NAVY,
        "axes.spines.top": False,
        "axes.spines.right": False,
    }
)


def binned(t, y, width=0.04):
    i = np.floor(np.asarray(t) / width)
    groups = np.unique(i)
    return (groups + 0.5) * width, np.array([np.mean(y[i == j], axis=0) for j in groups])


def references(model, out):
    fig, axes = plt.subplots(3, 2, figsize=(12, 7.5), sharex=True)
    for col, ident in enumerate(["f1c29700", "6235fcd4"]):
        folder = next((ROOT / "outputs/E003").glob("*" + ident))
        rec, fs = read_trial(folder, model)
        m = rec["motion"][0]
        view = [f for f in fs if m["send"] - 0.5 <= f["wall"] < m["send"] + 3.88]
        ref = np.array(m["prior_endpoint"][:3])
        for row in range(3):
            ax = axes[row, col]
            ax.axvspan(0, 2.5, color="#eef4f8", lw=0)
            ax.axvline(0, color="#a0b2c2", lw=0.9)
            ax.grid(axis="y", color="#dbe4eb", lw=0.65)
            for i, key in enumerate(["command", "planning", "desired_pose", "ee"]):
                points = [
                    (f["controller_time"] - m["epoch"], 1000 * (f[key][row] - ref[row]))
                    for f in view
                    if f.get(key) is not None
                    and (key != "command" or f["controller_time"] >= m["epoch"])
                ]
                t, y = np.asarray(points).T
                x, y = binned(t, y, 0.02)
                ax.plot(
                    x,
                    y,
                    color=C[i],
                    ls=["-", "--", ":", "-"][i],
                    lw=[4, 2.7, 2.1, 1.8][i],
                    alpha=[0.55, 1, 1, 1][i],
                    zorder=3 + i,
                )
            ax.set_xlim(-0.51, 3.78)
            if col == 0:
                ax.set_ylabel("TCP  " + "XYZ"[row] + "  /  mm")
            if row == 2:
                ax.set_xlabel("Controller time from binding  /  s")
            if row == 0:
                ax.set_title(
                    ["C    World Z +10 mm", "G    Mount X +10 mm  ·  fixed world EE"][col],
                    loc="left",
                    weight="bold",
                    pad=9,
                )
    fig.subplots_adjust(top=0.80, bottom=0.13, hspace=0.24, wspace=0.18, left=0.09, right=0.97)
    fig.text(
        0.065, 0.94, "E003   /   Reference delivery and actual TCP", fontsize=19, weight="bold"
    )
    lines = [Line2D([0], [0], color=C[k], lw=2.6, ls=["-", "--", ":", "-"][k]) for k in range(4)]
    fig.legend(
        lines,
        ["Submitted path", "Planner", "Solver payload", "Native FK"],
        loc="upper left",
        bbox_to_anchor=(0.057, 0.915),
        frameon=False,
        ncol=4,
    )
    fig.text(0.73, 0.873, "MRT selection ID   /   unobserved", fontsize=10)
    fig.text(
        0.066,
        0.035,
        "20 ms means relative to the previous reference endpoint. Shading marks the 2.5 s request. Overlapping curves can coincide.",
        fontsize=9,
    )
    fig.savefig(out / "E003_R1_references.png", dpi=145)
    plt.close(fig)


def holds(records, out):
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(12, 5.85), gridspec_kw={"width_ratios": [1.06, 1]})
    fig.subplots_adjust(left=0.17, top=0.76, bottom=0.20, right=0.96, wspace=0.26)
    labels = [
        "Smoke",
        "HOME 1",
        "HOME 2 + Live",
        "Reverse cancel",
        "Base done",
        "H0  ·  mean",
        "E2  ·  mean",
    ]
    order = ["cc2072da", "d5719114", "d434a3b3", "f1c29700", "6235fcd4", "H0", "E2"]
    groups = [
        [
            r["hold"]["from_ack"]
            for r in records
            if r["run"].endswith(name) or r.get("condition") == name
        ]
        for name in order
    ]
    y = np.arange(len(groups))
    vals = np.array([np.mean([a["components_mm"] for a in g], axis=0)[:, 2] for g in groups])
    left = np.zeros(len(groups))
    for i in range(3):
        ax.barh(
            y + (i - 1) * 0.2,
            vals[:, i],
            color=[C[1], C[2], C[0]][i],
            height=0.19,
            label=["Mount translation", "Mount rotation", "Relative arm"][i],
        )
        left += vals[:, i]
    ax.scatter(left, y, marker="D", color=NAVY, s=22, zorder=4, label="Net Z")
    for i, g in enumerate(groups):
        net = [a["net_mm"] for a in g]
        bx.plot([0, np.mean(net)], [i, i], color="#c9dce7", lw=8, solid_capstyle="round")
        bx.scatter(net, [i] * len(net), color=NAVY, s=23, zorder=4)
        bx.text(np.mean(net) + 1.6, i, f"{np.mean(net):.1f}", va="center", fontsize=10)
    for a in (ax, bx):
        a.set_ylim(6.7, -0.65)
        a.axhline(4.5, ls="--", lw=0.9, color="#b3c0c7")
        a.grid(axis="x", lw=0.6, color="#dbe4eb")
        a.set_axisbelow(True)
        a.set_yticks(y, labels=labels if a is ax else [""] * len(y))
    ax.axvline(0, color="#a0b2c2", lw=0.9)
    ax.set_xlim(-65, 12)
    bx.set_xlim(0, 72)
    ax.set_xlabel("World Z contribution  /  mm")
    bx.set_xlabel("Net 3D TCP displacement  /  mm")
    fig.text(0.055, 0.921, "E003   /   What moves after HOLD?", fontsize=18, weight="bold")
    fig.legend(loc="upper left", bbox_to_anchor=(0.05, 0.89), frameon=False, ncol=4)
    fig.text(
        0.05,
        0.055,
        "World Z terms add as vectors. Right panel shows individual runs and group means. Above line: historical runs. Below: R1 confirmations.",
        fontsize=9,
    )
    fig.savefig(out / "E003_R1_hold.png", dpi=145)
    plt.close(fig)


def confirmations(out):
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.7), sharey=True)
    panels = [
        ("M0", "Zero increment", 0),
        ("C2", "Upward request", 10),
        ("E2", "Downward request", -10),
    ]
    for ax, (name, title, step) in zip(axes, panels, strict=True):
        until = 1 if name == "E2" else 3.5
        t = np.linspace(0, until, 151)
        u = np.minimum(1, t / 2.5)
        ax.plot(
            t,
            step * u**3 * (10 - 15 * u + 6 * u * u),
            lw=2.4,
            ls="--",
            color=NAVY,
            label="Requested",
        )
        for folder in sorted((ROOT / "outputs/E003-R1/runs").glob("*")):
            r = json.loads((folder / "metrics.json").read_text())
            if (
                r.get("condition") != name
                or not r.get("block", "").startswith("confirm")
                or not r.get("ready")
            ):
                continue
            m = r["motion"][0]
            rows = [json.loads(s) for s in (folder / "frames.jsonl").read_text().splitlines()]
            z0 = m["windows"][0]["first"][2]
            pts = [
                (f["controller_time"] - m["epoch"], 1000 * (f["ee"][2] - z0))
                for f in rows
                if f["skill"] == "R1_motion"
                and f["wall"] >= m["solver"]
                and f["controller_time"] - m["epoch"] <= until
            ]
            i = int(r["block"][-1])
            x, y = np.array(pts).T
            x, y = binned(x, y, 0.025)
            ax.plot(x, y, lw=1.9, color=C[i - 1], label="Block " + str(i))
        ax.set_title(f"{name}    {title}", loc="left", weight="bold", pad=10)
        ax.grid(axis="y", color="#dbe4eb", lw=0.65)
        ax.set_xlabel("Controller time  /  s")
        ax.set_xlim(0, until)
        ax.set_ylim(-13, 23)
        if name == "E2":
            ax.axvline(1, lw=2, color=C[1])
    axes[0].set_ylabel("World Z from bound start  /  mm")
    fig.subplots_adjust(top=0.73, bottom=0.23, wspace=0.12, left=0.075, right=0.97)
    fig.text(0.055, 0.9, "E003-R1   /   Measured-anchor trials", fontsize=18, weight="bold")
    fig.legend(
        *axes[1].get_legend_handles_labels(),
        loc="upper right",
        bbox_to_anchor=(0.98, 0.98),
        frameon=False,
        ncol=4,
    )
    fig.text(
        0.055,
        0.05,
        "25 ms means of recorded FK after first solver match. M0 block 2 excluded after HOLD timeout. E2 ends at cancellation, 1 s into the 2.5 s ramp.",
        fontsize=9,
    )
    fig.savefig(out / "E003_R1_confirmations.png", dpi=145)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("workspace", type=Path)
    p.add_argument("offline", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    a.out.mkdir(exist_ok=True, parents=True)
    references(NativeModel(a.workspace / SCENE), a.out)
    records = [json.loads(f.read_text()) for f in sorted(a.offline.glob("20*.json"))]
    for path in sorted((ROOT / "outputs/E003-R1/runs").glob("*/metrics.json")):
        r = json.loads(path.read_text())
        if r.get("block", "").startswith("confirm") and r.get("ready"):
            records.append(r)
    holds(records, a.out)
    confirmations(a.out)


if __name__ == "__main__":
    main()
