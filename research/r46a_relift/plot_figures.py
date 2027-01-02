"""Generate publication-quality figures for R46-A6 offline re-lift & retract-dip audit."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = REPO_ROOT / "reports" / "r46a_relift"
FIG_DIR = REPORT_DIR / "figures"

# Okabe-Ito colorblind-safe palette
C_BLUE = "#0072B2"
C_ORANGE = "#E69F00"
C_VERM = "#D55E00"
C_GREEN = "#009E73"
C_SKY = "#56B4E9"
C_PURPLE = "#CC79A7"
C_GRAY = "#6E7781"
C_DARK = "#1F2328"


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _style() -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 9.5,
            "axes.titlesize": 10.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 9.5,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.28,
            "grid.linestyle": "--",
            "legend.frameon": True,
            "legend.facecolor": "white",
            "legend.edgecolor": "#D0D7DE",
            "figure.facecolor": "white",
            "axes.facecolor": "white",
        }
    )


def make_fig1() -> Path:
    lb = _read_csv(REPORT_DIR / "loss_budget.csv")
    sc = _read_csv(REPORT_DIR / "score_only.csv")
    sd = _read_csv(REPORT_DIR / "sync_draft_candidates.csv")
    a62 = json.loads((REPORT_DIR / "a62_summary.json").read_text(encoding="utf-8"))

    lb_all = {
        r["split"]: r for r in lb if r["group_kind"] == "all_relifted" and r["group_value"] == "all"
    }
    draft_rids = {r["run_id"] for r in sd}

    fig, axes = plt.subplots(1, 3, figsize=(17.2, 5.5), dpi=220)
    fig.subplots_adjust(left=0.095, right=0.985, top=0.84, bottom=0.14, wspace=0.27)
    fig.suptitle(
        "R46-A6 (Offline, 0 New Physics): Post-Relift Loss Budget, W_entry Falsification & LIFT_handoff Opportunity",
        fontsize=12.0,
        fontweight="bold",
        color=C_DARK,
        y=0.955,
    )

    # --- Panel A: Post-relift stage medians (G2 vs M) ---
    ax = axes[0]
    stages = [
        ("True Relift ->\nCHECK_ALIGN_B\n(Cmd #2 polish)", "true_relift_to_check_align_med_ms"),
        ("CHECK_ALIGN_B\n-> PRE_PLACE\n(wait)", "check_align_to_pre_place_med_ms"),
        ("PRE_PLACE ->\nDESCEND_PLACE\n(XY align)", "pre_place_to_dp_med_ms"),
        ("DESCEND_PLACE\n-> Last Open\n(descent)", "dp_to_open_med_ms"),
    ]
    y = np.arange(len(stages))
    h = 0.34
    g2_vals = [float(lb_all["dev_r44_g2"][k]) for _, k in stages]
    m_vals = [float(lb_all["retro_r45_m"][k]) for _, k in stages]

    b1 = ax.barh(y - h / 2, g2_vals, height=h, color=C_BLUE, label="Dev R44 G2 V (n=112)")
    b2 = ax.barh(y + h / 2, m_vals, height=h, color=C_ORANGE, label="Retro R45 M V (n=74)")
    ax.set_yticks(y)
    ax.set_yticklabels([s[0] for s in stages], fontsize=8.5)
    ax.invert_yaxis()
    ax.set_xlabel("Median stage duration (ms)")
    ax.set_title("A. Post-Relift Stage Time Budget (A6.1)")
    ax.set_xlim(0, 2380)

    for bars in (b1, b2):
        for bar in bars:
            w = bar.get_width()
            ax.text(
                w + 30,
                bar.get_y() + bar.get_height() / 2,
                f"{w:.0f} ms",
                va="center",
                ha="left",
                fontsize=8.0,
                color=C_DARK,
            )

    # Highlight Cmd #2 polish row
    ax.axhspan(-0.46, 0.46, color=C_GREEN, alpha=0.10, zorder=0)
    ax.text(
        1120,
        0.02,
        "201/201 (100%) run 2 lift cmds;\nLIFT_handoff saves 470-520 ms",
        fontsize=7.9,
        color="#006B4E",
        va="center",
        bbox=dict(boxstyle="round,pad=0.3", fc="#E8F7F1", ec=C_GREEN, lw=0.8),
    )
    ax.legend(loc="center right", bbox_to_anchor=(0.99, 0.62), fontsize=8.2)

    # --- Panel B: W_entry vs LIFT_handoff across SL 240 ---
    ax = axes[1]
    cats = [
        "Accepted cmds\nchanged",
        "at42 rescue\nceiling (fail)",
        "Exposed\nat42=1",
        "J rescue\nceiling",
    ]
    x = np.arange(len(cats))
    w_bar = 0.20

    g2_w = a62["splits"]["dev_r44_g2"]["W_entry"]
    m_w = a62["splits"]["retro_r45_m"]["W_entry"]
    g2_l = a62["splits"]["dev_r44_g2"]["LIFT_handoff"]
    m_l = a62["splits"]["retro_r45_m"]["LIFT_handoff"]

    vals_w_g2 = [
        g2_w["accepted_cmds_changed"],
        g2_w["potential_rescue_at42"],
        g2_w["exposed_success_at42"],
        g2_w["potential_rescue_J"],
    ]
    vals_w_m = [
        m_w["accepted_cmds_changed"],
        m_w["potential_rescue_at42"],
        m_w["exposed_success_at42"],
        m_w["potential_rescue_J"],
    ]
    vals_l_g2 = [
        g2_l["accepted_cmds_changed"],
        g2_l["potential_rescue_at42"],
        g2_l["exposed_success_at42"],
        g2_l["potential_rescue_J"],
    ]
    vals_l_m = [
        m_l["accepted_cmds_changed"],
        m_l["potential_rescue_at42"],
        m_l["exposed_success_at42"],
        m_l["potential_rescue_J"],
    ]

    r1 = ax.bar(
        x - 1.5 * w_bar,
        vals_w_g2,
        w_bar,
        color="#B8C0CC",
        edgecolor=C_DARK,
        lw=0.6,
        label="W_entry (G2, 144)",
    )
    r2 = ax.bar(
        x - 0.5 * w_bar,
        vals_w_m,
        w_bar,
        color="#7C8794",
        edgecolor=C_DARK,
        lw=0.6,
        label="W_entry (M, 96)",
    )
    r3 = ax.bar(
        x + 0.5 * w_bar,
        vals_l_g2,
        w_bar,
        color=C_BLUE,
        edgecolor=C_DARK,
        lw=0.6,
        label="LIFT_handoff (G2, 144)",
    )
    r4 = ax.bar(
        x + 1.5 * w_bar,
        vals_l_m,
        w_bar,
        color=C_GREEN,
        edgecolor=C_DARK,
        lw=0.6,
        label="LIFT_handoff (M, 96)",
    )

    for bars in (r1, r2, r3, r4):
        for bar in bars:
            hv = int(bar.get_height())
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                hv + 1.3,
                str(hv),
                ha="center",
                va="bottom",
                fontsize=7.8,
                color=C_DARK,
            )

    ax.set_xticks(x)
    ax.set_xticklabels(cats, fontsize=8.4)
    ax.set_ylabel("Count of independent V sources")
    ax.set_ylim(0, 108)
    ax.set_title("B. W_entry (Falsified) vs LIFT_handoff (SL 240)")
    ax.legend(loc="upper right", fontsize=7.8, ncol=1)
    ax.text(
        0.02,
        0.97,
        "SL 240 at42 ceiling:\n"
        "  W_entry: 3/240 (+1.25 pp) [REJECT]\n"
        "  LIFT_handoff: 15/240 (+6.25 pp)\n"
        "  GT lifted OK: 123/123 (100%) | Parity: 260/260",
        transform=ax.transAxes,
        va="top",
        ha="left",
        fontsize=7.6,
        bbox=dict(boxstyle="round,pad=0.32", fc="#F6F8FA", ec="#B8C0CC", lw=0.8),
    )

    # --- Panel C: LIFT_handoff timing vs banked GT lift duration on 123 triggered runs ---
    ax = axes[2]
    trig = [r for r in sc if int(r["lift_handoff_accepted_changed"]) == 1]

    sl_exp_x, sl_exp_y = [], []
    t_exp_x, t_exp_y = [], []
    resc_x, resc_y = [], []
    draft_x, draft_y = [], []

    for r in trig:
        t_s = int(r["lift_handoff_tick"]) / 100.0
        dur = float(r["lift_handoff_gt_lift_dur_so_far_ms"])
        if r["run_id"] in draft_rids:
            draft_x.append(t_s)
            draft_y.append(dur)
        if int(r["lift_handoff_potential_rescue_at42"]) == 1:
            resc_x.append(t_s)
            resc_y.append(dur)
        elif r["split"] == "retro_r45_t":
            t_exp_x.append(t_s)
            t_exp_y.append(dur)
        else:
            sl_exp_x.append(t_s)
            sl_exp_y.append(dur)

    ax.scatter(
        sl_exp_x,
        sl_exp_y,
        s=30,
        c=C_SKY,
        alpha=0.80,
        edgecolors=C_BLUE,
        lw=0.6,
        label=f"SL at42=1 exposed (n={len(sl_exp_x)})",
        zorder=2,
    )
    ax.scatter(
        t_exp_x,
        t_exp_y,
        s=36,
        c=C_PURPLE,
        alpha=0.85,
        marker="s",
        edgecolors=C_DARK,
        lw=0.6,
        label=f"T at42=1 exposed (n={len(t_exp_x)})",
        zorder=3,
    )
    ax.scatter(
        resc_x,
        resc_y,
        s=58,
        c=C_VERM,
        alpha=0.95,
        marker="D",
        edgecolors=C_DARK,
        lw=0.8,
        label=f"SL at42=0 rescue ceiling (n={len(resc_x)})",
        zorder=4,
    )
    ax.scatter(
        draft_x,
        draft_y,
        s=135,
        facecolors="none",
        edgecolors=C_DARK,
        marker="o",
        lw=1.4,
        label="In 12x2 draft (10 trig + 2 ctrl)",
        zorder=5,
    )

    ax.axvline(36.5, color=C_GRAY, linestyle="--", lw=1.1)
    ax.text(
        36.68,
        380,
        "Pre-outcome draft\nstratum cut (36.5 s)",
        fontsize=7.6,
        color=C_GRAY,
        va="top",
        ha="left",
    )
    ax.set_xlabel("LIFT_handoff trigger time (s from task start)")
    ax.set_ylabel("Continuous GT true lift already banked (ms)")
    ax.set_title("C. Banked True Lift at Handoff (n=123)")
    ax.set_xlim(25.2, 41.2)
    ax.set_ylim(185, 390)
    ax.legend(loc="lower left", fontsize=7.6)

    out = FIG_DIR / "fig1_r46a6_loss_budget_and_a62_candidates.png"
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=220)
    plt.close(fig)
    return out


def make_fig2() -> Path:
    re = _read_csv(REPORT_DIR / "retract_events.csv")
    a63 = json.loads((REPORT_DIR / "a63_retract_summary.json").read_text(encoding="utf-8"))

    fig, axes = plt.subplots(1, 2, figsize=(15.6, 5.6), dpi=220)
    fig.subplots_adjust(left=0.06, right=0.985, top=0.84, bottom=0.14, wspace=0.25)
    fig.suptitle(
        "R46-A6.3 (Offline Retract-Dip Audit): Half-Open Spike Rates & 3D x5_link6 Capsule-to-Cube OBB Clearance",
        fontsize=11.8,
        fontweight="bold",
        color=C_DARK,
        y=0.955,
    )

    # --- Panel A: Half-open non-pad spike rate by dip_500 bin ---
    ax = axes[0]
    bins = ["<=1mm", "1-3mm", "3-6mm", ">6mm"]
    bin_labels = ["<= 1 mm", "1 - 3 mm", "3 - 6 mm", "> 6 mm"]
    x = np.arange(len(bins))
    w = 0.25

    m_bins = a63["cohorts"]["r45_m_all"]["bins_500"]
    g_bins = a63["cohorts"]["r44_g2_v"]["bins_500"]

    m_r200 = [100.0 * m_bins[b]["spike_200"] / m_bins[b]["n"] for b in bins]
    m_r500 = [100.0 * m_bins[b]["spike_500"] / m_bins[b]["n"] for b in bins]
    g_r500 = [100.0 * g_bins[b]["spike_500"] / g_bins[b]["n"] for b in bins]

    b1 = ax.bar(
        x - w, m_r200, w, color=C_SKY, edgecolor=C_DARK, lw=0.6, label="R45 M [0,200) ms (n=235)"
    )
    b2 = ax.bar(
        x, m_r500, w, color=C_BLUE, edgecolor=C_DARK, lw=0.6, label="R45 M [0,min(500,rem)) (n=235)"
    )
    b3 = ax.bar(
        x + w,
        g_r500,
        w,
        color=C_ORANGE,
        edgecolor=C_DARK,
        lw=0.6,
        label="R44 G2 V [0,min(500,rem)) (n=119)",
    )

    for bars, bdict, key in (
        (b1, m_bins, "spike_200"),
        (b2, m_bins, "spike_500"),
        (b3, g_bins, "spike_500"),
    ):
        for bar, bname in zip(bars, bins, strict=True):
            hv = bar.get_height()
            k = bdict[bname][key]
            n = bdict[bname]["n"]
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                hv + 1.6,
                f"{k}/{n}",
                ha="center",
                va="bottom",
                fontsize=7.6,
                color=C_DARK,
            )

    ax.set_xticks(x)
    ax.set_xticklabels(bin_labels)
    ax.set_xlabel("Max EE Z dip in half-open [0, min(500 ms, rem_42s)) window")
    ax.set_ylabel("Non-pad speed-spike rate (%)")
    ax.set_ylim(0, 96)
    ax.set_title("A. Half-Open Non-Pad Spike Rate by Retract Dip")
    ax.legend(loc="upper left", fontsize=8.0)
    ax.text(
        0.02,
        0.72,
        "Key A6.3 caveats:\n"
        "• Interpolator ref_z dip = 0.0 mm everywhere\n"
        "• M within-block paired (n=22): 7 vs 1 (p=0.0703)\n"
        "• Frozen V late tail (up>41.3s): 5/5 at42=1 (0 fail)\n"
        "• No MuJoCo contact-pair impulse logged -> unconfirmed",
        transform=ax.transAxes,
        va="top",
        ha="left",
        fontsize=7.8,
        bbox=dict(boxstyle="round,pad=0.35", fc="#FFF8E8", ec=C_ORANGE, lw=0.8),
    )

    # --- Panel B: 3D x5_link6 capsule-to-cube OBB clearance vs dip_500_mm ---
    ax = axes[1]
    m_up = [r for r in re if r["cohort"] == "r45_m_all" and int(r["has_up_before_42"]) == 1]

    ns_x, ns_y, sp_x, sp_y = [], [], [], []
    for r in m_up:
        dx = float(r["dip_500_mm"])
        cy = float(r["min_l6_clear_lag1_500_mm"])
        if cy > 8.0:
            continue
        if int(r["nonpad_spike_500"]) == 1:
            sp_x.append(dx)
            sp_y.append(cy)
        else:
            ns_x.append(dx)
            ns_y.append(cy)

    ax.scatter(
        ns_x,
        ns_y,
        s=22,
        c="#A8B3BE",
        alpha=0.60,
        marker="o",
        label="M non-spike (115 overlap <=2mm)",
        zorder=1,
    )
    ax.scatter(
        sp_x,
        sp_y,
        s=30,
        c=C_SKY,
        alpha=0.75,
        marker="^",
        edgecolors=C_BLUE,
        lw=0.4,
        label="M non-pad spike (57/58 <=0mm)",
        zorder=2,
    )

    ax.axhline(0.0, color=C_VERM, linestyle="--", lw=1.0, zorder=1)
    ax.axvline(3.0, color=C_GRAY, linestyle=":", lw=1.0, zorder=1)
    ax.text(
        12.2, 0.18, "0 mm capsule-OBB overlap", fontsize=7.6, color=C_VERM, ha="right", va="bottom"
    )
    ax.text(3.15, 5.7, "3 mm dip", fontsize=7.6, color=C_GRAY, ha="left", va="top")

    # Highlight key focus cases, counterexample D_15 V, and frozen-V high-dip successes
    lookup = {(r["block_id"], r["arm"]): r for r in re}
    highlights = [
        (("R45_M_011", "V_DS"), "M_011 V_DS\n(fail, dip 6.5)", C_VERM, "D", (5.45, 0.95)),
        (("R45_M_014", "V_DS"), "M_014 V_DS\n(fail, dip 0.0!)", C_VERM, "D", (0.55, -3.55)),
        (("R45_M_026", "V_DS"), "M_026/029/086\n(all dip <=1.6 mm)", C_VERM, "D", (1.65, 2.3)),
        (("R45_D_15", "V_Cap2"), "D_15 V_Cap2\n(fail, dip 7.6)", C_VERM, "D", (8.2, -3.45)),
        (
            ("R45_D_15", "V"),
            "D_15 V [COUNTEREX.]\n(at42=1, dip 4.7, 107mm/s)",
            C_GREEN,
            "*",
            (3.65, -3.75),
        ),
        (("R45_M_075", "V"), "M_075 V\n(J=1, dip 10.8)", C_BLUE, "s", (9.45, 1.35)),
        (("R45_M_001", "V"), "M_001 V\n(J=1, dip 8.4)", C_BLUE, "s", (8.1, 3.2)),
    ]

    # Plot M_029 V_DS & M_086 V_Cap2 markers too
    for key in (("R45_M_029", "V_DS"), ("R45_M_086", "V_Cap2")):
        r = lookup[key]
        ax.scatter(
            [float(r["dip_500_mm"])],
            [float(r["min_l6_clear_lag1_500_mm"])],
            s=52,
            c=C_VERM,
            marker="D",
            edgecolors=C_DARK,
            lw=0.8,
            zorder=5,
        )

    for key, lbl, col, mk, xytext in highlights:
        r = lookup[key]
        px = float(r["dip_500_mm"])
        py = float(r["min_l6_clear_lag1_500_mm"])
        sz = 120 if mk == "*" else 56
        ax.scatter([px], [py], s=sz, c=col, marker=mk, edgecolors=C_DARK, lw=0.85, zorder=6)
        ax.annotate(
            lbl,
            xy=(px, py),
            xytext=xytext,
            fontsize=7.5,
            fontweight="bold" if col == C_GREEN else "normal",
            color=col if col != C_SKY else C_DARK,
            bbox=dict(boxstyle="round,pad=0.22", fc="white", ec=col, alpha=0.92, lw=0.75),
            arrowprops=dict(arrowstyle="->", color=col, lw=0.85, shrinkA=2, shrinkB=4),
            zorder=7,
        )

    ax.set_xlabel("Max EE Z dip in [0, min(500 ms, rem_42s)) (mm)")
    ax.set_ylabel("Min 3D x5_link6 capsule-to-cube OBB clearance, lag1 (mm)")
    ax.set_xlim(-0.5, 12.6)
    ax.set_ylim(-4.4, 6.2)
    ax.set_title("B. 3D Capsule-to-Cube OBB Clearance vs Dip (M + D_15)")
    ax.legend(loc="upper right", fontsize=7.6)

    out = FIG_DIR / "fig2_r46a6_a63_retract_3d_geometry.png"
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=220)
    plt.close(fig)
    return out


def make_fig3() -> Path:
    ls = _read_csv(REPORT_DIR / "lift_state_audit.csv")
    uf = _read_csv(REPORT_DIR / "uncovered_relift_fails.csv")
    deep = json.loads((REPORT_DIR / "a64_deep_audit.json").read_text(encoding="utf-8"))

    fig, axes = plt.subplots(1, 2, figsize=(15.8, 5.5), dpi=220)
    fig.subplots_adjust(left=0.065, right=0.985, top=0.84, bottom=0.14, wspace=0.27)
    fig.suptitle(
        "R46-A6 Deep Physical Closure (0 New Physics): LIFT_handoff 3D Margins & Full 37-Failure Anatomy",
        fontsize=11.8,
        fontweight="bold",
        color=C_DARK,
        y=0.955,
    )

    # --- Panel A: PRE_PLACE vertical delta inversion & cube speed (LIFT_handoff vs Orig V CA) ---
    ax = axes[0]
    dz_h = [float(r["pre_place_dz_handoff_mm"]) for r in ls]
    spd_h = [float(r["cube_spd_handoff_mm_s"]) for r in ls]
    dz_ca = [float(r["pre_place_dz_orig_ca_mm"]) for r in ls]
    spd_ca = [float(r["cube_spd_orig_ca_mm_s"]) for r in ls]
    is_r = [int(r["is_rescue_candidate"]) == 1 for r in ls]

    ax.scatter(
        [d for d, f in zip(dz_ca, is_r, strict=True) if not f],
        [s for s, f in zip(spd_ca, is_r, strict=True) if not f],
        s=28,
        c="#B8C0CC",
        alpha=0.75,
        marker="o",
        edgecolors=C_GRAY,
        lw=0.5,
        label="Orig V at CHECK_ALIGN_B (108 exposed)",
        zorder=2,
    )
    ax.scatter(
        [d for d, f in zip(dz_ca, is_r, strict=True) if f],
        [s for s, f in zip(spd_ca, is_r, strict=True) if f],
        s=48,
        c=C_ORANGE,
        alpha=0.9,
        marker="D",
        edgecolors=C_DARK,
        lw=0.7,
        label="Orig V at CHECK_ALIGN_B (15 rescues)",
        zorder=3,
    )
    ax.scatter(
        [d for d, f in zip(dz_h, is_r, strict=True) if not f],
        [s for s, f in zip(spd_h, is_r, strict=True) if not f],
        s=30,
        c=C_SKY,
        alpha=0.80,
        marker="o",
        edgecolors=C_BLUE,
        lw=0.55,
        label="LIFT_handoff entry (108 exposed)",
        zorder=4,
    )
    ax.scatter(
        [d for d, f in zip(dz_h, is_r, strict=True) if f],
        [s for s, f in zip(spd_h, is_r, strict=True) if f],
        s=56,
        c=C_GREEN,
        alpha=0.95,
        marker="D",
        edgecolors=C_DARK,
        lw=0.8,
        label="LIFT_handoff entry (15 rescues)",
        zorder=5,
    )

    ax.axvline(0.0, color=C_VERM, linestyle="--", lw=1.1, zorder=1)
    ax.text(
        -0.5,
        24.4,
        "<- PRE_PLACE moves DOWN\n    (Orig V: 123/123)",
        fontsize=8.0,
        color=C_VERM,
        ha="right",
        va="top",
    )
    ax.text(
        0.5,
        24.4,
        "PRE_PLACE moves UP ->\n(LIFT_handoff: 123/123)",
        fontsize=8.0,
        color="#006B4E",
        ha="left",
        va="top",
    )

    ax.text(
        0.50,
        0.74,
        "All 123 triggered runs:\n"
        "• Table-B 3D OBB clear: min 61.0 mm, med 68.6 mm\n"
        "• Cube speed med: 7.2 mm/s (LIFT) vs 15.7 mm/s (V)\n"
        "• TCP-to-cube grip lock: 15.80 vs 15.79 mm\n"
        "• 50 ms float vs int-tick diffs: 0 / 217",
        transform=ax.transAxes,
        va="top",
        ha="center",
        fontsize=7.7,
        bbox=dict(boxstyle="round,pad=0.32", fc="#F6F8FA", ec="#B8C0CC", lw=0.8),
    )
    ax.set_xlabel("PRE_PLACE vertical target delta: 610 mm - EE_z (mm)")
    ax.set_ylabel("Cube 3D linear speed at phase entry (mm/s)")
    ax.set_xlim(-14.5, 11.5)
    ax.set_ylim(2.0, 25.5)
    ax.set_title("A. PRE_PLACE Z-Inversion & Settling on 123 Triggered Runs")
    ax.legend(loc="lower left", fontsize=7.5)

    # --- Panel B: Complete anatomy of all 37 relifted SL failures ---
    ax = axes[1]
    tiers = deep["rescue_15_descriptive_margin_tiers"]
    n_rel_ret = len(tiers["already_reached_release_or_retract"])
    n_dp = len(tiers["reached_descend_place_rem_ge_3400ms"])
    n_pp_late = len(tiers["still_in_pre_place_rem_le_3100ms_low_plausibility"])
    n_gt_unlift = sum(1 for r in uf if int(r["gt_lifted_ok_at_eval"]) == 0)
    n_cons_miss = sum(1 for r in uf if int(r["gt_lifted_ok_at_eval"]) == 1)

    cats = [
        "Covered: reached\nRELEASE/RETRACT\n(near 42s)",
        "Covered: reached\nDESCEND_PLACE\n(rem >=3.4s)",
        "Covered: late\nPRE_PLACE\n(rem <=3.1s)",
        "Uncovered:\nGT NOT lifted\nafter Cmd #1",
        "Uncovered:\nGT lifted, held\nby vision noise",
    ]
    vals = [n_rel_ret, n_dp, n_pp_late, n_gt_unlift, n_cons_miss]
    cols = [C_GREEN, C_BLUE, C_ORANGE, "#8B949E", C_PURPLE]
    y = np.arange(len(cats))
    bars = ax.barh(y, vals, height=0.58, color=cols, edgecolor=C_DARK, lw=0.7)
    ax.set_yticks(y)
    ax.set_yticklabels(cats, fontsize=8.4)
    ax.invert_yaxis()
    ax.set_xlim(0, 26.5)
    ax.set_xlabel("Count of relifted SL V failures (total n = 37: 25 G2 + 12 M)")
    ax.set_title("B. Complete Physical Anatomy of All 37 Relifted SL Failures")

    notes = [
        "G2_007, M_014, M_034",
        "7 G2 + M_051",
        "G2_088/122, M_055/076 (low plaus.)",
        "need Cmd #2 (correctly held)",
        "G2_024/051 (vis_pad=0), M_072",
    ]
    for bar, v, note in zip(bars, vals, notes, strict=True):
        ax.text(
            v + 0.35,
            bar.get_y() + bar.get_height() / 2,
            f"{v} ({note})",
            va="center",
            ha="left",
            fontsize=7.8,
            color=C_DARK,
        )

    ax.text(
        0.98,
        0.96,
        "LIFT_handoff selectivity (SL 240):\n"
        "• Precision (GT lifted OK): 123/123 (100.0%)\n"
        "• Recall among GT-lifted fails: 15/18 (83.3%)\n"
        "• 12x2 prefix check: 38,609/38,609 pkts exact\n"
        "• Codex C7 source overlap: 0 / 12",
        transform=ax.transAxes,
        va="top",
        ha="right",
        fontsize=7.6,
        bbox=dict(boxstyle="round,pad=0.33", fc="#E8F7F1", ec=C_GREEN, lw=0.8),
    )

    out = FIG_DIR / "fig3_r46a6_lift_margins_and_uncovered_fails.png"
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=220)
    plt.close(fig)
    return out


def main() -> None:
    _style()
    p1 = make_fig1()
    p2 = make_fig2()
    p3 = make_fig3()
    print(f"Generated:\n  {p1}\n  {p2}\n  {p3}")


if __name__ == "__main__":
    main()
