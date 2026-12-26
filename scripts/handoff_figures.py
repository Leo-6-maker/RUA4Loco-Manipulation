"""Make two post-run comparisons. No hardware, simulation or episode generation."""

import csv
import sys

import matplotlib.pyplot as plt
import numpy as np
from handoff_data import ROOT

from rua.evaluation.record import run_dir

TEAL = "#007967"
BLUE = "#275796"
RUST = "#bd4724"
INK = "#1b3349"
GRAY = "#647687"


def setup():
    plt.rcParams.update(
        {
            "font.size": 10,
            "text.color": INK,
            "axes.labelcolor": INK,
            "axes.titlecolor": INK,
            "axes.titlelocation": "left",
            "axes.titleweight": "bold",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.edgecolor": "#acbac6",
            "xtick.color": GRAY,
            "ytick.color": GRAY,
            "legend.frameon": False,
            "axes.grid": True,
            "axes.grid.axis": "y",
            "grid.alpha": 0.2,
            "axes.axisbelow": True,
            "lines.linewidth": 1.75,
        }
    )


def files(folder):
    return [np.load(p) for p in sorted(folder.glob("2*.npz"))]


def curves(old, new, out):
    fig, ax = plt.subplots(
        2, 2, figsize=(12, 6.2), layout="constrained", gridspec_kw={"width_ratios": [1.6, 1]}
    )
    fig.suptitle(
        "01    HOME to WBC   /   The stationary test starts after the transient",
        fontsize=15,
        fontweight="bold",
    )
    for z, color in zip(files(old) + files(new), [BLUE, "#c48b30", TEAL], strict=True):
        t = z["wall"] - z["sw"]
        p = z["p"]
        r = z["r"]
        b = z["b"] - z["sw"]
        label = z.zip.filename.split("_")[-1][:-4]
        anchor = p[np.searchsorted(t, b)]
        front = (t >= -0.2) & (t <= 0.85)
        wide = (t >= -0.2) & (t <= 5.7)
        test = (t >= b) & (t <= z["end"] - z["sw"])
        ax[0, 0].plot(t[wide], 1000 * np.linalg.norm(p[wide] - r, axis=1), label=label, color=color)
        ax[0, 1].plot(t[front], 1000 * (p[front, 2] - r[2]), color=color)
        ax[1, 0].plot(t[test] - b, 1000 * np.linalg.norm(p[test] - anchor, axis=1), color=color)
        if color == TEAL:
            ax[1, 1].step(
                t[front],
                [int(v).bit_count() for v in z["support"][front]],
                where="post",
                color=color,
            )
            ax[0, 0].axvspan(b, z["end"] - z["sw"], color=TEAL, alpha=0.09)
            ax[0, 0].text(b + 0.15, 47, "B window   /   177f88d6", color=TEAL)
            for a in ax[:, 1]:
                a.axvline(0, color=INK, ls=":", lw=1)
                a.axvline(float(z["bridge"] - z["sw"]), color=RUST, ls="--", lw=1)
    ax[0, 0].set(
        title="Absolute TCP distance to the fixed target",
        xlabel="Seconds from WBC entry",
        ylabel="3D error (mm)",
        ylim=(-1, 59),
    )
    ax[0, 0].legend(loc="lower right", ncol=3)
    ax[0, 1].set(
        title="Signed vertical error at takeover",
        xlabel="Seconds from WBC entry",
        ylabel="TCP Z minus target (mm)",
    )
    ax[1, 0].axhline(30, color=RUST, lw=1.25, ls="--")
    ax[1, 0].text(0.04, 27, "Original drift ceiling  30 mm", color=RUST)
    ax[1, 0].set(
        title="Drift relative to each first B sample",
        xlabel="Seconds from B entry",
        ylabel="3D drift (mm)",
        ylim=(-0.5, 33),
    )
    ax[1, 1].set(
        title="Foot contacts   /   177f88d6",
        xlabel="Seconds from WBC entry",
        ylabel="Feet touching floor",
        yticks=range(5),
        ylim=(-0.1, 4.5),
    )
    ax[1, 1].text(0.085, 0.36, "First bridge output", color=RUST, fontsize=9)
    fig.savefig(out / "handoff.png", dpi=160)
    plt.close(fig)


