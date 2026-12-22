"""Render only recorded signals. No interpolation across invalid samples."""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from grasp_results import AUDIT, FORCES
from home_summary import rows

OUT = Path(sys.argv[1])
OUT.mkdir(exist_ok=True, parents=True)
DARK = "#172F47"
TEAL = "#00796F"
RED = "#BA4D2E"
BLUE = "#426DB3"
plt.rcParams.update(
    {
        "axes.spines.right": False,
        "axes.spines.top": False,
        "axes.spines.left": False,
        "axes.spines.bottom": False,
        "axes.labelcolor": DARK,
        "text.color": DARK,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "font.size": 10,
        "xtick.color": DARK,
        "ytick.color": DARK,
        "grid.color": "#DCE4E8",
        "grid.linewidth": 0.65,
        "axes.axisbelow": True,
    }
)


def values(data, key):
    return np.asarray([float(r[key]) for r in data])


def save(fig, name, title, subtitle):
    fig.text(0.08, 0.96, title, fontsize=17, fontweight="bold", va="top")
    fig.text(0.08, 0.905, subtitle, fontsize=10, va="top")
    for ax in fig.axes:
        ax.grid(axis="y")
        ax.tick_params(length=0, pad=6)
    fig.tight_layout(rect=(0.02, 0.02, 0.98, 0.86), h_pad=1.8, w_pad=2)
    fig.savefig(OUT / (name + ".png"), dpi=155)
    plt.close(fig)


fig, axes = plt.subplots(2, 2, figsize=(11.5, 6.8))
for j, (run, label) in enumerate([("d05d4d47", "A  /  1×"), ("1f422e42", "Pilot  /  2×")]):
    data = rows(next(AUDIT.glob("*" + run + "_aligned.csv")))
    t = values(data, "ms") / 1000
    mask = np.array([r["coverage"] == "True" for r in data])
    for i, (k, unit, ylim) in enumerate(
        [("z", "Z error (mm)", (-17, 53)), ("deg", "Orientation error (deg)", (0, 13))]
    ):
        ax = axes[i, j]
        for key, name, col in [("NR", "Selected nominal", BLUE), ("MR", "Measured TCP", TEAL)]:
            y = values(data, key + "_" + k)
            ax.plot(t, np.where(mask, y, np.nan), color=col, label=name, lw=1.6)
        if not i:
            ax.axhline(0, color=DARK, lw=0.7)
            ax.set_title(label + "    " + run)
            ax.legend(frameon=False, ncols=2, loc="lower right", fontsize=9)
        else:
            ax.set_xlabel("Seconds from WBC takeover")
        ax.set_ylabel(unit)
        ax.set_ylim(*ylim)
        ax.set_xlim(0, 5.6)
        ax.axvspan(0, 0.5, color=RED, alpha=0.085)
save(
    fig,
    "tracking",
    "Native H0    /    Stationary reference",
    "Same-time observations relative to the old target. Shading marks the first 500 ms. No reach was sent.",
)

fig, axes = plt.subplots(3, 1, figsize=(10.5, 7.4), sharex=True)
for i, (case, col) in enumerate([("center", TEAL), ("offset", BLUE)]):
    data = rows(FORCES / (case + ".csv"))
    t = values(data, "t")
    name = "Centred" if not i else "+4 mm lateral"
    axes[0].plot(
        t, np.minimum(values(data, "left"), values(data, "right")), color=col, label=name, lw=1.5
    )
    axes[1].plot(t, values(data, "table"), color=col, lw=1.5)
    z = values(data, "z")
    axes[2].plot(t, (z - z[649]) * 1000, color=col, lw=1.5)
for ax, label in zip(
    axes, ["Weaker pad (N)", "Table reaction (N)", "Block height change (mm)"], strict=True
):
    ax.set_ylabel(label)
    ax.set_xlim(0, 3.9)
    ax.axvspan(1.3, 2.6, color=DARK, alpha=0.05)
    ax.axvspan(2.4, 2.6, color=TEAL, alpha=0.1)
axes[0].axhline(0.31, color=RED, linestyle="--", lw=1)
axes[0].legend(frameon=False, loc="upper left")
axes[1].axhline(0.4905, color=RED, linestyle="--", lw=1)
axes[2].set_xlabel(
    "Simulation seconds    /    open  0–1.3      close  1.3–2.6      release  2.6–3.9"
)
save(
    fig,
    "fixture",
    "Detached fingers    /    Supported 50 g coupon",
    "Dashed lines mark 0.31 N and body weight. Height is relative to the end of OPEN. No lift command.",
)
