"""Plot only the six planned confirmation slots, including incomparable pairs."""

import sys

import matplotlib.pyplot as plt
import numpy as np
from home_history import ROOT
from home_summary import cohort, rows
from matplotlib.lines import Line2D

from rua.evaluation.record import run_dir

TEAL = "#007667"
RUST = "#c2532c"
BLUE = "#2c5b96"
INK = "#17384f"


def make(out, nominal):
    items = [(p, q) for _, p, _, q in cohort() if q["stage"] == "confirm"]
    plt.rcParams.update(
        {
            "font.size": 10,
            "font.family": "DejaVu Sans",
            "axes.titleweight": "bold",
            "axes.titlelocation": "left",
            "axes.titlepad": 11,
            "axes.titlesize": 12,
            "text.color": INK,
            "axes.labelcolor": INK,
            "axes.edgecolor": "#aec2cd",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "axes.axisbelow": True,
            "grid.color": "#dce5eb",
            "grid.linewidth": 0.65,
            "xtick.color": INK,
            "ytick.color": INK,
        }
    )
    fig, axs = plt.subplots(2, 2, figsize=(13.8, 8.7))
    fig.subplots_adjust(top=0.84, bottom=0.10, hspace=0.43, wspace=0.22, left=0.076, right=0.965)
    fig.text(
        0.045,
        0.943,
        "SYS0-R2   /   HOME to WBC     •     Unloaded cold starts",
        fontsize=19,
        weight="bold",
    )
    fig.text(
        0.045,
        0.901,
        "Physics at 2 ms intervals. Dots mark the first applied WBC control. P2 exceeded the pre-switch position limit and is shown for context.",
        color="#486373",
    )
    fig.legend(
        handles=[
            Line2D([], [], color=c, lw=3, label=n)
            for c, n in [(RUST, "A   Encoder"), (TEAL, "B   HOME")]
        ],
        loc="upper right",
        bbox_to_anchor=(0.97, 0.96),
        ncol=2,
        frameon=False,
    )
    for p, q in items:
        color = TEAL if q["arm"] == "B" else RUST
        data = rows(p / "integration.csv")
        t, z, tau = np.array([[float(y[k]) for k in ("ms", "z", "J4_force")] for y in data]).T
        j = np.argmin(abs(t - q["gap_ms"]))
        for ax, y, lim in [(axs[0, 0], tau, 140), (axs[0, 1], z, 140), (axs[1, 0], z, 500)]:
            ax.plot(t, y, lw=1.6, color=color, alpha=0.79)
            ax.scatter(t[j], y[j], s=25, c=color, zorder=4, edgecolor="white", lw=0.45)
            ax.set(xlim=(-3, lim), xlabel="From mode switch (simulation ms)")
    for ax, desc, label in zip(
        axs.flat,
        [
            "01   J4 support and command adoption",
            "02   Initial TCP descent",
            "03   Full transient",
            "04   Absolute TCP error, final second of B",
        ],
        [
            "J4 actuator effort (N m)",
            "Z from last HOME (mm)",
            "Z from last HOME (mm)",
            "3D RMS (mm)",
        ],
        strict=True,
    ):
        ax.set(title=desc, ylabel=label)
    axs[0, 0].set_ylim(-0.15, 2.75)
    axs[0, 1].set_ylim(-14, 2)
    ax = axs[1, 1]
    for n in (1, 2, 3):
        pair = sorted([q for p, q in items if q["pair"] == n], key=lambda q: q["arm"])
        if len(pair) != 2:
            continue
        y = [q["rms"] for q in pair]
        ax.plot([n - 0.24, n + 0.24], y, color="#8a99a7", lw=1.4, ls="--" if n == 2 else "-")
        for k, c in enumerate((RUST, TEAL)):
            pos = n - 0.24 + k * 0.48
            ax.scatter(pos, y[k], s=50, c=c, zorder=4)
            ax.annotate(
                f"{y[k]:.2f}", (pos, y[k]), xytext=(0, 8), textcoords="offset points", ha="center"
            )
    ax.set_xticks([1, 2, 3], ["P1   AB", "P2   BA *", "P3   AB"])
    ax.margins(0.16, 0.2)
    fig.savefig(out / "pairs.png", dpi=160)
    plt.close(fig)
    fig, axs = plt.subplots(2, 3, figsize=(14, 7.9), sharex=True, sharey=True)
    fig.subplots_adjust(top=0.82, bottom=0.1, hspace=0.27, wspace=0.12, left=0.067, right=0.975)
    fig.text(
        0.045,
        0.934,
        "Where does the selected plan leave the fixed world target?",
        fontsize=18,
        weight="bold",
    )
    keys = ["source_z", "nom_z", "ahead_z", "actual_z"]
    for _p, q in items:
        ax = axs[int(q["arm"] == "B"), q["pair"] - 1]
        cells = [z for z in rows(nominal / (q["run"] + ".csv")) if -1 < float(z["ms"]) < 550]
        for k, col, name in zip(
            keys,
            ["#718494", BLUE, RUST, TEAL],
            [
                "Source state",
                "Nominal at observation",
                "Prediction +150 ms",
                "Physics at observation",
            ],
            strict=True,
        ):
            ax.plot(
                [float(z["ms"]) for z in cells],
                [float(z[k] or "nan") for z in cells],
                color=col,
                label=name,
                lw=1.65,
                ls="--" if k == "source_z" else "-",
            )
        ax.axvline(q["wall_gap_ms"], color="#66737b", ls=":", lw=1)
        ax.set(title=f"P{q['pair']}   /   {q['arm']}     {q['run'][-8:]}", xlim=(0, 550))
    for ax in axs[:, 0]:
        ax.set_ylabel("Z minus target (mm)")
    for ax in axs[1]:
        ax.set_xlabel("Observation time from switch (ms)")
    fig.legend(
        *axs[0, 0].get_legend_handles_labels(),
        loc="upper left",
        bbox_to_anchor=(0.04, 0.91),
        ncol=4,
        frameon=False,
    )
    fig.savefig(out / "policy.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    out = run_dir(ROOT, "plots")
    print(out, flush=True)
    make(out, ROOT / "nominal" / sys.argv[1])
