"""Plot only reduced local diagnostics, with explicit denominators and phase labels."""

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


def read(f):
    return json.loads(f.read_text())


def save(fig, name):
    fig.savefig(out / (name + ".png"), dpi=160, bbox_inches="tight")
    plt.close(fig)


def title(ax, text):
    ax.set_title(text, loc="left", pad=12, fontweight="bold")
    ax.grid(True, alpha=0.15)
    ax.spines[["right", "top"]].set_visible(False)


parser = argparse.ArgumentParser()
parser.add_argument("analysis", type=Path)
parser.add_argument("offline", type=Path)
parser.add_argument("out", type=Path)
a = parser.parse_args()
out = a.out
out.mkdir(exist_ok=False, parents=True)
data = [read(f) for f in a.analysis.glob("????????.json") if f.stem != "metadata"]
rows = sorted(
    [r for r in data if r["record"]["phase"] == "confirm"], key=lambda x: x["record"]["slot"]
)
colors = ["#006d77", "#bc452d", "#3057aa"]
fig, axes = plt.subplots(1, 2, figsize=(11, 4), layout="constrained")
ax = axes[0]
title(ax, "A   Lost HOLD   /   legacy  fa8d7a2a")
events = next(r for r in rows if r["record"]["id"] == "fa8d7a2a")["events"]
for i, event in enumerate(events[:6]):
    ax.scatter(event["us"], 5 - i, s=58, color=colors[1 if i > 3 else 0])
    ax.text(event["us"] + 9, 5 - i, f"{event['us']:.3f}", va="center")
ax.set_yticks(range(6), [r["label"] for r in events[:6]][::-1])
ax.set(
    xlabel="µs from request    /    next read = 0 at +5348.69 µs",
    xlim=(-15, 515),
    ylim=(-0.55, 5.5),
)
ax = axes[1]
title(ax, "B   Static HOLD   /   independent cold starts")
for j, key in enumerate(["fixed", "legacy"]):
    series = [x["record"] for x in rows if x["record"]["variant"] == key and "windows" in x]
    ax.scatter(
        [x["slot"] for x in series], [x["ack_ms"] for x in series], s=60, color=colors[j], label=key
    )
ax.axvline(6, color=colors[1], ls=":")
ax.text(6.15, 4.9, "2 s timeout", color=colors[1])
ax.set(
    ylabel="ACK latency (ms)",
    xlabel="Frozen slot    /    7 and 10 withheld",
    xticks=range(1, 11),
    ylim=(0, max(6, max(x["record"].get("ack_ms", 0) for x in rows) + 1)),
)
ax.legend(loc="lower left", frameon=False)
save(fig, "r3_command")

zero = [read(a.offline / (k + ".json"))["zero"] for k in ["df2b2b44", "c2e2adff", "fcd8496f"]]
fig, axes = plt.subplots(1, 2, figsize=(11, 4), layout="constrained")
for ax, k, unit in zip(
    axes, ["mm", "deg"], ["Position (mm)", "Orientation (degrees)"], strict=True
):
    title(ax, "Offline planner   /   " + unit)
    labels = ["RR", "MR", "RM", "MM"]
    for i, name in enumerate(["at_switch", "first_step"]):
        points = np.array([[v["simulated"][m][name][k] for m in labels] for v in zero])
        bars = ax.bar(
            np.arange(4) + (i - 0.5) * 0.38,
            points.mean(axis=0),
            width=0.36,
            color=colors[i],
            label=["R to first point", "First 50 ms"][i],
        )
        ax.bar_label(bars, fmt="%.2f", padding=3)
    ax.set_xticks(range(4), labels)
    ax.set_ylim(0, 42 if k == "mm" else 11)
    if k == "mm":
        ax.axhline(10, color="#444", ls=":", label="10 mm budget")
    ax.legend(ncol=3, loc="upper center", fontsize=8, frameon=False)
    ax.set_xlabel("Mean over three M0 starts    /    no online trajectory")
save(fig, "r3_matrix")
fig, axes = plt.subplots(1, 2, figsize=(11, 4), layout="constrained")
for ax, col, label in zip(
    axes, [1, 2], ["World Z displacement (mm)", "Distance to WBC proxy (mm)"], strict=True
):
    title(ax, label)
    for i, key in enumerate(["W1", "W0"]):
        for j, row in enumerate(
            [x for x in rows if x["record"]["variant"] == "fixed" and "windows" in x]
        ):
            s = np.array(row["windows"][key]["series"])
            ax.plot(
                s[:, 0],
                s[:, col],
                lw=1.35,
                color=colors[i],
                alpha=0.75,
                label=(["W1   WBC", "W0   HOLD"][i] if j == 0 else None),
            )
    ax.legend(frameon=False)
    ax.set_xlabel("Seconds since phase entry    /    same boot, different phases")
save(fig, "r3_wait")
