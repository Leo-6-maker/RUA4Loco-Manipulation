"""Generate 3 publication-grade 300-DPI figures for R43 from sanitized reports/r43/ data only.

Figures (written to reports/r43/figures/):
  1. fig1_r43_stage_c_and_m_funnel.png
  2. fig2_finger_caging_and_retract_timing.png
  3. fig3_stage_y_yaw_and_safety.png
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r43"
FIGS = REPORT / "figures"
FIGS.mkdir(parents=True, exist_ok=True)

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.titlesize": 11.5,
        "axes.titleweight": "bold",
        "axes.labelsize": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "figure.facecolor": "white",
        "axes.facecolor": "#fbfcfd",
        "grid.color": "#d8dee6",
        "grid.linestyle": "--",
        "grid.linewidth": 0.6,
    }
)

C_CTRL = "#5b7083"
C_V = "#2b7bba"
C_R2 = "#0f8b6d"
C_NEG = "#c44536"
C_ACCENT = "#d97706"


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def plot_fig1(recount: dict, deep: dict) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=300)
    sc = recount["stage_c"]
    sm = recount["stage_m"]

    # Panel A: Confirmatory Stage C (64 pairs, B vs R2)
    metrics = [
        ("at42\n(Safe 42s\nDelivery)", sc["at42"]),
        ("measured\n_exit42", sc["measured_exit42"]),
        ("delivered\n_exit42", sc["delivered_exit42"]),
        ("J\n(Full Closed-\nLoop Accept)", sc["J"]),
    ]
    x = np.arange(len(metrics))
    w = 0.34
    b_rates = [m[1]["control_rate"] * 100.0 for m in metrics]
    r_rates = [m[1]["candidate_rate"] * 100.0 for m in metrics]
    b_cnts = [m[1]["control"] for m in metrics]
    r_cnts = [m[1]["candidate"] for m in metrics]

    bars_b = ax1.bar(
        x - w / 2,
        b_rates,
        w,
        label="B (Shared-Fix Baseline, n=64)",
        color=C_CTRL,
        edgecolor="#24303a",
        linewidth=0.7,
    )
    bars_r = ax1.bar(
        x + w / 2,
        r_rates,
        w,
        label="R2 (Horizon-Gated Harness, n=64)",
        color=C_R2,
        edgecolor="#074f3d",
        linewidth=0.7,
    )

    for bar, cnt, rate in zip(bars_b, b_cnts, b_rates, strict=True):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            rate + 1.3,
            f"{cnt}/64\n{rate:.1f}%",
            ha="center",
            va="bottom",
            fontsize=8.3,
            color="#2f3e4d",
            fontweight="bold",
        )
    for bar, cnt, rate in zip(bars_r, r_cnts, r_rates, strict=True):
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            rate + 1.3,
            f"{cnt}/64\n{rate:.1f}%",
            ha="center",
            va="bottom",
            fontsize=8.3,
            color="#065f46",
            fontweight="bold",
        )

    # Annotate paired deltas and McNemar p-values cleanly above pairs
    for i, (_lbl, d) in enumerate(metrics):
        top = max(b_rates[i], r_rates[i]) + 11.2
        p = d["mcnemar_two_sided_p"]
        p_txt = f"p={p:.1e}" if p < 0.001 else f"p={p:.4f}"
        ax1.text(
            x[i],
            top,
            f"+{d['diff_pp']:.1f} pp\n({d['wins']}W/{d['losses']}L, {p_txt})",
            ha="center",
            va="bottom",
            fontsize=7.8,
            color="#0b5345",
            bbox=dict(
                boxstyle="round,pad=0.22", facecolor="#e6f6f1", edgecolor="#0f8b6d", linewidth=0.7
            ),
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels([m[0] for m in metrics], fontsize=9)
    ax1.set_ylabel("Rate (% of 64 SL Pairs)")
    ax1.set_ylim(0, 96)
    ax1.grid(axis="y", zorder=0)
    ax1.set_axisbelow(True)
    ax1.set_title("A. Confirmatory Stage C (64 Pairs, B vs R2, 0/128 Stops)")
    ax1.legend(loc="upper right", frameon=True, facecolor="white", fontsize=8.4)

    d0 = sc["by_delay"]["0ms"]["J"]
    d40 = sc["by_delay"]["40ms"]["J"]
    ax1.text(
        0.02,
        0.97,
        f"J by delay: 0 ms {d0['control']}/32 -> {d0['candidate']}/32 (+{d0['diff_pp']:.1f}pp, {d0['wins']}W/{d0['losses']}L)\n"
        f"                  40 ms {d40['control']}/32 -> {d40['candidate']}/32 (+{d40['diff_pp']:.1f}pp, {d40['wins']}W/{d40['losses']}L)",
        transform=ax1.transAxes,
        va="top",
        ha="left",
        fontsize=7.9,
        bbox=dict(
            boxstyle="round,pad=0.3", facecolor="#f8fafc", edgecolor="#cbd5e1", linewidth=0.7
        ),
    )

    # Panel B: Delivery-to-Closed-Loop Funnel Breakdown (Delivered -> Exited -> J)
    fc_b = deep["stages"]["C"]["funnel"]["B"]
    fc_r2 = deep["stages"]["C"]["funnel"]["R2"]
    fm_v = deep["stages"]["M"]["funnel"]["V"]
    fm_r2 = deep["stages"]["M"]["funnel"]["R2"]

    groups = [
        (
            "R43 C: B\n(n=21 del.)",
            fc_b["J"],
            fc_b["gap_exited_not_accepted_n"],
            fc_b["gap_delivered_not_exited_n"],
            fc_b["at42"],
        ),
        ("R42-B C: V\n(n=39 del.)", 21, 8, 10, 39),
        (
            "R43 M: V\n(n=18 del.)",
            fm_v["J"],
            fm_v["gap_exited_not_accepted_n"],
            fm_v["gap_delivered_not_exited_n"],
            fm_v["at42"],
        ),
        (
            "R43 C: R2\n(n=36 del.)",
            fc_r2["J"],
            fc_r2["gap_exited_not_accepted_n"],
            fc_r2["gap_delivered_not_exited_n"],
            fc_r2["at42"],
        ),
        (
            "R43 M: R2\n(n=17 del.)",
            fm_r2["J"],
            fm_r2["gap_exited_not_accepted_n"],
            fm_r2["gap_delivered_not_exited_n"],
            fm_r2["at42"],
        ),
    ]
    xg = np.arange(len(groups))
    p_j = [100.0 * g[1] / g[4] for g in groups]
    p_ex_no_j = [100.0 * g[2] / g[4] for g in groups]
    p_del_no_ex = [100.0 * g[3] / g[4] for g in groups]

    ax2.bar(
        xg,
        p_j,
        0.56,
        label="Full Closed-Loop Accepted (J = 1)",
        color=C_R2,
        edgecolor="#074f3d",
        linewidth=0.7,
    )
    ax2.bar(
        xg,
        p_ex_no_j,
        0.56,
        bottom=p_j,
        label="Exited, Not Accepted (exit42=1, J=0)",
        color=C_ACCENT,
        edgecolor="#92400e",
        linewidth=0.7,
    )
    ax2.bar(
        xg,
        p_del_no_ex,
        0.56,
        bottom=np.array(p_j) + np.array(p_ex_no_j),
        label="Delivered, Not Exited (at42=1, exit42=0)",
        color=C_NEG,
        edgecolor="#7f1d1d",
        linewidth=0.7,
    )

    for i, g in enumerate(groups):
        ax2.text(
            xg[i],
            p_j[i] / 2,
            f"{g[1]}/{g[4]}\n({p_j[i]:.1f}%)",
            ha="center",
            va="center",
            color="white",
            fontsize=8.4,
            fontweight="bold",
        )
        if g[2] > 0 and p_ex_no_j[i] >= 9:
            ax2.text(
                xg[i],
                p_j[i] + p_ex_no_j[i] / 2,
                f"{g[2]}",
                ha="center",
                va="center",
                color="white",
                fontsize=8.2,
                fontweight="bold",
            )
        if g[3] > 0 and p_del_no_ex[i] >= 9:
            ax2.text(
                xg[i],
                p_j[i] + p_ex_no_j[i] + p_del_no_ex[i] / 2,
                f"{g[3]}",
                ha="center",
                va="center",
                color="white",
                fontsize=8.2,
                fontweight="bold",
            )

    ax2.set_xticks(xg)
    ax2.set_xticklabels([g[0] for g in groups], fontsize=8.8)
    ax2.set_ylabel("Share of Safe 42s Deliveries (at42 = 1) (%)")
    ax2.set_ylim(0, 118)
    ax2.grid(axis="y", zorder=0)
    ax2.set_axisbelow(True)
    ax2.set_title("B. Closing the Funnel Gap: Delivered -> Exited -> Accepted (J)")
    ax2.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, 1.0),
        ncol=1,
        frameon=True,
        facecolor="white",
        fontsize=8.1,
    )

    m_j = sm["J"]
    fig.suptitle(
        f"R43 Execution Harness Breakthrough: Confirmatory Stage C (J +{sc['J']['diff_pp']:.1f} pp, p=6.6e-5) & Stage M Funnel ({fm_v['at42_to_J_rate'] * 100:.1f}% -> {fm_r2['at42_to_J_rate'] * 100:.1f}%, J +{m_j['diff_pp']:.1f} pp)",
        fontsize=12,
        fontweight="bold",
        y=0.99,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(FIGS / "fig1_r43_stage_c_and_m_funnel.png", dpi=300)
    plt.close(fig)


def plot_fig2(recount: dict, deep: dict, autopsy: dict) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=300)

    # Panel A: Passive Finger-Caging Discovery (Stage S-v1 V vs unconditional R)
    cases = autopsy["pairs"]
    v_eez = [
        c["V"]["ee_z_at_wrench_mm"] for c in cases if c["V"].get("ee_z_at_wrench_mm") is not None
    ]
    v_disp = [
        c["V"]["cube_disp_2p4s_mm"] for c in cases if c["V"].get("ee_z_at_wrench_mm") is not None
    ]
    r_eez = [
        c["R"]["ee_z_at_wrench_mm"] for c in cases if c["R"].get("ee_z_at_wrench_mm") is not None
    ]
    r_disp = [
        c["R"]["cube_disp_2p4s_mm"] for c in cases if c["R"].get("ee_z_at_wrench_mm") is not None
    ]

    # Connect paired blocks with subtle gray arrows
    for c in cases:
        if c["V"].get("ee_z_at_wrench_mm") is None or c["R"].get("ee_z_at_wrench_mm") is None:
            continue
        ax1.annotate(
            "",
            xy=(c["R"]["ee_z_at_wrench_mm"], c["R"]["cube_disp_2p4s_mm"]),
            xytext=(c["V"]["ee_z_at_wrench_mm"], c["V"]["cube_disp_2p4s_mm"]),
            arrowprops=dict(arrowstyle="->", color="#94a3b8", lw=0.9, alpha=0.7),
        )

    ax1.scatter(
        v_eez,
        v_disp,
        s=75,
        color=C_V,
        edgecolor="#10375c",
        linewidth=0.9,
        zorder=4,
        label="V: 1.27 s Retract (Passive Finger-Caging, at42 4/8)",
    )
    ax1.scatter(
        r_eez,
        r_disp,
        s=75,
        color=C_NEG,
        marker="D",
        edgecolor="#7f1d1d",
        linewidth=0.9,
        zorder=4,
        label="R (Uncond.): 0.72 s Retract (Clear -> Launch, at42 0/8)",
    )

    ax1.axhline(120.0, color="#64748b", linestyle=":", linewidth=1.1)
    ax1.text(
        608.5,
        108,
        "ARM-only recovery boundary (~120 mm);\nabove -> 15.5 s BASE abort",
        ha="right",
        va="top",
        fontsize=7.9,
        color="#475569",
        bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="none", alpha=0.85),
    )
    ax1.axvspan(540, 558, color="#dbeafe", alpha=0.35, zorder=1)
    ax1.axvspan(583, 606, color="#fee2e2", alpha=0.35, zorder=1)
    ax1.text(
        549,
        255,
        "Open finger traps\ncube at +920 ms\nwrench (17-49 mm)",
        ha="center",
        va="center",
        fontsize=8.0,
        color="#1e3a8a",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#93c5fd"),
    )
    ax1.text(
        594.5,
        240,
        "Unobstructed\nwrench launches\ncube (320-393 mm)",
        ha="center",
        va="center",
        fontsize=8.0,
        color="#991b1b",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#fca5a5"),
    )

    ax1.set_xlabel("End-Effector Height at Table-B Slip Wrench Onset (mm)")
    ax1.set_ylabel("Post-Wrench Peak Cube Displacement (mm)")
    ax1.set_xlim(535, 610)
    ax1.set_ylim(0, 430)
    ax1.grid(True, zorder=0)
    ax1.set_title("A. Stage S-v1 Discovery: Passive Finger-Caging -> Horizon Gate (t>=3940)")
    ax1.legend(loc="upper left", frameon=True, facecolor="white", fontsize=8.1)

    # Panel B: Paired Time Saved (Control - R2) on Stage M & Stage C, colored by R2 mechanism
    def _pair_savings(pairs: list[dict]) -> list[tuple[float, str]]:
        res = []
        for p in pairs:
            bt = (
                p["ctrl"]["done_tick"] * 0.01
                if p["ctrl"]["full"] == 1 and p["ctrl"]["done_tick"] is not None
                else 42.0
            )
            vt = (
                p["cand"]["done_tick"] * 0.01
                if p["cand"]["full"] == 1 and p["cand"]["done_tick"] is not None
                else 42.0
            )
            saved = bt - vt
            rt = p["cand"].get("rt_acc", 0) > 0
            tv = bool(p["cand"].get("tv_skip") or p["cand"].get("tv_done"))
            if rt and tv:
                cat = "RT_URGENT + TV"
            elif tv:
                cat = "TV only"
            elif rt:
                cat = "RT_URGENT only"
            else:
                cat = "No R2 trigger"
            res.append((saved, cat))
        return res

    c_sav = _pair_savings(deep["stages"]["C"]["pairs"])

    # Plot sorted non-zero time savings for Stage C (64 pairs)
    c_nz = sorted([x for x in c_sav if abs(x[0]) > 1e-6], key=lambda t: t[0])

    cat_colors = {
        "RT_URGENT + TV": "#0f8b6d",
        "TV only": "#2b7bba",
        "RT_URGENT only": "#d97706",
        "No R2 trigger": "#94a3b8",
    }

    y_pos = np.arange(len(c_nz))
    ax2.barh(
        y_pos,
        [x[0] for x in c_nz],
        color=[cat_colors[x[1]] for x in c_nz],
        edgecolor="#1e293b",
        linewidth=0.45,
        height=0.72,
    )
    ax2.axvline(0.0, color="#1e293b", linewidth=1.0)
    ax2.set_yticks([])
    ax2.set_xlim(-1.1, 3.25)
    ax2.set_ylim(-1.2, len(c_nz) + 5.8)
    ax2.set_xlabel("Paired Acceptance Time Saved: Control (B) - R2 (s)  [> 0 = R2 Faster]")
    ax2.set_ylabel(f"Stage C Non-Tie Pairs (n = {len(c_nz)} of 64; 35 Ties at 42 s)")
    ax2.grid(axis="x", zorder=0)
    ax2.set_axisbelow(True)
    ax2.set_title("B. Stage C Paired Time Savings by R2 Mechanism Activation")

    from matplotlib.patches import Patch

    handles = [
        Patch(facecolor=col, edgecolor="#1e293b", label=lbl) for lbl, col in cat_colors.items()
    ]
    ax2.legend(
        handles=handles,
        loc="lower right",
        frameon=True,
        facecolor="white",
        fontsize=8.1,
        title="Active R2 Mechanism",
        title_fontsize=8.4,
    )

    tc_c = recount["stage_c"]["time_cost"]
    tc_m = recount["stage_m"]["time_cost"]
    ax2.text(
        0.02,
        0.97,
        f"Stage C (B vs R2, n=64): +{tc_c['mean_saved_s']:.3f} s ({tc_c['faster']}F/{tc_c['slower']}S/{tc_c['ties']}T, p=1.5e-5), 95% CI [{tc_c['bootstrap_95ci_s'][0]:+.3f}, {tc_c['bootstrap_95ci_s'][1]:+.3f}] s\n"
        f"Stage M (V vs R2, n=32): +{tc_m['mean_saved_s']:.3f} s ({tc_m['faster']}F/{tc_m['slower']}S/{tc_m['ties']}T), 95% CI [{tc_m['bootstrap_95ci_s'][0]:+.3f}, {tc_m['bootstrap_95ci_s'][1]:+.3f}] s",
        transform=ax2.transAxes,
        va="top",
        ha="left",
        fontsize=7.6,
        bbox=dict(
            boxstyle="round,pad=0.28", facecolor="#f8fafc", edgecolor="#cbd5e1", linewidth=0.7
        ),
    )

    fig.suptitle(
        "Physical Mechanism Behind R2: Preserving Passive Finger-Caging Early While Accelerating Late Retract & Verification",
        fontsize=12,
        fontweight="bold",
        y=0.99,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(FIGS / "fig2_finger_caging_and_retract_timing.png", dpi=300)
    plt.close(fig)


def plot_fig3(sec4: dict, safety: dict) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=300)

    # Panel A: Stage Y (16/16) Non-G1 Wrist-Yaw Primitive Tracking
    paired = sec4["sec42_stage_y"]["paired_by_block"]
    xb = np.arange(len(paired))
    w = 0.28
    y1_s1 = [p["y1_seg1_rad"] * 1000.0 for p in paired]  # mrad
    y0_s1 = [p["y0_seg1_rad"] * 1000.0 for p in paired]
    ret_res = [p["y1_return_residual_rad"] * 1000.0 for p in paired]

    ax1.bar(
        xb - w,
        y1_s1,
        w,
        label="Y1 Seg1 Body-Rel dYaw (±50 mrad cmd)",
        color=C_R2,
        edgecolor="#074f3d",
        linewidth=0.7,
    )
    ax1.bar(
        xb,
        y0_s1,
        w,
        label="Y0 Sham Seg1 (0 mrad cmd)",
        color=C_CTRL,
        edgecolor="#24303a",
        linewidth=0.7,
    )
    ax1.bar(
        xb + w,
        ret_res,
        w,
        label="Y1 Return Residual (Seg1+Seg2)",
        color=C_ACCENT,
        edgecolor="#92400e",
        linewidth=0.7,
    )

    ax1.axhline(50.0, color="#0f8b6d", linestyle="--", linewidth=1.0, alpha=0.8)
    ax1.axhline(-50.0, color="#0f8b6d", linestyle="--", linewidth=1.0, alpha=0.8)
    ax1.axhline(20.0, color="#64748b", linestyle=":", linewidth=1.0)
    ax1.axhline(-20.0, color="#64748b", linestyle=":", linewidth=1.0)
    ax1.axhline(0.0, color="#1e293b", linewidth=0.8)

    ax1.text(7.45, 51.5, "+50 mrad target", ha="right", va="bottom", fontsize=7.8, color="#065f46")
    ax1.text(7.45, -51.5, "-50 mrad target", ha="right", va="top", fontsize=7.8, color="#065f46")
    ax1.text(2.5, 21.5, "+20 mrad gate", ha="center", va="bottom", fontsize=7.6, color="#475569")
    ax1.text(5.5, 21.5, "+20 mrad gate", ha="center", va="bottom", fontsize=7.6, color="#475569")

    ax1.set_xticks(xb)
    ax1.set_xticklabels(
        [
            f"{p['block_id'].replace('R43_', '')}\n({'+' if p['yaw_sign'] > 0 else '-'}, {p['delay_ms']}ms)"
            for p in paired
        ],
        fontsize=8.3,
    )
    ax1.set_ylabel("Measured Body-Relative Wrist Yaw Delta (mrad)")
    ax1.set_ylim(-70, 72)
    ax1.grid(axis="y", zorder=0)
    ax1.set_axisbelow(True)
    ax1.set_title("A. Stage Y (16/16): Symmetric Wrist-Yaw Tracking (4/4 +, 4/4 -)")
    ax1.legend(loc="upper left", frameon=True, facecolor="white", fontsize=8.0)

    ax1.text(
        0.02,
        0.04,
        "Net |dYaw| mean: 45.81 mrad (91.6% gain) | Max return residual: 2.74 mrad\n"
        "Median onset delay: 88 ms | Max lateral drift: 7.51 mm | 0/16 stops, 0 missing +425",
        transform=ax1.transAxes,
        va="bottom",
        ha="left",
        fontsize=7.8,
        bbox=dict(
            boxstyle="round,pad=0.28", facecolor="#f8fafc", edgecolor="#cbd5e1", linewidth=0.7
        ),
    )

    # Panel B: All-240-Cell R43 Safety Envelope (Nose A, Nose B, Wrist A)
    stages = [("Y", "Y.csv"), ("S", "S_v1.csv"), ("S2", "S2.csv"), ("M", "M.csv"), ("C", "C.csv")]
    st_labels = ["Y\n(n=16)", "S-v1\n(n=16)", "S2\n(n=16)", "M\n(n=64)", "C\n(n=128)"]
    na_min, na_med, nb_min, nb_med, wa_min = [], [], [], [], []
    for st, _fn in stages:
        s = safety["by_stage"][st]
        na_min.append(s["min_nose_a_raw_mm"])
        na_med.append(s["med_nose_a_raw_mm"])
        nb_min.append(s["min_nose_b_raw_mm"] if s["min_nose_b_raw_mm"] is not None else np.nan)
        nb_med.append(s["med_nose_b_raw_mm"] if s["med_nose_b_raw_mm"] is not None else np.nan)
        wa_min.append(s["min_wrist_a_mm"])

    xs = np.arange(len(stages))
    ax2.plot(
        xs,
        na_min,
        "o-",
        color=C_V,
        linewidth=2.0,
        markersize=7,
        label=f"Min Table-A Nose Clearance (floor {safety['min_nose_a_raw_mm']:.1f} mm)",
    )
    ax2.plot(
        xs,
        nb_min,
        "s-",
        color=C_R2,
        linewidth=2.0,
        markersize=7,
        label=f"Min Table-B Nose Clearance (floor {safety['min_nose_b_raw_mm']:.1f} mm)",
    )
    ax2.plot(
        xs,
        wa_min,
        "^--",
        color=C_ACCENT,
        linewidth=1.8,
        markersize=7,
        label=f"Min Table-A Wrist Clearance (floor {safety['min_wrist_a_mm']:.1f} mm)",
    )
    ax2.axhline(
        1.0,
        color=C_NEG,
        linestyle="-",
        linewidth=1.4,
        label="Native 1.0 mm Contact Safety Stop Limit",
    )
    ax2.fill_between([-0.4, 4.4], 0, 1.0, color="#fee2e2", alpha=0.6)

    for i in range(len(stages)):
        ax2.text(
            xs[i],
            na_min[i] + 1.8,
            f"{na_min[i]:.1f}",
            ha="center",
            va="bottom",
            fontsize=8.0,
            color="#1e40af",
            fontweight="bold",
        )
        if not np.isnan(nb_min[i]):
            ax2.text(
                xs[i],
                nb_min[i] + 2.0,
                f"{nb_min[i]:.1f}",
                ha="center",
                va="bottom",
                fontsize=8.0,
                color="#065f46",
                fontweight="bold",
            )
        ax2.text(
            xs[i],
            wa_min[i] + 2.2,
            f"{wa_min[i]:.1f}",
            ha="center",
            va="bottom",
            fontsize=7.9,
            color="#92400e",
            fontweight="bold",
        )

    ax2.set_xticks(xs)
    ax2.set_xticklabels(st_labels, fontsize=9)
    ax2.set_xlim(-0.4, 4.4)
    ax2.set_ylim(0, 98)
    ax2.set_ylabel("Minimum 3D Physical Clearance Across Stage (mm)")
    ax2.grid(axis="y", zorder=0)
    ax2.set_axisbelow(True)
    ax2.set_title("B. All-240-Cell R43 Safety Envelope (0/240 Stops, 0/491 Streak)")
    ax2.legend(loc="upper right", frameon=True, facecolor="white", fontsize=7.9)

    ax2.text(
        0.19,
        0.72,
        "R43 Total: 240 physical cells\n"
        "• Safety stops: 0 / 240\n"
        "• Integrity faults: 0 / 240 (max rx=4197)\n"
        "• False public claims: 0 / 224\n"
        "• R42-B + R43 zero-stop streak: 0 / 491",
        transform=ax2.transAxes,
        va="top",
        ha="left",
        fontsize=7.9,
        bbox=dict(
            boxstyle="round,pad=0.32", facecolor="#ecfdf5", edgecolor="#0f8b6d", linewidth=0.8
        ),
    )

    fig.suptitle(
        "Stage Y Wrist-Yaw Primitive Verification (16/16) & Zero-Stop Safety Envelope Across All 240 R43 Physical Runs",
        fontsize=12,
        fontweight="bold",
        y=0.99,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(FIGS / "fig3_stage_y_yaw_and_safety.png", dpi=300)
    plt.close(fig)


def main() -> None:
    recount = json.loads((REPORT / "recount.json").read_text(encoding="utf-8"))
    deep = json.loads((REPORT / "c_and_m_deep_analysis.json").read_text(encoding="utf-8"))
    sec4 = json.loads((REPORT / "sec4_byaw_and_yaw_audit.json").read_text(encoding="utf-8"))
    safety = json.loads((REPORT / "safety_ab_all240.json").read_text(encoding="utf-8"))
    autopsy = json.loads((REPORT / "s_v1_finger_caging_autopsy.json").read_text(encoding="utf-8"))
    plot_fig1(recount, deep)
    plot_fig2(recount, deep, autopsy)
    plot_fig3(sec4, safety)
    print("R43_FIGURES_OK:", sorted(p.name for p in FIGS.glob("*.png")))


if __name__ == "__main__":
    main()