def stages(new, out):
    rows = list(csv.DictReader((new / "policy.csv").open()))

    def y(k):
        return np.array([float(v[k]) if int(v["covered"]) else np.nan for v in rows])

    a = np.load(new / "joint_trace.npz")
    fig, ax = plt.subplots(2, 2, figsize=(12, 6.5), layout="constrained")
    fig.suptitle(
        "02    Applied control and selected MRT state   /   177f88d6",
        fontsize=15,
        fontweight="bold",
    )
    t = a["t"] * 1000
    for b in ax[0]:
        b.set_xlim(-38, 160)
        b.axvspan(0, 77.627, color=RUST, alpha=0.09)
        b.axvline(68.249, lw=1, ls="--", color=GRAY)
        b.set_xlabel("Milliseconds from WBC entry")
    ax[0, 0].plot(t, a["cmd"][:, 3], label="Position target", color=BLUE, drawstyle="steps-post")
    ax[0, 0].plot(t, a["q"][:, 3], label="Measured angle", color=TEAL)
    ax[0, 0].set(
        title="J4 position  /  shaded interval has no valid target",
        ylabel="Angle (rad)",
        ylim=(-0.12, 0.055),
    )
    ax[0, 0].legend(loc="upper left", ncol=2)
    ax[0, 1].plot(t, a["bias"][:, 3], label="Bias", color=INK, lw=1.2, ls=":")
    ax[0, 1].step(t, a["tau"][:, 3], where="post", label="Demand", color=RUST)
    ax[0, 1].plot(t, a["force"][:, 3], label="Sampled force", color=TEAL, lw=1.3)
    ax[0, 1].set(
        title="J4 effort  /  dashed line marks first bridge output",
        ylabel="Torque (Nm)",
        ylim=(-0.1, 3.5),
    )
    ax[0, 1].legend(ncol=3, loc="upper left")
    t = y("ms")
    for v, label, col in [
        (y("nom_z"), "Nominal", BLUE),
        (y("nom_z") + y("mount_z"), "Measured mount", RUST),
        (y("measured_z"), "Actual TCP", TEAL),
    ]:
        ax[1, 0].plot(t, v, label=label, color=col)
    ax[1, 0].set(
        title="Same-time FK at the observation epoch",
        xlabel="Milliseconds from WBC entry",
        ylabel="Z error (mm)",
        xlim=(0, 680),
        ylim=(-17, 72),
    )
    ax[1, 0].legend(ncol=3, loc="upper left", fontsize=9)
    end = list(csv.DictReader((new / "decomposition.csv").open()))[-1]
    for j, k in enumerate(["nom_z", "mount_z", "joint_z", "site_z", "measured_z"]):
        value = float(end[k])
        col = [BLUE, RUST, RUST, GRAY, TEAL][j]
        ax[1, 1].bar(j, value, color=col, width=0.65)
        ax[1, 1].text(
            j,
            value + (0.9 if value >= 0 else -2.8),
            f"{value:+.2f}" if abs(value) > 0.005 else "0.00",
            ha="center",
        )
    ax[1, 1].set(
        xticks=range(5),
        xticklabels=["Nominal", "Mount", "Arm", "FK residual", "Total"],
        title="Mean signed terms in the final second of B",
        ylabel="Z contribution (mm)",
        ylim=(-8, 40),
    )
    ax[1, 1].axhline(0, color=INK, lw=0.8)
    fig.savefig(out / "layers.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    setup()
    out = run_dir(ROOT, "figures")
    print(out)
    old = ROOT / "offline" / sys.argv[1]
    new = ROOT / "layers" / sys.argv[2]
    curves(old, new, out)
    stages(new, out)
