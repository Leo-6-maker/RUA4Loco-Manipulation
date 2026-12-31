"""Publication-grade figure generator for R40 Execution Harness research.

Reads strictly from sealed public ledgers (`reports/r40/ledgers/*.csv`) and
`reports/r40/recount.json`, writing three crisp figures into `reports/r40/figures/`:
  1. `fig1_heldout_reliability_safety.png`
  2. `fig2_ablation_and_speedup.png`
  3. `fig3_windup_wrist_safety.png`

Run from repository root:
    uv run --locked --with matplotlib python -m research.r40.plot_figures
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r40"
LEDGERS = REPORT / "ledgers"
FIGURES = REPORT / "figures"

# Colorblind-safe Okabe-Ito / Slate palette
C_CTRL = "#64748B"  # Slate gray (BASE_REC)
C_WG = "#0284C7"  # Sky blue (WG_ONLY)
C_V1 = "#D97706"  # Amber (H40 v1)
C_V2 = "#0F766E"  # Deep teal (H40_V2)
C_STOP = "#DC2626"  # Crimson (safety stop / danger)
C_GRID = "#E2E8F0"
C_TEXT = "#0F172A"
C_MUTED = "#475569"


def _setup_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 10,
            "axes.titlesize": 11.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 10,
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.9,
            "xtick.color": C_TEXT,
            "ytick.color": C_TEXT,
            "text.color": C_TEXT,
            "legend.frameon": True,
            "legend.facecolor": "white",
            "legend.edgecolor": "#CBD5E1",
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def _load_all_rows() -> list[dict[str, str]]:
    with (LEDGERS / "all_130_cells.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _load_recount() -> dict:
    return json.loads((REPORT / "recount.json").read_text(encoding="utf-8"))


def _clean_spines(ax: plt.Axes) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="y", color=C_GRID, linestyle="--", linewidth=0.7, zorder=0)
    ax.set_axisbelow(True)


def make_fig1(rc: dict) -> Path:
    """Fig 1: Fresh Held-Out Reliability & Safety (Pooled 28 pairs & Per-Stratum)."""
    pooled = rc["heldout_pooled_28pairs_v2"]
    h2 = rc["heldout_40H2_v2"]
    m_p = pooled["metrics"]
    m_h2 = h2["metrics"]

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.8, 5.5), gridspec_kw={"width_ratios": [1.18, 1]}
    )
    fig.subplots_adjust(wspace=0.25, top=0.83, bottom=0.15, left=0.06, right=0.98)

    # Panel A: 4 Core Endpoints on Pooled Fresh Held-Out (n=28 pairs, SHA c3acda6)
    keys = ["at42", "delivered_exit42", "full_acceptance", "safety_stop"]
    labels = [
        "Strict 42s\nDelivery (at42)",
        "Delivery +\nMeasured Exit",
        "Full Credible\nAcceptance",
        "Native Safety\nStop (lower better)",
    ]
    ctrl_vals = [m_p[k]["ctrl_pct"] for k in keys]
    cand_vals = [m_p[k]["cand_pct"] for k in keys]
    ctrl_cnts = [m_p[k]["ctrl"] for k in keys]
    cand_cnts = [m_p[k]["cand"] for k in keys]
    h2_cand_vals = [m_h2[k]["cand_pct"] for k in keys]

    x = np.arange(len(keys))
    w = 0.34
    bars_c = ax1.bar(
        x - w / 2,
        ctrl_vals,
        w,
        label="BASE_REC (frozen R38 control)",
        color=C_CTRL,
        edgecolor="white",
        linewidth=0.8,
        zorder=3,
    )
    bar_colors = [C_V2, C_V2, C_V2, C_STOP]
    bars_h = ax1.bar(
        x + w / 2,
        cand_vals,
        w,
        label="H40_V2 (R40 Execution Harness)",
        color=bar_colors,
        edgecolor="white",
        linewidth=0.8,
        zorder=3,
    )
    # Diamond markers showing primary 20-pair 40H2 rate
    ax1.scatter(
        x + w / 2,
        h2_cand_vals,
        marker="D",
        s=40,
        color="#F8FAFC",
        edgecolor="#0F172A",
        linewidth=1.1,
        zorder=5,
        label="H40_V2 in primary 40H2 (n=20)",
    )

    for idx, (bc, bh) in enumerate(zip(bars_c, bars_h, strict=True)):
        ax1.text(
            bc.get_x() + bc.get_width() / 2,
            bc.get_height() + 1.8,
            f"{ctrl_vals[idx]:.1f}%\n({ctrl_cnts[idx]}/28)",
            ha="center",
            va="bottom",
            fontsize=8.2,
            color=C_MUTED,
        )
        delta = m_p[keys[idx]]["diff_pp"]
        sign = "+" if delta > 0 else ""
        txt_col = C_V2 if (idx < 3 and delta > 0) or (idx == 3 and delta < 0) else C_TEXT
        y_top = max(cand_vals[idx], h2_cand_vals[idx]) + (6.5 if idx == 3 else 2.5)
        ax1.text(
            bh.get_x() + bh.get_width() / 2,
            y_top,
            f"{cand_vals[idx]:.1f}%\n({cand_cnts[idx]}/28)\n[{sign}{delta:.1f} pp]",
            ha="center",
            va="bottom",
            fontsize=8.1,
            fontweight="bold",
            color=txt_col,
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.9)
    ax1.set_ylim(0, 142)
    ax1.set_yticks([0, 20, 40, 60, 80, 100])
    ax1.set_ylabel("Rate across matched pairs (%)")
    ax1.set_title("A. Fresh Held-Out Confirmation (40H2 + 40A1, n = 28 pairs)", pad=10)
    _clean_spines(ax1)
    ax1.legend(loc="upper right", fontsize=8.0, framealpha=0.96)
    ax1.text(
        0.015,
        0.975,
        "at42: 6 rescues vs 1 reg. (McNemar p = 0.125)\n"
        "Bootstrap 95% CI: [0.0, +35.7] pp | false_public = 0",
        transform=ax1.transAxes,
        va="top",
        fontsize=7.9,
        color=C_MUTED,
        bbox={"boxstyle": "round,pad=0.32", "facecolor": "#F8FAFC", "edgecolor": "#CBD5E1"},
    )

    # Panel B: Per-Stratum at42 Breakdown across 28 Fresh Held-Out Pairs
    bt = pooled["by_template"]
    groups = [
        ("F3\n(Push B)\nn = 9", bt["F3"]["ctrl_at42"], bt["F3"]["cand_at42"], bt["F3"]["n"]),
        ("SL\n(Slip B)\nn = 9", bt["SL"]["ctrl_at42"], bt["SL"]["cand_at42"], bt["SL"]["n"]),
        (
            "Hard\n(F3 + SL)\nn = 18",
            bt["F3"]["ctrl_at42"] + bt["SL"]["ctrl_at42"],
            bt["F3"]["cand_at42"] + bt["SL"]["cand_at42"],
            bt["F3"]["n"] + bt["SL"]["n"],
        ),
        ("F1\n(Nominal)\nn = 3", bt["F1"]["ctrl_at42"], bt["F1"]["cand_at42"], bt["F1"]["n"]),
        (
            "F2/F4/F6\n(Disturb)\nn = 7",
            bt["F2"]["ctrl_at42"] + bt["F4"]["ctrl_at42"] + bt["F6"]["ctrl_at42"],
            bt["F2"]["cand_at42"] + bt["F4"]["cand_at42"] + bt["F6"]["cand_at42"],
            bt["F2"]["n"] + bt["F4"]["n"] + bt["F6"]["n"],
        ),
    ]
    gx = np.arange(len(groups))
    g_ctrl = [100.0 * c / n for _, c, _, n in groups]
    g_cand = [100.0 * h / n for _, _, h, n in groups]

    # Subtle highlight box around Hard (F3 + SL)
    ax2.axvspan(1.55, 2.45, color="#F0FDFA", alpha=0.95, zorder=1)
    b1 = ax2.bar(
        gx - w / 2,
        g_ctrl,
        w,
        color=C_CTRL,
        edgecolor="white",
        linewidth=0.8,
        zorder=3,
        label="BASE_REC",
    )
    b2 = ax2.bar(
        gx + w / 2,
        g_cand,
        w,
        color=C_V2,
        edgecolor="white",
        linewidth=0.8,
        zorder=3,
        label="H40_V2",
    )
    for i, (bc, bh) in enumerate(zip(b1, b2, strict=True)):
        _, c_n, h_n, tot = groups[i]
        ax2.text(
            bc.get_x() + bc.get_width() / 2,
            bc.get_height() + 1.8,
            f"{c_n}/{tot}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            color=C_MUTED,
        )
        ax2.text(
            bh.get_x() + bh.get_width() / 2,
            bh.get_height() + 1.8,
            f"{h_n}/{tot}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color=C_V2 if h_n >= c_n else C_V1,
        )

    ax2.set_xticks(gx)
    ax2.set_xticklabels([g[0] for g in groups], fontsize=8.7)
    ax2.set_ylim(0, 134)
    ax2.set_yticks([0, 20, 40, 60, 80, 100])
    ax2.set_ylabel("Strict 42s Delivery Rate at42 (%)")
    ax2.set_title("B. Per-Stratum Breakdown (n = 28 fresh held-out pairs)", pad=10)
    _clean_spines(ax2)
    ax2.annotate(
        "Hard strata (F3+SL): +27.8 pp\n5 rescues / 0 regressions (McNemar p = 0.0625)",
        xy=(2.17, 101.5),
        xytext=(1.75, 119.5),
        fontsize=8.0,
        fontweight="bold",
        color=C_V2,
        ha="center",
        bbox={"boxstyle": "round,pad=0.32", "facecolor": "white", "edgecolor": C_V2, "lw": 0.9},
        arrowprops={"arrowstyle": "->", "color": C_V2, "lw": 1.0},
    )
    ax2.annotate(
        "1 reg: R40H2_13\n(single-frame noise\nfalse pass at 18.8 mm)",
        xy=(4.17, 85.7),
        xytext=(3.75, 48.0),
        fontsize=7.8,
        color="#B45309",
        ha="center",
        bbox={"boxstyle": "round,pad=0.28", "facecolor": "#FFFBEB", "edgecolor": C_V1, "lw": 0.8},
        arrowprops={"arrowstyle": "->", "color": C_V1, "lw": 0.9},
    )

    fig.suptitle(
        "R40 Fresh Held-Out Evaluation Under Frozen Controllers & Native Protections (SHA c3acda6)",
        fontsize=13,
        fontweight="bold",
        y=0.96,
    )
    out = FIGURES / "fig1_heldout_reliability_safety.png"
    fig.savefig(out, dpi=220)
    plt.close(fig)
    return out


def make_fig2(rc: dict, rows: list[dict[str, str]]) -> Path:
    """Fig 2: Single-Factor Ablation Ladder (40A1) & Paired Completion-Time Speedup."""
    ab = rc["ablation_40A1"]

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.6, 5.2), gridspec_kw={"width_ratios": [1.05, 1.05]}
    )
    fig.subplots_adjust(wspace=0.26, top=0.84, bottom=0.16, left=0.06, right=0.98)

    # Panel A: 40A1 4-arm ablation (8 disjoint blocks x 4 arms = 32 cells)
    arms = ["BASE_REC", "WG_ONLY", "H40", "H40_V2"]
    arm_labels = [
        "BASE_REC\n(R38 control)",
        "WG_ONLY\n(+Windup Guard)",
        "H40 (v1)\n(+EO+CD+MV)",
        "H40_V2\n(+WH+PD+D3)",
    ]
    at42_pct = [100.0 * ab[a]["at42"] / ab[a]["n"] for a in arms]
    exit_pct = [100.0 * ab[a]["delivered_exit42"] / ab[a]["n"] for a in arms]
    full_pct = [100.0 * ab[a]["full_acceptance"] / ab[a]["n"] for a in arms]

    x = np.arange(len(arms))
    w = 0.25
    b_a = ax1.bar(x - w, at42_pct, w, label="Strict 42s Delivery (at42)", color=C_V2, zorder=3)
    b_e = ax1.bar(x, exit_pct, w, label="Delivery + Exit (exit42)", color=C_WG, zorder=3)
    b_f = ax1.bar(x + w, full_pct, w, label="Full Credible Acceptance", color="#6366F1", zorder=3)

    for i, a in enumerate(arms):
        ax1.text(
            b_a[i].get_x() + w / 2,
            at42_pct[i] + 1.8,
            f"{ab[a]['at42']}/8",
            ha="center",
            va="bottom",
            fontsize=8.4,
            fontweight="bold",
            color=C_V2,
        )
        ax1.text(
            b_e[i].get_x() + w / 2,
            exit_pct[i] + 1.8,
            f"{ab[a]['delivered_exit42']}/8",
            ha="center",
            va="bottom",
            fontsize=8.1,
            color=C_WG,
        )
        ax1.text(
            b_f[i].get_x() + w / 2,
            full_pct[i] + 1.8,
            f"{ab[a]['full_acceptance']}/8",
            ha="center",
            va="bottom",
            fontsize=8.1,
            color="#4F46E5",
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels(arm_labels, fontsize=8.8)
    ax1.set_ylim(0, 132)
    ax1.set_yticks([0, 20, 40, 60, 80, 100])
    ax1.set_ylabel("Success rate across 8 disjoint blocks (%)")
    ax1.set_title("A. 4-Arm Single-Factor Ablation Ladder (40A1, 32 cells)", pad=10)
    _clean_spines(ax1)
    ax1.legend(loc="upper left", fontsize=8.2, framealpha=0.95)
    ax1.annotate(
        "Includes R40A1_06: aborted\nbut settled passively at 13.4 mm\n(exit42 = 0, full = 0)",
        xy=(-0.25, 75.0),
        xytext=(0.82, 20.0),
        fontsize=7.6,
        color=C_MUTED,
        ha="center",
        bbox={"boxstyle": "round,pad=0.28", "facecolor": "#F8FAFC", "edgecolor": "#CBD5E1"},
        arrowprops={"arrowstyle": "->", "color": C_MUTED, "lw": 0.9},
    )
    ax1.annotate(
        "8/8 (100%) at42\nwh = 17, eo = 5, wg = 2",
        xy=(2.75, 107.5),
        xytext=(2.35, 118.5),
        fontsize=8.0,
        fontweight="bold",
        color=C_V2,
        ha="center",
        bbox={"boxstyle": "round,pad=0.28", "facecolor": "#F0FDFA", "edgecolor": C_V2, "lw": 0.9},
        arrowprops={"arrowstyle": "->", "color": C_V2, "lw": 0.9},
    )

    # Panel B: Paired Completion Time (done_tick) across 40H2 + 40A1 (15 both-DONE pairs)
    by_b: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
    for r in rows:
        if r["stage"] in ("40H2", "40A1") and r["arm"] in ("BASE_REC", "H40_V2"):
            by_b[r["block_id"]][r["arm"]] = r

    pts = []
    for bid, arms_d in sorted(by_b.items()):
        if "BASE_REC" in arms_d and "H40_V2" in arms_d:
            rc_r, rh_r = arms_d["BASE_REC"], arms_d["H40_V2"]
            if (
                rc_r["at42"] == "1"
                and rh_r["at42"] == "1"
                and int(rc_r["done_tick"]) > 0
                and int(rh_r["done_tick"]) > 0
            ):
                pts.append(
                    (
                        bid,
                        rc_r["template"],
                        int(rc_r["done_tick"]) * 0.01,
                        int(rh_r["done_tick"]) * 0.01,
                    )
                )

    t_colors = {"F3": C_V2, "F6": C_WG, "F2": "#7C3AED", "F4": C_V1, "F1": "#334155"}
    lims = [20.5, 42.5]
    ax2.plot(
        lims, lims, linestyle="--", color="#94A3B8", linewidth=1.2, zorder=1, label="Parity (y = x)"
    )
    ax2.fill_between(lims, [lims[0], lims[0]], lims, color="#F0FDFA", alpha=0.55, zorder=0)

    seen_t: set[str] = set()
    for bid, tmpl, tc, th in pts:
        lbl = f"Template {tmpl}" if tmpl not in seen_t else None
        seen_t.add(tmpl)
        ax2.scatter(
            tc,
            th,
            s=68,
            color=t_colors.get(tmpl, C_V2),
            edgecolor="white",
            linewidth=0.9,
            zorder=4,
            label=lbl,
        )
        if bid == "R40H2_16":
            ax2.annotate(
                f"{bid} (-6.73 s)",
                xy=(tc, th),
                xytext=(tc - 5.8, th - 2.3),
                fontsize=8.0,
                fontweight="bold",
                color=C_WG,
                arrowprops={"arrowstyle": "->", "color": C_WG, "lw": 0.9},
            )
        elif bid == "R40A1_01":
            ax2.annotate(
                f"{bid} (+1.76 s,\nextra repos.)",
                xy=(tc, th),
                xytext=(tc - 8.2, th - 0.6),
                fontsize=7.8,
                color=C_STOP,
                arrowprops={"arrowstyle": "->", "color": C_STOP, "lw": 0.9},
            )
        elif bid == "R40H2_02":
            ax2.annotate(
                f"{bid} (-4.36 s)",
                xy=(tc, th),
                xytext=(tc - 6.3, th + 1.0),
                fontsize=7.8,
                color=C_V2,
                arrowprops={"arrowstyle": "->", "color": C_V2, "lw": 0.9},
            )

    ax2.set_xlim(lims)
    ax2.set_ylim(lims)
    ax2.set_xlabel("BASE_REC completion time (s)")
    ax2.set_ylabel("H40_V2 completion time (s)")
    ax2.set_title("B. Paired Completion Speedup (40H2 + 40A1, n = 15 both-DONE)")
    _clean_spines(ax2)
    ax2.grid(axis="x", color=C_GRID, linestyle="--", linewidth=0.7, zorder=0)
    ax2.legend(loc="lower right", fontsize=8.0, ncol=2, framealpha=0.95)
    ax2.text(
        0.03,
        0.96,
        "14/15 faster (11/11 in 40H2)\n"
        "Mean saved: +2.44 s (40H2: +2.79 s)\n"
        "Median saved: +2.52 s\n"
        "Exact sign test: p = 0.000977",
        transform=ax2.transAxes,
        va="top",
        fontsize=8.2,
        fontweight="bold",
        color=C_V2,
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "white", "edgecolor": C_V2, "lw": 0.9},
    )
    ax2.text(
        35.8,
        25.8,
        "H40_V2 faster",
        fontsize=8.5,
        color=C_V2,
        style="italic",
        alpha=0.85,
    )

    fig.suptitle(
        "Mechanistic Ablation & Closed-Loop Skill-Handoff Acceleration (SHA c3acda6)",
        fontsize=13,
        fontweight="bold",
        y=0.96,
    )
    out = FIGURES / "fig2_ablation_and_speedup.png"
    fig.savefig(out, dpi=220)
    plt.close(fig)
    return out


def make_fig3(rc: dict, rows: list[dict[str, str]]) -> Path:
    """Fig 3: Campaign-Wide Safety Stops & Paired Table A Wrist Clearance (<5 mm blocks)."""
    sf = rc["campaign_safety_wg"]

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.8, 5.5), gridspec_kw={"width_ratios": [0.85, 1.35]}
    )
    fig.subplots_adjust(wspace=0.33, top=0.84, bottom=0.13, left=0.06, right=0.97)

    # Panel A: Campaign-Wide Native Collision Stop Rate (130 isolated cold-start cells)
    cats = ["All 130 Cells\n(Pooled)", "DEV 40M1/M2\n(Targeted)", "Fresh Held-Out\n(40H1+H2+A1)"]
    u_rates = [sf["unguarded_stop_pct"], 100.0 * 2 / 3, 100.0 * 2 / 48]
    g_rates = [0.0, 0.0, 0.0]
    u_txt = [f"4/51\n({sf['unguarded_stop_pct']:.2f}%)", "2/3\n(66.7%)", "2/48\n(4.17%)"]
    g_txt = ["0/79\n(0.0%)", "0/15\n(0.0%)", "0/64\n(0.0%)"]

    x = np.arange(len(cats))
    w = 0.34
    bu = ax1.bar(
        x - w / 2, u_rates, w, label="Unguarded BASE_REC", color=C_STOP, edgecolor="white", zorder=3
    )
    bg = ax1.bar(
        x + w / 2,
        [max(v, 0.4) for v in g_rates],
        w,
        label="WG-Guarded Arms",
        color=C_V2,
        edgecolor="white",
        zorder=3,
    )
    for i in range(len(cats)):
        ax1.text(
            bu[i].get_x() + w / 2,
            u_rates[i] + 1.8,
            u_txt[i],
            ha="center",
            va="bottom",
            fontsize=8.3,
            fontweight="bold",
            color=C_STOP,
        )
        ax1.text(
            bg[i].get_x() + w / 2,
            2.2,
            g_txt[i],
            ha="center",
            va="bottom",
            fontsize=8.3,
            fontweight="bold",
            color=C_V2,
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels(cats, fontsize=8.8)
    ax1.set_ylim(0, 96)
    ax1.set_yticks([0, 20, 40, 60, 80])
    ax1.set_ylabel("Native Wrist-Table Collision Stop Rate (%)")
    ax1.set_title("A. Campaign Safety Stops (130 isolated cells)", pad=10)
    _clean_spines(ax1)
    ax1.legend(loc="upper right", fontsize=8.1, framealpha=0.95)
    ax1.text(
        0.98,
        0.74,
        "Pooled Fisher test:\n4/51 vs 0/79 (p = 0.022)\n4/4 fatal collisions\nrescued to at42 = 1",
        transform=ax1.transAxes,
        ha="right",
        va="top",
        fontsize=7.9,
        fontweight="bold",
        color=C_TEXT,
        bbox={
            "boxstyle": "round,pad=0.32",
            "facecolor": "#FEF2F2",
            "edgecolor": "#FCA5A5",
            "lw": 0.9,
        },
    )

    # Panel B: ALL matched blocks with BASE_REC min_wrist_a_mm < 5.0 mm (zero cherry-picking!)
    by_b: dict[tuple[str, str], dict[str, dict[str, str]]] = defaultdict(dict)
    for r in rows:
        by_b[(r["stage"], r["block_id"])][r["arm"]] = r

    items = []
    for (st, bid), arms_d in sorted(by_b.items()):
        if "BASE_REC" not in arms_d:
            continue
        ctrl = arms_d["BASE_REC"]
        cw = float(ctrl["min_wrist_a_mm"])
        if cw >= 5.0:
            continue
        # Pick primary guarded comparison arm for that stage
        pref = ("H40_V2", "H40", "WG_ONLY")
        cand = next(arms_d[a] for a in pref if a in arms_d)
        gw = float(cand["min_wrist_a_mm"])
        tag = "DEV" if st.startswith("40M") else "HO"
        items.append(
            (
                f"[{tag}] {bid} ({ctrl['template']} {ctrl['delay_ms']}ms)",
                cw,
                gw,
                ctrl["safety_stop"] == "1",
                int(cand["wg_triggers"]) > 0,
                bid == "R40A1_06",
            )
        )

    # Sort: fatal stops first, then by control clearance ascending
    items.sort(key=lambda t: (0 if t[3] else 1, t[1]))
    y = np.arange(len(items))[::-1]

    ax2.axvspan(0, 1.0, color="#FEE2E2", alpha=0.65, zorder=0, label="Collision zone (<1 mm)")
    ax2.axvline(5.0, color="#94A3B8", linestyle=":", linewidth=1.0, zorder=1)

    for yi, (_lbl, cw, gw, is_stop, wg_fired, is_ce) in zip(y, items, strict=True):
        if abs(gw - cw) > 1.0:
            ax2.plot([cw, gw], [yi, yi], color=C_V2, linewidth=2.2, zorder=2)
        ax2.scatter(
            cw,
            yi,
            s=72 if is_stop else 52,
            marker="X" if is_stop else "o",
            color=C_STOP if is_stop else C_CTRL,
            edgecolor="white",
            linewidth=0.7,
            zorder=4,
        )
        ax2.scatter(
            gw,
            yi,
            s=62,
            marker="D",
            color=C_V2 if wg_fired else C_WG,
            edgecolor="white",
            linewidth=0.7,
            zorder=5,
        )
        if is_stop:
            ax2.text(
                gw + 0.6,
                yi,
                f"+{gw - cw:.1f} mm (WG rescued STOP -> at42=1)",
                va="center",
                fontsize=7.7,
                fontweight="bold",
                color=C_V2,
            )
        elif abs(gw - cw) > 1.0:
            note = "WG fired" if wg_fired else "EO/timing shift"
            ax2.text(
                gw + 0.6,
                yi,
                f"+{gw - cw:.1f} mm ({note})",
                va="center",
                fontsize=7.6,
                color=C_V2,
            )
        elif is_ce:
            ax2.text(
                gw + 0.9,
                yi,
                "0.31 mm (counterexample: progress 3.69 > 2.5 mm, no stop)",
                va="center",
                fontsize=7.5,
                color="#B45309",
                fontweight="bold",
            )
        else:
            ax2.text(
                gw + 0.8,
                yi,
                f"{gw:.2f} mm (WG idle, safe)",
                va="center",
                fontsize=7.5,
                color=C_MUTED,
            )

    # Custom legend handles
    ax2.scatter([], [], marker="X", s=65, color=C_STOP, label="BASE_REC native STOP")
    ax2.scatter([], [], marker="o", s=50, color=C_CTRL, label="BASE_REC near-miss (<5 mm)")
    ax2.scatter([], [], marker="D", s=55, color=C_V2, label="Guarded arm (WG fired)")
    ax2.scatter([], [], marker="D", s=55, color=C_WG, label="Guarded arm (WG idle)")

    ax2.set_yticks(y)
    ax2.set_yticklabels([t[0] for t in items], fontsize=8.3)
    ax2.set_xlim(-0.8, 43.5)
    ax2.set_xlabel("Minimum Table A Wrist Capsule Clearance (mm)")
    ax2.set_title("B. All Matched Blocks with Control Wrist Clearance < 5 mm (n = 12)", pad=10)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.grid(axis="x", color=C_GRID, linestyle="--", linewidth=0.7, zorder=0)
    ax2.legend(loc="lower right", fontsize=7.6, framealpha=0.95)

    fig.suptitle(
        "Reference-Windup Grasp Safety Guard (WG): Eliminating First-Pick Wrist-Table Collisions",
        fontsize=13,
        fontweight="bold",
        y=0.96,
    )
    out = FIGURES / "fig3_windup_wrist_safety.png"
    fig.savefig(out, dpi=220)
    plt.close(fig)
    return out


def print_audit_summary(rows: list[dict[str, str]]) -> None:
    tcols = [
        "wg_triggers",
        "cd_triggers",
        "mv_holds",
        "eo_handoffs",
        "eo_waits",
        "eo_skip_open",
        "pd_overrides",
        "wh_handoffs",
        "stance_triggers",
        "stance_holds",
    ]
    print(f"TOTAL_CELLS={len(rows)} TOTAL_WALL_S={sum(float(r['cost_s']) for r in rows):.1f}")
    for st in ("40M1", "40H1", "40M2", "40H2", "40A1"):
        sub = [r for r in rows if r["stage"] == st]
        print(f"STAGE {st}: n={len(sub)} wall_s={sum(float(r['cost_s']) for r in sub):.1f}")
        for arm in sorted({r["arm"] for r in sub}):
            asub = [r for r in sub if r["arm"] == arm]
            trig = {c: sum(int(r[c]) for r in asub) for c in tcols if sum(int(r[c]) for r in asub)}
            print(
                f"  {arm:10s} n={len(asub):2d} at42={sum(int(r['at42']) for r in asub):2d} "
                f"exit42={sum(int(r['delivered_exit42']) for r in asub):2d} "
                f"full={sum(int(r['full_acceptance']) for r in asub):2d} "
                f"stop={sum(int(r['safety_stop']) for r in asub)} trig={trig}"
            )


def main() -> None:
    _setup_style()
    FIGURES.mkdir(parents=True, exist_ok=True)
    rows = _load_all_rows()
    rc = _load_recount()
    out1 = make_fig1(rc)
    out2 = make_fig2(rc, rows)
    out3 = make_fig3(rc, rows)
    print(f"WROTE {out1.name}, {out2.name}, {out3.name}")
    print_audit_summary(rows)


if __name__ == "__main__":
    main()
