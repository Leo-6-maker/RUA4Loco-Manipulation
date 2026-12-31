"""Generate the 3 priority publication figures for R42-A closeout report.

Reads strictly from sanitized JSON/CSV artifacts in `reports/r42a/` (zero host paths, zero physics).
Outputs 300 DPI PNGs into `reports/r42a/figures/`:
  1. `fig1_stage_c_paired_and_stop80.png`: Stage C 40-pair 3-endpoint + J results, 64-pair
     partial-stop bounds, and STOP #80 (`R42A_C40 V` vs `B`) Table-A re-approach autopsy.
  2. `fig2_detach_to_exit_timing.png`: Priority Output #2 — Last pad detachment to sustained
     exit and DONE timing breakdown across SL 40 ms V runs (zero-overlap ~2.4 s boundary)
     and R42-A Stage C B vs V comparison.
  3. `fig3_docking_reach_and_nose.png`: Priority Output #3 — Station-B docking reachability
     vs 3D nose clearance across 93 R42-A arrivals vs 189 R41-B runs, plus the symmetric
     Table-A unguarded nose-clearance discovery (`C40 V` #80).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42a"
FIG_DIR = REPORT / "figures"

COL_B = "#4C72B0"
COL_V = "#DD8452"
COL_J = "#2CA02C"
COL_RED = "#C44E52"
COL_GRAY = "#7F7F7F"
COL_DARK = "#222222"
COL_TEAL = "#17BECF"


def _setup_style() -> None:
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
            "grid.alpha": 0.25,
            "grid.linestyle": "--",
            "legend.frameon": True,
            "legend.framealpha": 0.94,
            "legend.fontsize": 8.2,
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def _load_json(name: str) -> dict:
    return json.loads((REPORT / name).read_text(encoding="utf-8"))


def _load_csv(rel: str) -> list[dict[str, str]]:
    with (REPORT / rel).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def plot_fig1(recount_data: dict, stop80: dict) -> None:
    fig, axes = plt.subplots(
        1, 3, figsize=(16.8, 5.4), gridspec_kw={"width_ratios": [1.12, 1.15, 1.15]}
    )
    sc = recount_data["stage_c"]
    ss = recount_data["stage_s"]

    # Panel A: Stage C 40-pair paired outcomes (B vs V)
    ax = axes[0]
    metrics = [
        ("at42\n(Primary)", sc["at42"]),
        ("delivered_\nexit42", sc["delivered_exit42"]),
        ("full_\nacceptance", sc["full_acceptance"]),
        ("J\n(Intersection)", sc["J"]),
    ]
    x = np.arange(len(metrics))
    w = 0.35
    b_rates = [100.0 * m[1]["control_rate"] for m in metrics]
    v_rates = [100.0 * m[1]["candidate_rate"] for m in metrics]
    bars_b = ax.bar(
        x - w / 2,
        b_rates,
        w,
        label="Control B (WG+REC+SafeDock)",
        color=COL_B,
        edgecolor=COL_DARK,
        lw=0.7,
    )
    bars_v = ax.bar(
        x + w / 2,
        v_rates,
        w,
        label="Candidate V (H40_V2+SafeDock)",
        color=COL_V,
        edgecolor=COL_DARK,
        lw=0.7,
    )
    for bar, m in zip(bars_b, metrics, strict=True):
        val = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            val + 1.4,
            f"{m[1]['control']}/40\n({val:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=7.6,
            color=COL_B,
            fontweight="bold",
        )
    for bar, m in zip(bars_v, metrics, strict=True):
        val = bar.get_height()
        p = m[1]["mcnemar_two_sided_p"]
        p_txt = f"p={p:.4f}" if p >= 0.001 else f"p={p:.5f}"
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            val + 1.4,
            f"{m[1]['candidate']}/40\n({val:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=7.6,
            color="#B2511B",
            fontweight="bold",
        )
        ax.text(
            bar.get_x() - 0.02,
            max(val, m[1]["control_rate"] * 100.0) + 12.2,
            f"+{m[1]['diff_pp']:.1f} pp\n{m[1]['wins']}W/{m[1]['losses']}L\n{p_txt}",
            ha="center",
            va="bottom",
            fontsize=7.2,
            bbox=dict(boxstyle="round,pad=0.2", fc="#FFF7EE", ec="#DD8452", lw=0.6),
        )
    ax.set_xticks(x)
    ax.set_xticklabels([m[0] for m in metrics])
    ax.set_ylabel("Success Rate (%)")
    ax.set_ylim(0, 98)
    ax.set_title("A. Stage C Paired Endpoints (40/64 Complete SL Pairs)")
    ax.legend(loc="upper right", fontsize=7.6)

    # Panel B: Effects, stratified 95% CIs, and 64-pair partial-stop bounds (clean bottom margin!)
    ax = axes[1]
    rows_b = [
        (
            "Stage C at42 (40/64)\n+ 64-pair bounds",
            sc["at42"]["diff_pp"],
            sc["at42"]["bootstrap_95ci_pp"],
            sc["at42_bounds"]["bounds_pp"],
            COL_V,
        ),
        (
            "Stage C J (40/64)\n+ 64-pair bounds",
            sc["J"]["diff_pp"],
            sc["J"]["bootstrap_95ci_pp"],
            sc["J_bounds"]["bounds_pp"],
            COL_J,
        ),
        ("C SL 0 ms at42 (n=20)", sc["by_delay"]["0ms"]["at42"]["diff_pp"], None, None, "#D95F02"),
        (
            "C SL 40 ms at42 (n=20)",
            sc["by_delay"]["40ms"]["at42"]["diff_pp"],
            None,
            None,
            "#E7298A",
        ),
        ("C SL 0 ms J (n=20)", sc["by_delay"]["0ms"]["J"]["diff_pp"], None, None, "#1B9E77"),
        ("C SL 40 ms J (n=20)", sc["by_delay"]["40ms"]["J"]["diff_pp"], None, None, "#66A61E"),
        ("Stage S Gate at42 (8/8)", ss["at42"]["diff_pp"], None, None, COL_B),
    ]
    y_pos = (
        np.arange(len(rows_b))[::-1] + 1.0
    )  # shift up to y=1..7 leaving y=-0.3..0.6 for legend/note!
    ax.axvline(0, color=COL_DARK, lw=1.0, ls="--", alpha=0.8)
    for y, (_lbl, pt, ci, bnd, col) in zip(y_pos, rows_b, strict=True):
        if bnd is not None:
            ax.plot(
                [bnd[0], bnd[1]],
                [y - 0.17, y - 0.17],
                color=COL_RED,
                lw=2.2,
                alpha=0.65,
                solid_capstyle="butt",
            )
            ax.scatter(
                [bnd[0], bnd[1]],
                [y - 0.17, y - 0.17],
                color=COL_RED,
                s=26,
                marker="|",
                linewidths=2.0,
                zorder=4,
            )
            ax.text(
                bnd[0] - 1.5,
                y - 0.17,
                f"{bnd[0]:+.1f}",
                ha="right",
                va="center",
                fontsize=7.1,
                color=COL_RED,
            )
            ax.text(
                bnd[1] + 1.5,
                y - 0.17,
                f"{bnd[1]:+.1f}",
                ha="left",
                va="center",
                fontsize=7.1,
                color=COL_RED,
            )
        if ci is not None:
            ax.plot([ci[0], ci[1]], [y + 0.13, y + 0.13], color=col, lw=3.0, alpha=0.95)
            ax.scatter([pt], [y + 0.13], color=col, edgecolor=COL_DARK, s=55, zorder=5)
            ax.text(
                ci[1] + 1.5,
                y + 0.13,
                f"{pt:+.1f} [{ci[0]:+.1f}, {ci[1]:+.1f}]",
                ha="left",
                va="center",
                fontsize=7.2,
                fontweight="bold",
                color=col,
            )
        else:
            ax.scatter([pt], [y], color=col, edgecolor=COL_DARK, s=50, zorder=5)
            ax.text(
                pt + 2.2,
                y,
                f"{pt:+.1f} pp",
                ha="left",
                va="center",
                fontsize=7.6,
                fontweight="bold",
                color=col,
            )
    ax.set_yticks(y_pos)
    ax.set_yticklabels([r[0] for r in rows_b], fontsize=7.9)
    ax.set_xlim(-34, 98)
    ax.set_ylim(-0.6, 7.65)
    ax.set_xlabel("Paired Difference V − B (percentage points)")
    ax.set_title("B. Effects, 95% CIs & 64-Pair Partial-Stop Bounds")
    ax.plot([], [], color=COL_RED, lw=2.2, label="64-pair worst/best bounds (24 unstarted)")
    ax.plot([], [], color=COL_V, lw=3.0, label="40-pair stratified 95% bootstrap CI")
    ax.legend(loc="lower right", fontsize=7.2)
    ax.text(
        0.02,
        0.02,
        "Partial stop at #80:\nNo confirmatory pass claim",
        transform=ax.transAxes,
        fontsize=7.3,
        color=COL_RED,
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.22", fc="#FFF0F0", ec=COL_RED, lw=0.7),
    )

    # Panel C: STOP #80 (C40 V vs paired C40 B) Table A re-approach 2 ms trajectory
    ax = axes[2]
    tv = stop80["c40_v_reconstruction"]["reapproach_trajectory_20ms"]
    tb = stop80["c40_b_paired_comparison"]["reapproach_trajectory_20ms"]
    b_min_a = stop80["c40_b_paired_comparison"]["table_a_nose_summary"]["min_nose_a_raw_mm"]
    ev_1019 = [e for e in stop80["c40_v_reconstruction"]["reapproach_events"] if e["cid"] == 1019][
        0
    ]

    ax.plot(
        [p["rel_s"] for p in tb],
        [p["nose_a_raw_mm"] for p in tb],
        color=COL_B,
        lw=2.0,
        label=f"Paired C40 B (at42=1, min {b_min_a:.1f} mm)",
    )
    ax.plot(
        [p["rel_s"] for p in tv],
        [p["nose_a_raw_mm"] for p in tv],
        color=COL_RED,
        lw=2.2,
        label="STOP #80 C40 V (geom 8 vs Table A)",
    )
    ax.axhline(1.0, color=COL_RED, lw=1.2, ls=":", label="Native contact margin (1.0 mm)")
    ax.scatter([9.864], [0.8724], color=COL_RED, edgecolor="black", s=72, zorder=6)
    ax.scatter(
        [ev_1019["rel_s"]],
        [ev_1019["nose_a_raw_mm"]],
        color="#922B21",
        edgecolor="white",
        s=55,
        zorder=6,
    )
    ax.annotate(
        "Alarm step 10682\n0.872 mm (x=+48.2 mm)",
        xy=(9.864, 0.8724),
        xytext=(8.62, 7.5),
        fontsize=7.4,
        fontweight="bold",
        color=COL_RED,
        arrowprops=dict(arrowstyle="->", color=COL_RED, lw=1.2),
        bbox=dict(boxstyle="round,pad=0.2", fc="#FFF0F0", ec=COL_RED, lw=0.6),
    )
    ax.annotate(
        f"cid=1019 walk (+0.145 m/s)\nat {ev_1019['rel_s']:.2f}s ({ev_1019['nose_a_raw_mm']:.1f} mm)\nafter 427 ms wall jitter",
        xy=(ev_1019["rel_s"], ev_1019["nose_a_raw_mm"]),
        xytext=(7.88, 52.0),
        fontsize=7.2,
        color=COL_DARK,
        arrowprops=dict(arrowstyle="->", color=COL_DARK, lw=1.0),
        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=COL_GRAY, lw=0.6),
    )
    ax.text(
        0.03,
        0.96,
        "Same-prefix B vs V on C40 V:\n0 diffs up to alarm (arm-neutral\nunguarded Table A y≈0 m gap)",
        transform=ax.transAxes,
        va="top",
        fontsize=7.1,
        bbox=dict(boxstyle="round,pad=0.22", fc="#F7FAFC", ec=COL_B, lw=0.6),
    )
    ax.set_xlabel("Episode Time After Origin (s)")
    ax.set_ylabel("3D Go2 Nose-to-Table-A Clearance (mm)")
    ax.set_xlim(7.8, 10.35)
    ax.set_ylim(-4, 98)
    ax.set_title("C. STOP #80 Autopsy: Unguarded Table A Re-Approach")
    ax.legend(loc="upper right", fontsize=7.1)

    fig.suptitle(
        "R42-A Stage C Confirmatory SL Results (40/64 Pairs Before Global Hard Stop #80)",
        fontsize=12.4,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / "fig1_stage_c_paired_and_stop80.png", dpi=300)
    plt.close(fig)


def plot_fig2(dl: dict) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(15.5, 6.4), gridspec_kw={"width_ratios": [1.34, 1.0]})

    # Panel A: Stacked timeline from last pad detachment across ALL 23 SL 40 ms V delivered runs
    ax = axes[0]
    sl40_v_deliv = [
        x
        for x in dl["sl40_all_segments"]
        if x["arm"] == "V" and x["at42"] == 1 and x["last_detach_ms"] is not None
    ]
    sl40_v_deliv.sort(key=lambda x: float(x["last_detach_ms"]))
    y_idx = np.arange(len(sl40_v_deliv))[::-1]
    labels = []
    for y, item in zip(y_idx, sl40_v_deliv, strict=True):
        det_s = float(item["last_detach_ms"]) / 1000.0
        set_s = (
            float(item["last_settled_ms"]) / 1000.0
            if item["last_settled_ms"] is not None
            else det_s
        )
        ex_s = (
            float(item["exit_confirmed_ms"]) / 1000.0
            if item["exit_confirmed_ms"] is not None
            else None
        )
        done_s = (
            float(item["credible_claim_ms"]) / 1000.0
            if item["credible_claim_ms"] is not None
            else None
        )
        deliv_exit = int(item["delivered_exit42"]) == 1
        tag = f"{item['source'].replace('_', '-')}:{item['block_id'].replace('R42A_', '').replace('R41A_', '')}"
        if item["n_attempts"] == 2:
            tag += " (2-att)"
        labels.append(tag)
        x0 = max(37.0, det_s)
        if det_s < 37.0:
            ax.barh(y, 1.35, left=37.0, height=0.62, color="#D4EFDF", edgecolor=COL_J, lw=0.8)
            ax.text(
                37.10,
                y,
                f"Early 2-att: detach {det_s:.2f}s -> exit {ex_s:.2f}s -> DONE {done_s:.2f}s (J=1)",
                va="center",
                fontsize=7.2,
                color="#145A32",
                fontweight="bold",
            )
            continue
        if set_s > x0:
            ax.barh(
                y,
                min(42.0, set_s) - x0,
                left=x0,
                height=0.62,
                color="#95A5A6",
                edgecolor=COL_DARK,
                lw=0.4,
            )
        if ex_s is not None and ex_s > set_s:
            ax.barh(
                y,
                min(42.0, ex_s) - max(x0, set_s),
                left=max(x0, set_s),
                height=0.62,
                color=COL_B,
                edgecolor=COL_DARK,
                lw=0.4,
            )
            if done_s is not None and done_s > ex_s:
                ax.barh(
                    y,
                    min(42.0, done_s) - ex_s,
                    left=ex_s,
                    height=0.62,
                    color=COL_J,
                    edgecolor=COL_DARK,
                    lw=0.4,
                )
                ax.text(
                    done_s + 0.06,
                    y,
                    f"J=1 ({42.0 - det_s:.2f}s left)",
                    va="center",
                    fontsize=7.1,
                    color="#145A32",
                    fontweight="bold",
                )
            elif deliv_exit:
                ax.barh(
                    y,
                    42.0 - ex_s,
                    left=ex_s,
                    height=0.62,
                    color="#F5B041",
                    edgecolor=COL_DARK,
                    lw=0.4,
                    hatch="//",
                )
                ax.text(
                    42.06,
                    y,
                    f"Exit OK, no DONE ({42.0 - det_s:.2f}s left)",
                    va="center",
                    fontsize=7.0,
                    color="#A04000",
                )
            else:
                ax.barh(
                    y,
                    42.0 - ex_s,
                    left=ex_s,
                    height=0.62,
                    color="#F1948A",
                    edgecolor=COL_RED,
                    lw=0.5,
                    hatch="xx",
                )
                ax.text(
                    42.06,
                    y,
                    f"1st exit {ex_s:.2f}s, tail fail ({42.0 - det_s:.2f}s)",
                    va="center",
                    fontsize=7.0,
                    color=COL_RED,
                )
        else:
            ax.barh(
                y,
                42.0 - max(x0, set_s),
                left=max(x0, set_s),
                height=0.62,
                color="#F1948A",
                edgecolor=COL_RED,
                lw=0.5,
                hatch="xx",
            )
            ax.text(
                42.06,
                y,
                f"No exit ({42.0 - det_s:.2f}s left)",
                va="center",
                fontsize=7.0,
                color=COL_RED,
            )

    ax.axvline(42.0, color=COL_RED, lw=1.8, ls="--")
    ax.axvline(39.6, color=COL_DARK, lw=1.2, ls=":", alpha=0.85)
    # Place threshold label in completely open left space at y=9.5 (no bar overlap!)
    ax.annotate(
        "Zero-overlap ~2.4 s\nJ-threshold (39.60 s)\nAll J=1 <= 39.40 s\nAll no-J >= 39.78 s",
        xy=(39.60, 10.5),
        xytext=(37.18, 9.2),
        fontsize=7.4,
        fontweight="bold",
        color=COL_DARK,
        arrowprops=dict(arrowstyle="->", color=COL_DARK, lw=1.1),
        bbox=dict(boxstyle="round,pad=0.25", fc="#FFFDE7", ec=COL_DARK, lw=0.7),
    )
    ax.set_yticks(y_idx)
    ax.set_yticklabels(labels, fontsize=7.4)
    ax.set_xlim(37.0, 44.35)
    ax.set_xlabel("Episode Physical Clock (s)")
    ax.set_title("A. Last Detach -> Settle -> Exit -> DONE Across All 23 SL 40 ms V Deliveries")
    leg_items = [
        Patch(fc="#95A5A6", ec=COL_DARK, label="Detach -> Settle (med 0.21 s)"),
        Patch(fc=COL_B, ec=COL_DARK, label="Settle -> Exit (med +1.25 s)"),
        Patch(fc=COL_J, ec=COL_DARK, label="Exit -> DONE (med 0.83 s, J=1)"),
        Patch(
            fc="#F5B041", ec=COL_DARK, hatch="//", label="Sustained exit OK, cut off before DONE"
        ),
        Patch(
            fc="#F1948A", ec=COL_RED, hatch="xx", label="Cut off before sustained exit / tail fail"
        ),
    ]
    ax.legend(handles=leg_items, loc="lower left", fontsize=7.2)

    # Panel B: Remaining budget at detach across R42-A Stage C (B vs V 0ms vs V 40ms)
    ax = axes[1]
    r42a_c = [
        x
        for x in dl["r42a_all_timing_segments"]
        if x["source"] == "R42A_C" and x["at42"] == 1 and x["rem_budget_at_detach_ms"] is not None
    ]
    groups = [
        ("B (0/40 ms)\nDelivered\n(n=12, 0 J)", [x for x in r42a_c if x["arm"] == "B"]),
        (
            "V 0 ms\nDelivered\n(n=12, 8 J)",
            [x for x in r42a_c if x["arm"] == "V" and x["delay_ms"] == 0],
        ),
        (
            "V 40 ms\nDelivered\n(n=14, 4 J)",
            [x for x in r42a_c if x["arm"] == "V" and x["delay_ms"] == 40],
        ),
    ]
    rng = np.random.default_rng(42)
    for gi, (_lbl, items) in enumerate(groups):
        rems_s = [min(5.2, float(x["rem_budget_at_detach_ms"]) / 1000.0) for x in items]
        jit = rng.uniform(-0.17, 0.17, size=len(items))
        for xj, rs, it in zip(jit, rems_s, items, strict=True):
            mk = "o" if it["J"] == 1 else ("^" if it["delivered_exit42"] == 1 else "x")
            mc = COL_J if it["J"] == 1 else (COL_B if it["delivered_exit42"] == 1 else COL_RED)
            sz = 55 if it["J"] == 1 else 48
            ax.scatter(
                [gi + xj],
                [rs],
                color=mc,
                marker=mk,
                s=sz,
                linewidths=1.3,
                edgecolor=COL_DARK if mk != "x" else None,
                zorder=5,
            )
        med_v = float(np.median([float(x["rem_budget_at_detach_ms"]) / 1000.0 for x in items]))
        ax.plot(
            [gi - 0.28, gi + 0.28],
            [min(5.2, med_v), min(5.2, med_v)],
            color=COL_DARK,
            lw=2.2,
            zorder=6,
        )
        # Put median label cleanly to the left or right with no dot collision
        x_lbl = gi - 0.30 if gi == 1 else gi
        ha_lbl = "right" if gi == 1 else "center"
        y_lbl = med_v if gi == 1 else min(5.35, med_v + 0.16)
        ax.text(
            x_lbl,
            y_lbl,
            f"med\n{med_v:.2f}s" if gi == 1 else f"med {med_v:.2f}s",
            ha=ha_lbl,
            va="center" if gi == 1 else "bottom",
            fontsize=7.5,
            fontweight="bold",
        )

    ax.axhspan(2.25, 2.55, color="#FFF3CD", alpha=0.85, zorder=1)
    ax.axhline(2.40, color=COL_DARK, lw=1.3, ls="--", zorder=2)
    ax.text(
        -0.46,
        2.62,
        "SL 40 ms ~2.40 s detach-to-J band\n(J=1 >= 2.60 s; no-J <= 2.22 s)",
        fontsize=7.3,
        fontweight="bold",
        color="#7D5A00",
        bbox=dict(boxstyle="round,pad=0.18", fc="#FFFDF0", ec="#D4AC0D", lw=0.6),
    )
    ax.annotate(
        "Offline L_LIFT_W (+0.52 s):\nR42A_C03 2.16s -> ~2.68s\n(skips redundant 2nd lift)",
        xy=(2.0, 2.68),
        xytext=(0.78, 4.30),
        fontsize=7.4,
        fontweight="bold",
        color="#1F618D",
        arrowprops=dict(arrowstyle="->", color="#1F618D", lw=1.4),
        bbox=dict(boxstyle="round,pad=0.24", fc="#EBF5FB", ec="#1F618D", lw=0.7),
    )
    ax.annotate(
        "",
        xy=(2.0, 2.68),
        xytext=(2.0, 2.16),
        arrowprops=dict(arrowstyle="->", color="#1F618D", lw=2.2),
    )

    ax.set_xticks([0, 1, 2])
    ax.set_xticklabels([g[0] for g in groups])
    ax.set_ylabel("Remaining Budget at Last Pad Detachment (s, capped at 5.2 s)")
    ax.set_xlim(-0.52, 2.48)
    ax.set_ylim(-0.1, 5.75)
    ax.set_title("B. Stage C Remaining Detach Budget & Offline L_LIFT_W Opportunity")
    ax.scatter(
        [],
        [],
        color=COL_J,
        marker="o",
        s=50,
        edgecolor=COL_DARK,
        label="Full J=1 (at42 + exit42 + DONE)",
    )
    ax.scatter(
        [],
        [],
        color=COL_B,
        marker="^",
        s=48,
        edgecolor=COL_DARK,
        label="delivered_exit42=1, no DONE",
    )
    ax.scatter([], [], color=COL_RED, marker="x", s=48, label="at42=1, failed exit42")
    ax.legend(loc="upper left", fontsize=7.3)

    fig.suptitle(
        "R42-A Priority Output #2: From Last Detachment to Sustained Exit & Acceptance",
        fontsize=12.4,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(FIG_DIR / "fig2_detach_to_exit_timing.png", dpi=300)
    plt.close(fig)


def plot_fig3(g_for: dict, stop80: dict, s_rows: list[dict], c_rows: list[dict]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(15.2, 5.7), gridspec_kw={"width_ratios": [1.18, 1.0]})

    # Panel A: Station B Reachability vs Min 3D Nose Clearance
    ax = axes[0]
    r42a_s_b = [
        r
        for r in s_rows
        if r.get("entered_station_b") == "1" and r.get("min_nose_b_raw_mm") != "NA"
    ]
    r42a_c_b = [
        r
        for r in c_rows
        if r.get("entered_station_b") == "1" and r.get("min_nose_b_raw_mm") != "NA"
    ]
    r41b_t10 = g_for["r41b_station_b_empirical_envelope"]["tightest_10"]

    ax.axvspan(
        375,
        445,
        color="#E9F7EF",
        alpha=0.55,
        zorder=0,
        label="Control B reach window B_SAFE_DX [375, 445] mm",
    )
    ax.axhline(
        1.0, color=COL_RED, lw=1.4, ls="--", zorder=2, label="Native collision margin (1.0 mm)"
    )
    ax.axhline(25.0, color=COL_J, lw=1.1, ls=":", zorder=2, label="Target safety floor (25.0 mm)")

    env = g_for["r41b_station_b_empirical_envelope"]
    ax.axhspan(
        env["p05_nose_b_raw_mm"],
        env["median_nose_b_raw_mm"],
        xmin=0.35,
        xmax=0.65,
        color=COL_GRAY,
        alpha=0.20,
        zorder=1,
    )
    ax.text(
        409.0,
        0.5 * (env["p05_nose_b_raw_mm"] + env["median_nose_b_raw_mm"]),
        f"R41-B p05–med band\n(189 runs: {env['p05_nose_b_raw_mm']:.1f}–{env['median_nose_b_raw_mm']:.1f} mm)",
        ha="center",
        va="center",
        fontsize=7.3,
        color="#444444",
    )

    r41_dx = [425.0 - float(t["max_base_x_b_mm"]) for t in r41b_t10]
    r41_ns = [float(t["min_nose_b_raw_mm"]) for t in r41b_t10]
    ax.scatter(
        r41_dx[1:],
        r41_ns[1:],
        color=COL_GRAY,
        marker="s",
        s=38,
        alpha=0.85,
        edgecolor=COL_DARK,
        lw=0.5,
        zorder=4,
        label="R41-B tightest Station-B arrivals (no dock guard)",
    )
    ax.scatter(
        [r41_dx[0]],
        [r41_ns[0]],
        color=COL_RED,
        marker="X",
        s=110,
        edgecolor="black",
        lw=0.8,
        zorder=6,
        label="R41-B C51 B STOP (0.98 mm, maxX=48.6 mm)",
    )

    s_dx = [425.0 - float(r["max_base_x_b_mm"]) for r in r42a_s_b]
    s_ns = [float(r["min_nose_b_raw_mm"]) for r in r42a_s_b]
    cb_dx = [425.0 - float(r["max_base_x_b_mm"]) for r in r42a_c_b if r["arm"] == "B"]
    cb_ns = [float(r["min_nose_b_raw_mm"]) for r in r42a_c_b if r["arm"] == "B"]
    cv_dx = [425.0 - float(r["max_base_x_b_mm"]) for r in r42a_c_b if r["arm"] == "V"]
    cv_ns = [float(r["min_nose_b_raw_mm"]) for r in r42a_c_b if r["arm"] == "V"]

    ax.scatter(
        s_dx,
        s_ns,
        color=COL_TEAL,
        marker="D",
        s=34,
        alpha=0.9,
        edgecolor=COL_DARK,
        lw=0.4,
        zorder=5,
        label=f"R42-A Stage S (n={len(s_dx)}, min {min(s_ns):.1f} mm)",
    )
    ax.scatter(
        cb_dx,
        cb_ns,
        color=COL_B,
        marker="o",
        s=34,
        alpha=0.85,
        edgecolor=COL_DARK,
        lw=0.4,
        zorder=5,
        label=f"R42-A Stage C B (n={len(cb_dx)}, min {min(cb_ns):.1f} mm)",
    )
    ax.scatter(
        cv_dx,
        cv_ns,
        color=COL_V,
        marker="^",
        s=38,
        alpha=0.85,
        edgecolor=COL_DARK,
        lw=0.4,
        zorder=5,
        label=f"R42-A Stage C V (n={len(cv_ns)}, min {min(cv_ns):.1f} mm)",
    )

    n_b_tot = len(s_dx) + len(cb_dx) + len(cv_dx)
    ax.annotate(
        "R41-B C51 B\nTable B crash\n(0.98 mm)",
        xy=(r41_dx[0], r41_ns[0]),
        xytext=(382, 8.5),
        fontsize=7.8,
        fontweight="bold",
        color=COL_RED,
        arrowprops=dict(arrowstyle="->", color=COL_RED, lw=1.2),
        bbox=dict(boxstyle="round,pad=0.2", fc="#FFF0F0", ec=COL_RED, lw=0.6),
    )
    ax.annotate(
        f"ALL {n_b_tot} R42-A Station-B arrivals:\n0/{n_b_tot} stops, min 40.11 mm\n4.53 s approach (vs 4.57 s R41-B)",
        xy=(415.2, 41.6),
        xytext=(378, 33.5),
        fontsize=7.8,
        fontweight="bold",
        color="#145A32",
        arrowprops=dict(arrowstyle="->", color=COL_J, lw=1.3),
        bbox=dict(boxstyle="round,pad=0.25", fc="#E9F7EF", ec=COL_J, lw=0.8),
    )

    ax.set_xlabel("Station-B Reach Distance at Max Base X: dx_b = 425 − max_x (mm)")
    ax.set_ylabel("Minimum 3D Nose-to-Table-B Clearance (mm)")
    ax.set_xlim(370, 448)
    ax.set_ylim(-2, 51)
    ax.set_title("A. Station-B Docking Reachability vs 3D Nose Clearance")
    ax.legend(loc="lower right", fontsize=7.1)

    # Panel B: Guarded Table B vs Unguarded Table A
    ax = axes[1]
    all_b_r42a = [float(r["min_nose_b_raw_mm"]) for r in (r42a_s_b + r42a_c_b)]
    r42a_ta_t15 = stop80["r42a_all_96_table_a_nose"]["tightest_15"]
    r41b_ta_t10 = stop80["r41b_c_102_table_a_nose"]["tightest_10"]

    cats = [
        f"R42-A Table B\nGUARDED (y>0.55m)\nn={len(all_b_r42a)}, 0 stops",
        "R41-B Table A\nUNGUARDED (y≈0)\nTightest 10 / 102",
        "R42-A Table A\nUNGUARDED (y≈0)\nTightest 15 / 96",
    ]
    rng = np.random.default_rng(7)
    ax.boxplot(
        [all_b_r42a],
        positions=[0],
        widths=0.35,
        patch_artist=True,
        boxprops=dict(fc="#D4EFDF", ec=COL_J),
        medianprops=dict(color=COL_DARK, lw=2.0),
        showfliers=False,
    )
    ax.scatter(
        0 + rng.uniform(-0.14, 0.14, len(all_b_r42a)),
        all_b_r42a,
        color=COL_J,
        s=18,
        alpha=0.65,
        zorder=4,
    )

    r41_a_vals = [float(x["min_nose_a_raw_mm"]) for x in r41b_ta_t10]
    ax.scatter(
        1 + rng.uniform(-0.14, 0.14, len(r41_a_vals)),
        r41_a_vals,
        color=COL_GRAY,
        s=36,
        edgecolor=COL_DARK,
        lw=0.5,
        zorder=4,
    )
    ax.plot(
        [0.75, 1.25],
        [stop80["r41b_c_102_table_a_nose"]["median_raw_mm"]] * 2,
        color=COL_DARK,
        lw=2.0,
        ls="-.",
    )
    ax.text(
        1.0,
        stop80["r41b_c_102_table_a_nose"]["median_raw_mm"] + 1.0,
        f"all-102 med\n{stop80['r41b_c_102_table_a_nose']['median_raw_mm']:.1f} mm",
        ha="center",
        va="bottom",
        fontsize=7.4,
    )

    r42_a_vals = [float(x["min_nose_a_raw_mm"]) for x in r42a_ta_t15]
    ax.scatter(
        2 + rng.uniform(-0.14, 0.14, len(r42_a_vals) - 1),
        r42_a_vals[1:],
        color=COL_V,
        s=38,
        edgecolor=COL_DARK,
        lw=0.5,
        zorder=4,
    )
    ax.scatter(
        [2.0],
        [r42_a_vals[0]],
        color=COL_RED,
        marker="X",
        s=120,
        edgecolor="black",
        lw=0.8,
        zorder=6,
    )
    ax.plot(
        [1.75, 2.25],
        [stop80["r42a_all_96_table_a_nose"]["median_raw_mm"]] * 2,
        color=COL_DARK,
        lw=2.0,
        ls="-.",
    )
    ax.text(
        2.0,
        stop80["r42a_all_96_table_a_nose"]["median_raw_mm"] + 1.0,
        f"all-96 med\n{stop80['r42a_all_96_table_a_nose']['median_raw_mm']:.1f} mm",
        ha="center",
        va="bottom",
        fontsize=7.4,
    )

    ax.axhline(1.0, color=COL_RED, lw=1.4, ls="--", zorder=2)
    ax.annotate(
        "STOP #80 R42A_C40 V\n0.872 mm (Table A)\n+ 5 runs < 10.3 mm!",
        xy=(2.0, 0.872),
        xytext=(0.82, 4.5),
        fontsize=7.8,
        fontweight="bold",
        color=COL_RED,
        arrowprops=dict(arrowstyle="->", color=COL_RED, lw=1.3),
        bbox=dict(boxstyle="round,pad=0.25", fc="#FFF0F0", ec=COL_RED, lw=0.7),
    )
    ax.text(
        0.0,
        49.8,
        f"min = 40.11 mm\n0 / {len(all_b_r42a)} stops",
        ha="center",
        va="top",
        fontsize=8.0,
        fontweight="bold",
        color="#145A32",
        bbox=dict(boxstyle="round,pad=0.2", fc="#E9F7EF", ec=COL_J, lw=0.6),
    )

    ax.set_xticks([0, 1, 2])
    ax.set_xticklabels(cats, fontsize=8.0)
    ax.set_ylabel("Minimum 3D Nose-to-Table Clearance (mm)")
    ax.set_xlim(-0.5, 2.55)
    ax.set_ylim(-2, 51.5)
    ax.set_title("B. Guarded Table B vs Unguarded Table A (Symmetric Fix Needed)")

    fig.suptitle(
        "R42-A Priority Output #3: Shared Safe Docking Eliminated Table-B Stops & Exposed Table-A Symmetry Gap",
        fontsize=12.0,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(FIG_DIR / "fig3_docking_reach_and_nose.png", dpi=300)
    plt.close(fig)


def main() -> None:
    _setup_style()
    recount_data = _load_json("recount.json")
    stop80 = _load_json("stop_80_autopsy.json")
    g_for = _load_json("g_forensics.json")
    dl = _load_json("dl_offline_analysis.json")
    s_rows = _load_csv("ledgers/S.csv")
    c_rows = _load_csv("ledgers/C.csv")
    plot_fig1(recount_data, stop80)
    plot_fig2(dl)
    plot_fig3(g_for, stop80, s_rows, c_rows)
    for p in sorted(FIG_DIR.glob("*.png")):
        print("WROTE:", p.name, p.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
