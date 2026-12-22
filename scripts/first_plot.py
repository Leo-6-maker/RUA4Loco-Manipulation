"""Plot sealed native measurements and separately labelled offline comparisons."""

import matplotlib.pyplot as plt
import numpy as np
from first_archive import SWEEP, A, allruns
from first_build import register
from first_pre import loadrows
from first_score import load

C = ["#126c75", "#d25328", "#5266ac"]
navy = "#19314c"


def canvas(name, sub):
    fig, axes = plt.subplots(2, 2, figsize=(12, 7.6))
    fig.subplots_adjust(left=0.085, right=0.97, bottom=0.089, top=0.816, hspace=0.53, wspace=0.26)
    fig.text(0.042, 0.934, name, color=navy, fontsize=19, weight="bold")
    fig.text(0.042, 0.886, sub, color="#506379", fontsize=11)
    return fig, axes.flat


def panel(ax, title, x, y):
    ax.set_title(title, loc="left", pad=9, color=navy, weight="bold", fontsize=12)
    ax.set(xlabel=x, ylabel=y)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color("#bac7ce")
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)


def main():
    out = register("figures")
    plt.rcParams.update(
        {
            "font.size": 10,
            "text.color": navy,
            "axes.labelcolor": navy,
            "legend.frameon": False,
            "xtick.color": navy,
            "ytick.color": navy,
        }
    )
    fig, (a, b, c, d) = canvas(
        "B   /   Native unloaded handoff",
        "MuJoCo  •  measured state and actuator output  •  independent boots  •  no target object",
    )
    panel(a, "01   Getting up before the tumble", "Simulation time (s)", "Body up · world up")
    panel(
        b,
        "02   Support across ownership transfer",
        "Wall time from first use (s)",
        "J4 motor command (N m)",
    )
    panel(
        c,
        "03   Cold-start TCP displacement",
        "Wall time in first hold (s)",
        "Distance from hold start (mm)",
    )
    panel(
        d,
        "04   Q1b   /   11 steps under one command",
        "Wall time from cycle 1796 (ms)",
        "Simulation advance (ms)",
    )
    for rev, p in allruns():
        o, h, s, t, ctrl, e, ph = load(p)
        stage = next(v for _, k, v in e if k == "B_end") if rev == "v2" else 0
        from first_build import read

        key = read(p / "manifest.json")["stage"]
        if key == "Q0":
            idx = o[:, 1] <= 4.6
            color = C[int(rev == "v1")]
            a.plot(
                o[idx, 1],
                1 - 2 * np.sum(h[idx, 20:22] ** 2, axis=1),
                color=color,
                label=rev + "   " + p.name[-8:],
            )
            if rev == "v2":
                x = o[:, 0] - o[np.argmax(o[:, 4]), 0]
                mask = (x >= -0.25) & (x <= 0.75)
                b.axvspan(-0.25, 0, color="#e1ecf2")
                b.plot(x[mask], ctrl[mask, 35], color=C[0])
                b.set(xlim=(-0.25, 0.75), ylim=(0, 1.6))
                b.text(-0.205, 0.42, "HOME")
                b.text(0.03, 0.42, "B   /   1.295 N m")
        else:
            j = ord(key[-1]) - ord("a")
            u = np.searchsorted(o[:, 0], ph["hold"]) - 1
            z = o[u:stage]
            c.plot(
                z[:, 0] - ph["hold"],
                np.linalg.norm(z[:, 8:11] - z[0, 8:11], axis=1) * 1000,
                color=C[j],
                label=key,
            )
            if key == "Q1b":
                i = u + np.argmax(np.diff(z[:, 1]))
                for v, col, tag in ((s, C[2], "Physics"), (o, C[1], "Control")):
                    idx0, idx1 = (1, 2) if tag == "Physics" else (0, 1)
                    x = (v[:, idx0] - o[i, 0]) * 1000
                    mask = (x >= -2) & (x <= 11)
                    d.plot(
                        x[mask],
                        (v[mask, idx1] - o[i, 1]) * 1000,
                        color=col,
                        marker="o",
                        ms=4,
                        lw=1.4,
                        label=tag,
                        drawstyle="steps-post",
                    )
                d.axhline(20, color="#758292", ls="--", lw=1)
                d.text(6.4, 15, "20 ms limit", color="#58697e")
    for ax in (a, c, d):
        ax.legend(fontsize=9, loc="best")
    fig.savefig(out / "handoff.png", dpi=155)
    fig, (a, b, c, d) = canvas(
        "Clearance and prediction   /   Offline only",
        "A–B   Fixed station 1 over recorded unloaded states     |     C–D   Matched cold SLQ, running weight 20",
    )
    panel(a, "A   Desk overlap before transfer", "Simulation time (s)", "Signed distance (mm)")
    panel(b, "B   Worst startup geometry by station", "Fixed station", "Minimum desk gap (mm)")
    lows = []
    for j, key in enumerate(("Q1a", "Q1b", "Q1c")):
        v = np.load(SWEEP / (key + "_1.npy"))
        a.plot(v[:, 0], v[:, 1] * 1000, color=C[j], label=key)
        lows.append([min(np.load(SWEEP / f"{key}_{k}.npy")[:, 1]) * 1000 for k in range(1, 6)])
    a.set(xlim=(4.65, 6), ylim=(-27, 52))
    a.axhline(0, color=navy, lw=1)
    a.legend(fontsize=8, ncol=3, loc="lower left")
    vv = np.min(lows, axis=0)
    b.bar(range(1, 6), vv, color=[C[1] if x < 3 else C[0] for x in vv], width=0.65)
    b.axhline(3, color=navy, ls="--")
    b.text(3.35, 10, "50 mm query cap", fontsize=9)
    panel(c, "C   Stable snapshot   /   position", "Horizon (s)", "TCP error (mm)")
    panel(d, "D   Stable snapshot   /   attitude", "Horizon (s)", "Error (deg)")
    data = loadrows(A / "common.csv")
    for j, mu in enumerate(("10", "20")):
        rows = [v for v in data if v["snapshot"] == "stable" and v["terminal"] == mu][:101]
        x = np.array([float(v["t"]) for v in rows])
        v = np.array([[float(r[k]) for k in ("dx_mm", "dy_mm", "dz_mm", "deg")] for r in rows])
        for axis, y in ((c, np.linalg.norm(v[:, :3], axis=1)), (d, v[:, 3])):
            axis.plot(x - x[0], y, label="Terminal " + mu, color=C[j], ls=["-", "--"][j])
            axis.legend(fontsize=9)
    fig.savefig(out / "offline.png", dpi=155)


if __name__ == "__main__":
    main()
