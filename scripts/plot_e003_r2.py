"""Headless diagnostic plots, one trace per cold start or one point per attempt."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from rua.evaluation.r1 import ROOT

COLORS = ["#00867a", "#d95d2b", "#4366b7", "#943b72", "#8b7410"]
LABELS = ["H0", "M0", "Z+", "Z-", "E2"]
plt.rcParams.update(
    {
        "font.size": 9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": "#b6c5d2",
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.titlepad": 11,
        "text.color": "#15354a",
        "axes.labelcolor": "#15354a",
        "xtick.color": "#435568",
        "ytick.color": "#435568",
        "legend.frameon": False,
        "axes.prop_cycle": plt.cycler(color=COLORS),
    }
)


def save(out, name, fig, title, caption):
    fig.suptitle(title, fontsize=15, fontweight="bold", x=0.06, ha="left", y=0.98)
    for ax in fig.axes:
        ax.grid(axis="y", alpha=0.2)
        ax.set_axisbelow(True)
    fig.text(0.06, 0.025, caption, fontsize=9)
    fig.tight_layout(rect=(0.02, 0.06, 1, 0.935), h_pad=2, w_pad=2)
    fig.savefig(out / (name + ".png"), dpi=155, facecolor="white")
    plt.close(fig)


def history(out, offline):
    records = json.loads((offline / "audit.json").read_text())["records"]
    fig, axs = plt.subplots(4, 3, figsize=(13, 10), sharex=True)
    for i, key in enumerate(["H0", "M0", "C2", "E2"]):
        for r in records:
            if r["condition"] != key or not r["block"].startswith("confirm"):
                continue
            f = offline / (r["run"] + ".npy")
            if not f.exists():
                continue
            a = np.load(f)
            for j, cols in enumerate([[1, 2, 3], [4], [5, 6, 7]]):
                ax = axs[i, j]
                for k, c in enumerate(cols):
                    ax.plot(a[:, 0], a[:, c], c=COLORS[k], lw=1, alpha=0.85)
        axs[i, 0].set_ylabel(key)
        for ax in axs[i]:
            ax.axvline(0, c="#2b3c4a", lw=0.8)
            ax.axvspan(0, 0.25, color="#e7a549", alpha=0.17)
            if key != "E2":
                ax.axvspan(2.5, 3.9, color="#009e91", alpha=0.07)
    for ax, title in zip(
        axs[0], ["World TCP Δ (mm)", "TCP angle Δ (deg)", "Mount-relative TCP Δ (mm)"], strict=True
    ):
        ax.set_title(title)
    for ax in axs[-1]:
        ax.set_xlabel("Seconds after solver receipt / H0 drift start")
    save(
        out,
        "r2_history",
        fig,
        "T0     R1 cold starts before and after reference binding",
        "X teal    Y orange    Z blue.   Orange band 0–250 ms.   Green band nominal settle.   E2 stops at cancellation.   Includes valid pre-timeout traces.",
    )


def hold(out, rows):
    fig, axs = plt.subplots(2, 2, figsize=(12, 7))
    ax = axs[0, 0]
    for r in rows:
        ms = r["chain"]["ms"]
        ax.plot(
            [ms[k] for k in ["callback", "read", "change", "ack"]],
            marker=".",
            alpha=0.74,
            lw=1,
            c=COLORS[LABELS.index(r["label"])],
        )
    ax.set_xticks(range(4), ["Callback", "Read", "Mode set", "Ack"])
    ax.set_title("Latency from publish (ms)")
    labels = [r["label"] + "·" + str(r["block_id"]) for r in rows]
    for ax in axs.flat[1:]:
        ax.set_xticks(range(len(rows)), labels, rotation=55, ha="right")
    for j, (ax, k) in enumerate([(axs[0, 1], "components_mm"), (axs[1, 0], "net_mm")]):
        for i, lab in enumerate(
            ["Mount shift", "Mount rotation", "Arm"] if j == 0 else ["Net", "Peak", "Path"]
        ):
            data = [r["hold"]["from_ack"] for r in rows]
            series = [
                v[k][i][2] if j == 0 else v[["net_mm", "peak_mm", "path_mm"][i]] for v in data
            ]
            ax.bar(np.arange(len(data)) + (i - 1) * 0.25, series, width=0.23, label=lab)
        ax.set_title(["World Z contributions (mm)", "World TCP after acknowledgement (mm)"][j])
        ax.legend(ncol=3, fontsize=8, loc="lower left" if j else "center left")
    ax = axs[1, 1]
    for k, lab in [("from_ack", "Full interval"), ("last_s", "Last second")]:
        ax.plot([r["hold"][k]["arm_rad"] * 1000 for r in rows], "o-", label=lab)
    ax.axhline(50, color="0.5", ls="--")
    ax.legend(ncol=2)
    ax.set_title("Largest joint shift (mrad)")
    save(
        out,
        "r2_hold",
        fig,
        "T1     HOLD acknowledgement and subsequent motion",
        "One line or cluster per evaluable confirmation.   Number after condition = block.   The frozen 50 mrad qualification applies to the final second.",
    )


def layers(out, rows):
    fig, axs = plt.subplots(2, 2, figsize=(12, 7))
    for ax, label in zip(axs.flat, LABELS[1:], strict=True):
        r = next(v for v in rows if v["label"] == label)
        folder = ROOT / "outputs/E003-R2/runs" / r["run"]
        series = [json.loads(x) for x in (folder / "layers.jsonl").read_text().splitlines()]
        origin = json.loads((folder / "metrics.json").read_text())["motion"][0]["solver"]
        vals = np.array(
            [
                [
                    s["t"] - origin,
                    *[s[k][2] * 1000 for k in ["target", "opt", "command", "applied", "tcp"]],
                ]
                for s in series
                if s["t"] >= origin - 0.34
            ]
        )
        for j, k in enumerate(["MRT target", "Opt FK", "Cmd FK", "Applied FK", "Measured"]):
            ax.plot(
                vals[:, 0],
                vals[:, 1 + j],
                label=k,
                lw=2 if j == 2 else 1.35,
                ls="--" if j == 3 else "-",
            )
        ax.axvspan(0, 0.25, color="#e7a549", alpha=0.15)
        ax.set_title(f"{label}    {r['run'][-8:]}   /   Z (mm)")
        ax.set_xlabel("Seconds after first matching solver receipt")
    axs[0, 0].legend(fontsize=7, ncol=3)
    save(
        out,
        "r2_layers",
        fig,
        "T2     Reference, policy, command and measured TCP",
        "First evaluable start per condition.   Same measured mount for all joint FK.   Command and applied curves overlap.   E2 shows the active prefix.",
    )


def joints(out, rows):
    fig, axs = plt.subplots(2, 2, figsize=(12, 7))
    for r in rows:
        d = r["detail"]
        g = d["geometry"]
        c = COLORS[LABELS.index(r["label"])]
        for ax, v in zip(
            axs.flat,
            [
                g["delta_mrad"],
                np.array(g["linear_by_joint_mm"])[:, 2],
                np.array(g["fk_3_4_34_all_mm"])[:, 2],
                np.subtract(d["HOLD"]["error_mrad"], d["WBC"]["error_mrad"]),
            ],
            strict=True,
        ):
            ax.plot(v, ".-", lw=0.8, alpha=0.8, c=c)
    for i, (ax, name) in enumerate(
        zip(
            axs.flat,
            [
                "Received minus measured (mrad)",
                "Jacobian Z contribution (mm)",
                "Exact offline replacement ΔZ (mm)",
                "HOLD minus WBC static position error (mrad)",
            ],
            strict=True,
        )
    ):
        ax.set_title(name)
        ax.set_xticks(range(4), ["J3", "J4", "J3 + J4", "All"]) if i == 2 else ax.set_xticks(
            range(6), [f"J{n + 1}" for n in range(6)]
        )
    save(
        out,
        "r2_joints",
        fig,
        "T2     Arm position error and geometric contributions",
        "All evaluable confirmations.   Last second of B and HOLD.   FK replacement uses a copy of the measured pose.   Joint effects are geometric.",
    )


def lost_key(out, summary):
    lost = next(
        (r for r in summary if (r.get("chain") or {}).get("class") == "input_not_consumed"), None
    )
    if not lost:
        return
    rows = lost["failure"]["last_callback"]
    t = lost["chain"]["publish"]
    fig, axs = plt.subplots(2, 1, figsize=(10, 5.5))
    for ax, limits in zip(axs, [(0.20, 0.45), (0, 6)], strict=True):
        ax.set_xlim(*limits)
        ax.set_ylim(-0.5, 3.6)
        ax.set_yticks([0, 1, 2, 3], ["Clear", "Callback / inject", "Control read", "Use WBC"])
        ax.axvspan((rows[1][1] - t) * 1000, (rows[6][1] - t) * 1000, color="#f7e6c9", alpha=0.6)
        for i, (y, label, delta) in {
            1: (2, "Empty", 0.29),
            2: (3, "Active", 0.25),
            3: (1, "Key 2 received", 0.25),
            4: (1, "Num2 written", -0.4),
            5: (0, "Num2", 0.25),
            6: (0, "Empty", -0.42),
            9: (2, "Still empty", 0.28),
        }.items():
            x = (rows[i][1] - t) * 1000
            if not limits[0] < x < limits[1]:
                continue
            ax.scatter(x, y, s=52, color=COLORS[y], zorder=3)
            if ax is axs[0] or i == 9:
                ax.text(x, y + delta, label, ha="center", fontsize=9)
        ax.set_xlabel("Milliseconds since publish")
    save(
        out,
        "r2_lost_key",
        fig,
        "T1     A HOLD request arrives after the read and before the clear",
        "S1 "
        + lost["run"][-8:]
        + "   •   Same native input cycle above, next read below.    WBC applications continued until the 2 s timeout.",
    )


def studio(out, rows):
    fig, axs = plt.subplots(2, 3, figsize=(13, 7))
    names = [
        "RTF",
        "RL returns / s",
        "Control P99 (ms)",
        "Control max (ms)",
        "Process tree CPU cores",
        "Paint P99 (ms)",
    ]
    for block in range(1, 4):
        for r in rows:
            if r["block_id"] != block:
                continue
            b = r["B"]
            control = r["layers"]["intervals_ms"]["control"]
            for ax, v in zip(
                axs.flat,
                [
                    b["rtf"],
                    b["rl_hz"],
                    control["p99"],
                    control["max"],
                    b["cpu_cores"],
                    r["ui"].get("interval_ms", {}).get("p99"),
                ],
                strict=True,
            ):
                if v is not None:
                    ax.scatter(
                        "ABCDE".index(r["group"]) + (block - 2) * 0.11, v, c=COLORS[block - 1], s=32
                    )
    for ax, title in zip(axs.flat, names, strict=True):
        ax.set_title(title)
        ax.set_xticks(range(5), list("ABCDE"))
        ax.set_xlim(-0.4, 4.4)
    save(
        out,
        "s1_overhead",
        fig,
        "S1     Observation cost and long tails",
        "A batch    B observe    C live    D camera script    E replay.   Blocks 1 / 2 / 3 in teal / orange / blue.   Blank cells have no sample.",
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("summary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--offline", type=Path)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = [
        r
        for r in json.loads(args.summary.read_text())["rows"]
        if r["block"] == "confirm" and r["ready"]
    ]
    if args.offline:
        history(args.out, args.offline)
        hold(args.out, rows)
        layers(args.out, rows)
        joints(args.out, rows)
    else:
        studio(args.out, rows)
        lost_key(args.out, json.loads(args.summary.read_text())["rows"])


if __name__ == "__main__":
    main()
