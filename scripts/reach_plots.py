"""Separate measured stationary native history from the independent closed-loop double."""

import sys

import matplotlib.pyplot as plt
import numpy as np
from check_e005 import read
from reach_backend import ROOT

from rua.evaluation.record import run_dir

NAVY = "#172e50"
TEAL = "#00796b"
GOLD = "#b95b16"
RED = "#b53041"


def main(a, out):
    x = np.load(a / "d05d4d47_aligned.npz")
    t = x["ms"] / 1000
    fixture = read(a / "fixture1.json")
    s = fixture["samples"]
    tf = np.array([z["sim"] for z in s])
    m = np.array([z["tcp"][2] for z in s]) * 1000 - 300
    task = np.array([z["task"][2] for z in s]) * 1000 - 300
    fig, axes = plt.subplots(3, 2, figsize=(12.8, 8.4), sharex="col")
    fig.subplots_adjust(left=0.076, right=0.978, top=0.86, bottom=0.108, hspace=0.30, wspace=0.17)
    fig.text(
        0.076,
        0.953,
        "SYS0-R3   /   Two distinct sources of evidence",
        size=18,
        weight="bold",
        color=NAVY,
    )
    heads = ["R2 A    ·    d05d4d47    /    native hold only", "Offline    ·    +10 mm test double"]
    for col in range(2):
        axes[0, col].set_title(heads[col], loc="left", pad=14, size=12, weight="bold", color=NAVY)
        for ax in axes[:, col]:
            ax.spines[["top", "right", "left"]].set_visible(False)
            ax.spines["bottom"].set_color("#ccd4dd")
            ax.tick_params(length=0, pad=5, colors=NAVY)
            ax.grid(axis="y", alpha=0.18)
            ax.margins(x=0.01, y=0.22)
            if col == 0:
                ax.axvspan(float(x["held"]), 5.56, color=TEAL, alpha=0.07)
                ax.set_xlim(0, 5.55)
            else:
                ax.axvline(2, color="#9aa9ba", ls=":")
                ax.axvspan(4, 5, color=TEAL, alpha=0.07)
                ax.set_xlim(0, 5)
    a1, a2, a3 = axes[:, 0]
    b1, b2, b3 = axes[:, 1]
    a1.plot(t, x["actual"], color=TEAL, label="Measured TCP")
    a1.axhline(0, color=NAVY, ls="--", label="Stationary target")
    a1.set_ylabel("Z relative to target (mm)")
    a2.plot(t, x["ahead"], lw=1, color=GOLD, label="Selected +150 ms")
    a2.plot(t, x["nominal"], lw=1, color=NAVY, label="Selected now")
    a2.axhline(0, color=TEAL, ls="--", label="Held reference")
    a2.set_ylabel("Z relative to target (mm)")
    a3.plot(t, x["error"], lw=1.4, color=RED, label="Absolute XYZ error")
    a3.plot(t, x["actual"] - x["actual"][0], lw=1, color=NAVY, label="Z change from first sample")
    a3.set_ylabel("Distance (mm)")
    a3.set_xlabel("Controller time from WBC entry (s, aligned)    ·    no reach sent")
    b1.plot(tf, task, color=NAVY, ls="--", label="Desired D")
    b1.plot(tf, m, color=TEAL, label="Measured double")
    b1.set_ylabel("Z from start (mm)")
    for j, row in enumerate(fixture["plans"]):
        stamps, poses = row["bound"]
        v = np.array(poses)[:, 2] * 1000 - 300
        b2.plot(stamps, v, color=GOLD, label=f"Bound {j + 1}", ls="--" if j else "-")
    b2.text(0.98, 0.08, "No MRT in fixture", ha="right", transform=b2.transAxes, color=NAVY)
    b2.set_ylabel("Z from start (mm)")
    b3.plot(tf, abs(task - m), color=RED, label="Absolute XYZ error")
    b3.plot(tf, m, color=NAVY, label="Signed progress")
    b3.set_ylabel("Distance (mm)")
    b3.set_xlabel("Fixture time (s)    ·    two decisions, then settling")
    for ax in axes.flat:
        ax.legend(loc="upper left", frameon=False, fontsize=8, ncol=3, handlelength=1.6)
    fig.savefig(out / "sys0_r3.png", dpi=155)
    plt.close(fig)


if __name__ == "__main__":
    out = run_dir(ROOT, "plots")
    print(out)
    main(ROOT / "audit" / sys.argv[1], out)
