"""Generate 3 publication-grade figures for R41-B from exported public reports."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from . import recount as recount_mod

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r41b"
LEDGERS = REPORT / "ledgers"
FIGS = REPORT / "figures"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 9.5,
        "axes.titlesize": 10.5,
        "axes.titleweight": "bold",
        "axes.labelsize": 9.5,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "figure.dpi": 300,
    }
)

C_CTRL = "#5B7083"
C_CAND = "#1B7F79"
C_ACCENT = "#D96B27"
C_WARN = "#C43C35"
C_BLUE = "#2B5C8F"
C_GOLD = "#C8962E"


def _load_csv(name: str) -> list[dict[str, str]]:
    with (LEDGERS / f"{name}.csv").open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _load_json(name: str) -> dict:
    return json.loads((REPORT / name).read_text(encoding="utf-8"))


def plot_fig1_stage_c() -> Path:
    rec = _load_json("recount.json")["stage_c"]
    c_rows = _load_csv("C")
    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in c_rows:
        by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    pairs = [(by_blk[b]["B"], by_blk[b]["V"]) for b in sorted(by_blk)]

    fig, axes = plt.subplots(
        1, 3, figsize=(15.2, 4.7), gridspec_kw={"width_ratios": [1.05, 1.25, 1.15]}
    )

    # Panel A: Primary & Secondary Endpoints (n=51 completed pairs)
    ax = axes[0]
    metrics = [
        ("at42\n(Primary)", rec["at42"]),
        ("delivered_\nexit42", rec["delivered_exit42"]),
        ("full_\nacceptance", rec["full_acceptance"]),
    ]
    x = np.arange(len(metrics))
    w = 0.34
    b_vals = [100.0 * m[1]["control_rate"] for m in metrics]
    v_vals = [100.0 * m[1]["candidate_rate"] for m in metrics]
    ax.bar(x - w / 2, b_vals, w, color=C_CTRL, label="Control B (WG v2)")
    ax.bar(x + w / 2, v_vals, w, color=C_CAND, label="Candidate V (H40_V2 + WG v2)")
    for i, (_, m) in enumerate(metrics):
        ax.text(
            i - w / 2,
            b_vals[i] + 1.8,
            f"{m['control']}/51\n({b_vals[i]:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=7.8,
            color="#333333",
        )
        ax.text(
            i + w / 2,
            v_vals[i] + 1.8,
            f"{m['candidate']}/51\n({v_vals[i]:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=7.8,
            fontweight="bold",
            color="#0F524E",
        )
    ax.set_xticks(x)
    ax.set_xticklabels([m[0] for m in metrics])
    ax.set_ylim(0, 128)
    ax.set_ylabel("Success Rate (%)")
    ax.set_title("A. Stage C Paired Endpoints (n = 51 / 64)")
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    ax.legend(loc="lower center", fontsize=7.8, frameon=True, framealpha=0.92)
    ax.text(
        0.02,
        0.97,
        "at42: +13.7 pp (9W/2L, p = 0.065)\n95% CI [+3.9, +23.5] pp\n64-pair bounds: [-9.4, +31.3] pp",
        transform=ax.transAxes,
        va="top",
        fontsize=7.6,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#F4F8F8", edgecolor="#B5CECC"),
    )

    # Panel B: Per-Template at42 Breakdown
    ax = axes[1]
    tmpls = ["F1", "F2", "F3", "F4", "F6", "SL"]
    xt = np.arange(len(tmpls))
    tb = [100.0 * rec["by_template"][t]["at42"]["control_rate"] for t in tmpls]
    tv = [100.0 * rec["by_template"][t]["at42"]["candidate_rate"] for t in tmpls]
    ns = [rec["by_template"][t]["at42"]["n_pairs"] for t in tmpls]
    ax.bar(xt - w / 2, tb, w, color=C_CTRL, label="Control B")
    ax.bar(xt + w / 2, tv, w, color=C_CAND, label="Candidate V")
    for i, t in enumerate(tmpls):
        d_m = rec["by_template"][t]["at42"]
        ax.text(
            i - w / 2,
            tb[i] + 1.8,
            f"{d_m['control']}/{ns[i]}",
            ha="center",
            va="bottom",
            fontsize=7.6,
            color="#333333",
        )
        ax.text(
            i + w / 2,
            tv[i] + 1.8,
            f"{d_m['candidate']}/{ns[i]}",
            ha="center",
            va="bottom",
            fontsize=7.6,
            fontweight="bold",
            color="#0F524E",
        )
    ax.annotate(
        "SL Rescue: +53.3 pp\n8W / 0L (p = 0.0078**)",
        xy=(5 + w / 2, tv[5]),
        xytext=(3.2, 108),
        ha="center",
        fontsize=8.0,
        fontweight="bold",
        color=C_ACCENT,
        arrowprops=dict(arrowstyle="->", color=C_ACCENT, lw=1.3),
        bbox=dict(boxstyle="round,pad=0.3", facecolor="#FFF6EE", edgecolor=C_ACCENT),
    )
    ax.set_xticks(xt)
    ax.set_xticklabels([f"{t}\n(n={n})" for t, n in zip(tmpls, ns, strict=True)])
    ax.set_ylim(0, 122)
    ax.set_ylabel("at42 Delivery Rate (%)")
    ax.set_title("B. Stage C at42 by Disturbance Template")
    ax.grid(axis="y", alpha=0.25, linestyle="--")

    # Panel C: Paired Time Cost Savings (B - V)
    ax = axes[2]
    diffs = sorted([recount_mod.time_cost_s(b) - recount_mod.time_cost_s(v) for b, v in pairs])
    colors = [C_CAND if d > 1e-9 else (C_WARN if d < -1e-9 else "#AAAAAA") for d in diffs]
    ax.bar(np.arange(len(diffs)), diffs, color=colors, width=0.82)
    ax.axhline(0.0, color="#222222", lw=0.9)
    mean_d = rec["time_cost"]["mean_saved_s"]
    ax.axhline(mean_d, color=C_BLUE, lw=1.3, linestyle="--", label=f"Mean saved: +{mean_d:.2f} s")
    ax.set_xlabel("51 Completed Pairs (sorted by B - V)")
    ax.set_ylabel("Time Saved by V: B - V (s)")
    ax.set_title("C. Paired Time Cost Savings (capped 42 s)")
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    ax.text(
        0.03,
        0.96,
        f"34 faster / 10 slower / 7 tie\nSign test p = {rec['time_cost']['sign_test_two_sided_p']:.5f}\n95% CI [+{rec['time_cost']['bootstrap_95ci_s'][0]:.2f}, +{rec['time_cost']['bootstrap_95ci_s'][1]:.2f}] s\nBoth-credible (n=35): +{rec['conditional_both_credible_time']['mean_saved_s']:.2f} s",
        transform=ax.transAxes,
        va="top",
        fontsize=7.6,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#F3F7FB", edgecolor="#AEC4DC"),
    )
    ax.legend(loc="lower right", fontsize=8.0, frameon=True)

    fig.suptitle(
        "R41-B Stage C: Protected Serial Control (B) vs Execution Harness (V) on 51 Fresh Paired Trials",
        fontsize=12,
        fontweight="bold",
        y=1.01,
    )
    fig.tight_layout()
    out = FIGS / "fig1_stage_c_primary_and_strata.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return out


def plot_fig2_stage_f() -> Path:
    rec_f = _load_json("recount.json")["stage_f"]
    arms = ["W0T0", "W1T0", "W0T1", "W1T1"]
    labels = ["W0T0\n(Base)", "W1T0\n(+W only)", "W0T1\n(+T only)", "W1T1\n(+W +T)"]

    fig, axes = plt.subplots(1, 2, figsize=(12.2, 4.6), gridspec_kw={"width_ratios": [1.25, 1.0]})

    # Panel A: at42, exit42, full_acceptance across 2x2 arms
    ax = axes[0]
    x = np.arange(4)
    w = 0.25
    v_at42 = [100.0 * rec_f["arms"][a]["at42"] / 16.0 for a in arms]
    v_exit = [100.0 * rec_f["arms"][a]["delivered_exit42"] / 16.0 for a in arms]
    v_full = [100.0 * rec_f["arms"][a]["full_acceptance"] / 16.0 for a in arms]
    ax.bar(x - w, v_at42, w, color=C_BLUE, label="at42 Delivery")
    ax.bar(x, v_exit, w, color=C_CAND, label="delivered_exit42")
    ax.bar(x + w, v_full, w, color=C_GOLD, label="full_acceptance")
    for i, a in enumerate(arms):
        ax.text(
            i - w,
            v_at42[i] + 1.5,
            f"{rec_f['arms'][a]['at42']}/16",
            ha="center",
            va="bottom",
            fontsize=7.6,
            fontweight="bold",
            color=C_BLUE,
        )
        ax.text(
            i,
            v_exit[i] + 1.5,
            f"{rec_f['arms'][a]['delivered_exit42']}/16",
            ha="center",
            va="bottom",
            fontsize=7.6,
            color="#0F524E",
        )
        ax.text(
            i + w,
            v_full[i] + 1.5,
            f"{rec_f['arms'][a]['full_acceptance']}/16",
            ha="center",
            va="bottom",
            fontsize=7.6,
            color="#8A6312",
        )
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 114)
    ax.set_ylabel("Success Rate (%)")
    ax.set_title("A. Stage F 2x2 Factorial Rates (n = 64; 16 F3/SL Blocks)")
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    ax.legend(loc="lower right", fontsize=8.0, frameon=True)

    # Panel B: 2x2 Interaction on Mean Time Cost & Mechanism Activations
    ax = axes[1]
    t0_line = [rec_f["arms"]["W0T0"]["mean_time_cost_s"], rec_f["arms"]["W1T0"]["mean_time_cost_s"]]
    t1_line = [rec_f["arms"]["W0T1"]["mean_time_cost_s"], rec_f["arms"]["W1T1"]["mean_time_cost_s"]]
    ax.plot([0, 1], t0_line, "o-", color=C_CTRL, lw=2.2, ms=8, label="T0 (Legacy time budgets)")
    ax.plot([0, 1], t1_line, "s-", color=C_CAND, lw=2.2, ms=8, label="T1 (Calibrated time budgets)")
    for xi, y0, y1 in [(0, t0_line[0], t1_line[0]), (1, t0_line[1], t1_line[1])]:
        ax.text(
            xi,
            y0 + 0.08,
            f"{y0:.2f} s",
            ha="center",
            va="bottom",
            fontsize=8.3,
            color=C_CTRL,
            fontweight="bold",
        )
        off = -0.14 if xi == 0 else 0.08
        va = "top" if xi == 0 else "bottom"
        ax.text(
            xi,
            y1 + off,
            f"{y1:.2f} s",
            ha="center",
            va=va,
            fontsize=8.3,
            color=C_CAND,
            fontweight="bold",
        )
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["W0 (Waypoint Off)\n0 handoffs", "W1 (Waypoint On)\n73 handoffs"])
    ax.set_xlim(-0.35, 1.35)
    ax.set_ylim(38.6, 40.9)
    ax.set_ylabel("Mean Time Cost (s, lower is faster)")
    ax.set_title("B. Waypoint (W) vs Time Budget (T) Interaction")
    ax.grid(True, alpha=0.25, linestyle="--")
    ax.legend(loc="lower left", fontsize=8.0, frameon=True)
    ax.text(
        0.50,
        0.95,
        "W|T0: -1.20 s, +25.0 pp full (73 W triggers)\nT|W0: -0.13 s, +12.5 pp at42 (3 T_arm_admit)\n0 / 64 safety stops across all 4 arms",
        transform=ax.transAxes,
        ha="center",
        va="top",
        fontsize=7.8,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#F4F8F8", edgecolor="#B5CECC"),
    )

    fig.suptitle(
        "R41-B Stage F: Orthogonal 2x2 Decomposition of Waypoint Handoff (W) and Time-Budget Admission (T)",
        fontsize=11.5,
        fontweight="bold",
        y=1.01,
    )
    fig.tight_layout()
    out = FIGS / "fig2_stage_f_2x2_decomposition.png"
    fig.savefig(out, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return out


def plot_fig3_safety_and_q() -> Path:
    stages = ["S0", "A", "F", "C", "Q"]
    stage_wra = []
    for st in stages:
        rows = _load_csv(st)
        vals = [float(r["min_wrist_a_mm"]) for r in rows if r["min_wrist_a_mm"] not in ("", "NA")]
        stage_wra.append(vals)

    q_info = _load_json("q_analysis.json")["pairs"]

    fig, axes = plt.subplots(1, 2, figsize=(13.2, 4.8), gridspec_kw={"width_ratios": [1.05, 1.25]})

    # Panel A: WG v2 Table A Wrist Clearance across ALL 192 Cells
    ax = axes[0]
    rng = np.random.default_rng(41)
    bp = ax.boxplot(
        stage_wra,
        positions=np.arange(len(stages)),
        widths=0.45,
        patch_artist=True,
        showfliers=False,
        medianprops=dict(color="#111111", lw=1.6),
    )
    for patch in bp["boxes"]:
        patch.set_facecolor("#DCEEEE")
        patch.set_edgecolor(C_CAND)
    for i, vals in enumerate(stage_wra):
        jitter = rng.uniform(-0.14, 0.14, size=len(vals))
        ax.scatter(
            np.full(len(vals), i) + jitter, vals, s=16, alpha=0.65, color=C_CAND, edgecolors="none"
        )
    ax.axhline(0.0, color=C_WARN, lw=1.4, linestyle="--", label="Table A Collision Boundary (0 mm)")
    ax.scatter(
        [-0.25],
        [0.144],
        marker="X",
        s=75,
        color=C_WARN,
        zorder=5,
        label="Prior R41-A A03 Crash (0.14 mm)",
    )
    ax.set_xticks(np.arange(len(stages)))
    ax.set_xticklabels([f"{s}\n(n={len(v)})" for s, v in zip(stages, stage_wra, strict=True)])
    ax.set_ylim(-2.5, 39.5)
    ax.set_ylabel("Minimum Table A Wrist Clearance (mm)")
    ax.set_title("A. WG v2 Table A Safety Across All 192 Cells")
    ax.grid(axis="y", alpha=0.25, linestyle="--")
    ax.legend(loc="upper right", fontsize=7.6, frameon=True)
    ax.text(
        0.02,
        0.97,
        f"0 / 192 Table A stops (min = {min(min(v) for v in stage_wra):.2f} mm)\n0 / 141 non-B stops across S0/A/F/C/Q\nLone stop: C51 B (geom 8 nose vs Table B)",
        transform=ax.transAxes,
        va="top",
        fontsize=7.6,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#FFF9F4", edgecolor="#DFB28B"),
    )

    # Panel B: Stage Q (EO-RC) Paired Time Cost with Causal Attribution
    ax = axes[1]
    y = np.arange(len(q_info))
    for i, p in enumerate(q_info):
        vt, qt = p["v_time_cost_s"], p["q_time_cost_s"]
        if p["q_eo_rc_rescues"] > 0:
            col = C_CAND
        elif abs(vt - qt) > 0.05:
            col = C_ACCENT
        else:
            col = C_CTRL
        ax.plot([vt, qt], [i, i], color=col, lw=2.0, alpha=0.85, zorder=2)
        ax.scatter([vt], [i], color=C_CTRL, s=46, marker="o", zorder=3)
        ax.scatter([qt], [i], color=col, s=56, marker="D", zorder=4)
        tag = f"RC ({vt - qt:+.2f}s)" if p["q_eo_rc_rescues"] > 0 else f"{vt - qt:+.2f}s"
        if p["v_full"] == 0 and p["q_full"] == 1:
            tag += " [V:fail->Q:full]"
        ax.text(max(vt, qt) + 0.35, i, tag, va="center", fontsize=7.6, color="#222222")

    # Custom legend handles
    from matplotlib.lines import Line2D

    handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            color="w",
            markerfacecolor=C_CTRL,
            markersize=7,
            label="V (Control)",
        ),
        Line2D(
            [0],
            [0],
            marker="D",
            color="w",
            markerfacecolor=C_CAND,
            markersize=7,
            label="Q: Direct EO-RC rescue (Q02,Q06,Q08)",
        ),
        Line2D(
            [0],
            [0],
            marker="D",
            color="w",
            markerfacecolor=C_ACCENT,
            markersize=7,
            label="Q: Async shift, no RC (Q03,Q04,Q05,Q07)",
        ),
        Line2D(
            [0],
            [0],
            marker="D",
            color="w",
            markerfacecolor=C_CTRL,
            markersize=7,
            label="Q: Identical no-RC (Q01)",
        ),
    ]
    ax.set_yticks(y)
    ax.set_yticklabels(
        [f"{p['block_id'][-3:]} ({p['template']} {p['delay_ms']}ms)" for p in q_info]
    )
    ax.invert_yaxis()
    ax.set_xlim(29.5, 48.2)
    ax.set_xlabel("Task Time Cost (s; 42.0 s = non-full/timeout)")
    ax.set_title("B. Stage Q DEV Pairs (Q vs V, n = 8) & Causal Audit")
    ax.axvline(42.0, color=C_WARN, lw=1.0, linestyle=":")
    ax.grid(axis="x", alpha=0.25, linestyle="--")
    ax.legend(handles=handles, loc="lower left", fontsize=7.1, frameon=True, framealpha=0.94)

    fig.suptitle(
        "R41-B Safety Verification (WG v2, 192 Cells) and Stage Q Exploratory Mechanism Test (EO-RC)",
        fontsize=11.5,
        fontweight="bold",
        y=1.01,
    )
    fig.tight_layout()
    out = FIGS / "fig3_safety_and_stage_q.png"
    fig.savefig(out, bbox_inches="tight", dpi=300)
    plt.close(fig)
    return out


def main() -> None:
    p1 = plot_fig1_stage_c()
    p2 = plot_fig2_stage_f()
    p3 = plot_fig3_safety_and_q()
    print("PLOTS_OK:", p1.name, p2.name, p3.name)


if __name__ == "__main__":
    main()
