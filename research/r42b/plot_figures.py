"""Generate the 3 priority publication figures for R42-B closeout report.

Reads strictly from sanitized JSON/CSV artifacts in `reports/r42b/` (zero host paths, zero physics).
Outputs 300 DPI PNGs into `reports/r42b/figures/`:
  1. `fig1_confirmatory_c_and_x.png`: Full 64/64 confirmatory Stage C (PASS), full 40/40
     transfer-cost Stage X across F1/F2/F3/F4/F6, and stratified 95% CIs + 6-template equal-weight diff.
  2. `fig2_detach_to_exit_and_dl.png`: Priority Output #2 — Last detachment to sustained exit &
     DONE across all 33 R42-B SL 40 ms deliveries (zero-overlap ~2.5 s boundary) + Stage D (PASSED)
     vs out-of-sample Stage L negative result, L03 counterexample, and STOP #251 autopsy callout.
  3. `fig3_ab_docking_251_zero_stops.png`: Priority Output #3 — Symmetric Table A + Table B
     R42B_SAFE_DOCK_V2 across all 251 consecutive cold-start runs (0/251 safety stops) contrasted
     against R41-B C51 B (0.98 mm) and R42-A C40 V (0.87 mm) historical crashes.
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
REPORT = ROOT / "reports/r42b"
FIG_DIR = REPORT / "figures"

COL_B = "#4C72B0"
COL_V = "#DD8452"
COL_L = "#8172B3"
COL_J = "#2CA02C"
COL_RED = "#C44E52"
COL_GRAY = "#7F7F7F"
COL_DARK = "#222222"
COL_TEAL = "#17BECF"


def _setup_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 9.3,
            "axes.titlesize": 10.3,
            "axes.titleweight": "bold",
            "axes.labelsize": 9.3,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.25,
            "grid.linestyle": "--",
            "legend.frameon": True,
            "legend.framealpha": 0.94,
            "legend.fontsize": 7.8,
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def _load_json(name: str) -> dict:
    return json.loads((REPORT / name).read_text(encoding="utf-8"))


def _load_csv(rel: str) -> list[dict[str, str]]:
    with (REPORT / rel).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def plot_fig1(recount_data: dict) -> None:
    fig, axes = plt.subplots(
        1, 3, figsize=(17.6, 5.7), gridspec_kw={"width_ratios": [1.14, 1.24, 1.18]}
    )
    sc = recount_data["stage_c"]
    sx = recount_data["stage_x"]
    six_eq = recount_data["descriptive_six_template_equal_weight"]

    # Panel A: Full 64/64 Confirmatory Stage C (B vs V)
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
        label="Control B (WG+REC+SafeDockV2)",
        color=COL_B,
        edgecolor=COL_DARK,
        lw=0.7,
    )
    bars_v = ax.bar(
        x + w / 2,
        v_rates,
        w,
        label="Candidate V (H40_V2+SafeDockV2)",
        color=COL_V,
        edgecolor=COL_DARK,
        lw=0.7,
    )
    for bar, m in zip(bars_b, metrics, strict=True):
        val = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            val + 1.3,
            f"{m[1]['control']}/64\n({val:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=7.3,
            color=COL_B,
            fontweight="bold",
        )
    for bar, m in zip(bars_v, metrics, strict=True):
        val = bar.get_height()
        p = m[1]["mcnemar_two_sided_p"]
        p_txt = f"p={p:.5f}" if p < 0.01 else f"p={p:.4f}"
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            val + 1.3,
            f"{m[1]['candidate']}/64\n({val:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=7.3,
            color="#B2511B",
            fontweight="bold",
        )
        top_y = max(val, m[1]["control_rate"] * 100.0) + 12.6
        ax.text(
            bar.get_x() - 0.02,
            top_y,
            f"+{m[1]['diff_pp']:.2f} pp\n{m[1]['wins']}W/{m[1]['losses']}L\n{p_txt}",
            ha="center",
            va="bottom",
            fontsize=7.0,
            bbox=dict(boxstyle="round,pad=0.2", fc="#FFF7EE", ec="#DD8452", lw=0.6),
        )
    ax.text(
        0.98,
        0.97,
        "CONFIRMATORY PASS (64/64)\n0 stops | 0 faults | 0 false_public\nTime: 20F/4S (p=0.00154)",
        transform=ax.transAxes,
        ha="right",
        va="top",
        fontsize=7.3,
        fontweight="bold",
        color="#145A32",
        bbox=dict(boxstyle="round,pad=0.25", fc="#E9F7EF", ec=COL_J, lw=0.8),
    )
    ax.set_xticks(x)
    ax.set_xticklabels([m[0] for m in metrics])
    ax.set_ylabel("Success Rate (%)")
    ax.set_ylim(0, 102)
    ax.set_title("A. Full Confirmatory Stage C (64/64 SL Pairs)")
    ax.legend(loc="upper left", fontsize=7.2)

    # Panel B: Full 40/40 Transfer-Cost Stage X (F1, F2, F3, F4, F6 + Overall)
    ax = axes[1]
    tmpls = ["F1", "F2", "F3", "F4", "F6", "Overall\n(40 pr)"]
    t_dicts = [sx["by_template"][t] for t in ("F1", "F2", "F3", "F4", "F6")] + [sx]
    tx = np.arange(len(tmpls))
    tw = 0.20
    b_at = [100.0 * d["at42"]["control_rate"] for d in t_dicts]
    v_at = [100.0 * d["at42"]["candidate_rate"] for d in t_dicts]
    b_j = [100.0 * d["J"]["control_rate"] for d in t_dicts]
    v_j = [100.0 * d["J"]["candidate_rate"] for d in t_dicts]

    ax.bar(tx - 1.5 * tw, b_at, tw, color="#A6CEE3", edgecolor=COL_DARK, lw=0.5, label="B at42")
    ax.bar(tx - 0.5 * tw, v_at, tw, color="#FDBE85", edgecolor=COL_DARK, lw=0.5, label="V at42")
    ax.bar(tx + 0.5 * tw, b_j, tw, color=COL_B, edgecolor=COL_DARK, lw=0.6, label="B J (strict)")
    ax.bar(tx + 1.5 * tw, v_j, tw, color=COL_V, edgecolor=COL_DARK, lw=0.6, label="V J (strict)")

    for i, d in enumerate(t_dicts):
        dt = d["time_cost"]["mean_saved_s"]
        dj = d["J"]["diff_pp"]
        col = "#145A32" if dj >= 0 and dt >= 0 else COL_RED
        sign_j = "+" if dj >= 0 else ""
        sign_t = "+" if dt >= 0 else ""
        ax.text(
            tx[i],
            103.0,
            f"J {sign_j}{dj:.1f}pp\n{sign_t}{dt:.2f}s",
            ha="center",
            va="bottom",
            fontsize=6.9,
            fontweight="bold",
            color=col,
        )
    ax.axvline(4.5, color=COL_GRAY, lw=1.0, ls=":")
    ax.text(
        0.02,
        0.03,
        "Overall X (40/40): at42 +10.0 pp (5W/1L), J +7.5 pp (5W/2L)\n"
        "Time saved: +0.870 s (26F/9S, sign p=0.00599)\n"
        "Honest negative cell: F3 J 5->4 (-12.5 pp, -1.93 s)",
        transform=ax.transAxes,
        ha="left",
        va="bottom",
        fontsize=7.0,
        bbox=dict(boxstyle="round,pad=0.22", fc="#F8F9FA", ec=COL_GRAY, lw=0.6),
    )
    ax.set_xticks(tx)
    ax.set_xticklabels(tmpls)
    ax.set_ylabel("Success Rate (%)")
    ax.set_ylim(0, 132)
    ax.set_title("B. Full Transfer-Cost Stage X (40/40 Pairs, 5 Templates)")
    ax.legend(loc="upper center", ncol=4, fontsize=6.9, columnspacing=0.9, handlelength=1.2)

    # Panel C: Forest plot of paired effects & stratified 95% bootstrap CIs
    ax = axes[2]
    rows_c = [
        (
            "Stage C at42 (64/64)\nPrimary (p=0.00258)",
            sc["at42"]["diff_pp"],
            sc["at42"]["bootstrap_95ci_pp"],
            COL_V,
        ),
        (
            "Stage C exit42 (64/64)\n(p=0.0118)",
            sc["delivered_exit42"]["diff_pp"],
            None,
            "#D95F02",
        ),
        (
            "Stage C J (64/64)\n(CI > 0, McNemar p=0.092)",
            sc["J"]["diff_pp"],
            sc["J"]["bootstrap_95ci_pp"],
            COL_J,
        ),
        ("C SL 0 ms at42 (n=32)", sc["by_delay"]["0ms"]["at42"]["diff_pp"], None, "#E67E22"),
        (
            "C SL 40 ms at42 (n=32, p=0.039)",
            sc["by_delay"]["40ms"]["at42"]["diff_pp"],
            None,
            "#E7298A",
        ),
        ("C SL 0 ms J (n=32)", sc["by_delay"]["0ms"]["J"]["diff_pp"], None, "#1B9E77"),
        ("C SL 40 ms J (n=32)", sc["by_delay"]["40ms"]["J"]["diff_pp"], None, "#66A61E"),
        ("Stage X Overall at42 (40/40)", sx["at42"]["diff_pp"], None, COL_B),
        ("Stage X Overall J (40/40)", sx["J"]["diff_pp"], None, "#34495E"),
        ("6-Tmpl Eq-Wt at42 (desc.)", six_eq["at42_mean_diff_pp"], None, COL_TEAL),
        ("6-Tmpl Eq-Wt J (desc.)", six_eq["J_mean_diff_pp"], None, "#5DADE2"),
    ]
    y_pos = np.arange(len(rows_c))[::-1]
    ax.axvline(0, color=COL_DARK, lw=1.0, ls="--", alpha=0.85)
    for y, (_lbl, pt, ci, col) in zip(y_pos, rows_c, strict=True):
        if ci is not None:
            ax.plot([ci[0], ci[1]], [y, y], color=col, lw=3.0, alpha=0.95)
            ax.scatter([pt], [y], color=col, edgecolor=COL_DARK, s=56, zorder=5)
            ax.text(
                ci[1] + 1.2,
                y,
                f"{pt:+.2f} [{ci[0]:+.1f}, {ci[1]:+.1f}]",
                ha="left",
                va="center",
                fontsize=7.0,
                fontweight="bold",
                color=col,
            )
        else:
            ax.scatter([pt], [y], color=col, edgecolor=COL_DARK, s=46, zorder=5)
            ax.text(
                pt + 1.6,
                y,
                f"{pt:+.2f} pp",
                ha="left",
                va="center",
                fontsize=7.2,
                fontweight="bold",
                color=col,
            )
    ax.set_yticks(y_pos)
    ax.set_yticklabels([r[0] for r in rows_c], fontsize=7.5)
    ax.set_xlim(-6, 59)
    ax.set_ylim(-0.8, len(rows_c) - 0.2)
    ax.set_xlabel("Paired Difference V − B (percentage points)")
    ax.set_title("C. Paired Effects, 95% CIs & 6-Tmpl Summary")
    ax.text(
        0.98,
        0.02,
        "C both-credible time (n=11):\n10F/1S, med +0.97 s (p=0.0117)\nC exact 64-pr bounds = point est.",
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=6.9,
        bbox=dict(boxstyle="round,pad=0.2", fc="#F7FAFC", ec=COL_B, lw=0.6),
    )

    fig.suptitle(
        "R42-B Full Confirmatory Stage C (64/64 PASS) & Full Transfer-Cost Stage X (40/40 Positive Transfer)",
        fontsize=12.4,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / "fig1_confirmatory_c_and_x.png", dpi=300)
    plt.close(fig)


def plot_fig2(dl: dict, recount_data: dict) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(16.2, 7.2), gridspec_kw={"width_ratios": [1.36, 1.0]})

    # Panel A: Stacked timeline from last pad detachment across ALL 33 R42-B SL 40 ms deliveries
    ax = axes[0]
    all_sl40 = [
        x
        for k in ("timing_c_sl40", "timing_d", "timing_l")
        for x in dl[k]
        if x["at42"] == 1 and x["last_detach_ms"] is not None
    ]
    all_sl40.sort(key=lambda x: float(x["last_detach_ms"]))
    y_idx = np.arange(len(all_sl40))[::-1]
    labels = []
    for y, item in zip(y_idx, all_sl40, strict=True):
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
        lw = int(item.get("lift_w_handoffs", 0))
        bid_short = item["block_id"].replace("R42B_", "")
        tag = f"{bid_short} {item['arm']}" + (" [lw]" if lw > 0 else "")
        labels.append(tag)

        x0 = max(36.8, det_s)
        if det_s < 36.8:
            ax.barh(y, 3.85, left=36.8, height=0.66, color="#D4EFDF", edgecolor=COL_J, lw=0.8)
            ax.text(
                36.90,
                y,
                f"Early 2-att: detach {det_s:.2f}s -> exit {ex_s:.2f}s -> DONE {done_s:.2f}s (J=1)",
                va="center",
                fontsize=6.8,
                color="#145A32",
                fontweight="bold",
            )
            continue
        if set_s > x0:
            ax.barh(
                y,
                min(42.0, set_s) - x0,
                left=x0,
                height=0.66,
                color="#95A5A6",
                edgecolor=COL_DARK,
                lw=0.35,
            )
        if ex_s is not None and ex_s > set_s:
            ax.barh(
                y,
                min(42.0, ex_s) - max(x0, set_s),
                left=max(x0, set_s),
                height=0.66,
                color=COL_L if lw > 0 else COL_B,
                edgecolor=COL_DARK,
                lw=0.35,
            )
            if done_s is not None and done_s > ex_s:
                ax.barh(
                    y,
                    min(42.0, done_s) - ex_s,
                    left=ex_s,
                    height=0.66,
                    color=COL_J,
                    edgecolor=COL_DARK,
                    lw=0.35,
                )
                ax.text(
                    done_s + 0.06,
                    y,
                    f"J=1 ({42.0 - det_s:.2f}s)" + (" [lw=1]" if lw > 0 else ""),
                    va="center",
                    fontsize=6.8,
                    color="#145A32",
                    fontweight="bold",
                )
            elif deliv_exit:
                ax.barh(
                    y,
                    42.0 - ex_s,
                    left=ex_s,
                    height=0.66,
                    color="#F5B041",
                    edgecolor=COL_DARK,
                    lw=0.35,
                    hatch="//",
                )
                ax.text(
                    42.06,
                    y,
                    f"Exit OK, no DONE ({42.0 - det_s:.2f}s)",
                    va="center",
                    fontsize=6.6,
                    color="#A04000",
                )
            else:
                ax.barh(
                    y,
                    42.0 - ex_s,
                    left=ex_s,
                    height=0.66,
                    color="#F1948A",
                    edgecolor=COL_RED,
                    lw=0.4,
                    hatch="xx",
                )
                ax.text(
                    42.06,
                    y,
                    f"1st exit, tail fail ({42.0 - det_s:.2f}s)",
                    va="center",
                    fontsize=6.6,
                    color=COL_RED,
                )
        else:
            ax.barh(
                y,
                42.0 - max(x0, set_s),
                left=max(x0, set_s),
                height=0.66,
                color="#F1948A",
                edgecolor=COL_RED,
                lw=0.4,
                hatch="xx",
            )
            ax.text(
                42.06,
                y,
                f"No exit ({42.0 - det_s:.2f}s)",
                va="center",
                fontsize=6.6,
                color=COL_RED,
            )

    ax.axvline(42.0, color=COL_RED, lw=1.8, ls="--")
    ax.axvline(39.50, color=COL_DARK, lw=1.2, ls=":", alpha=0.85)
    ax.annotate(
        "Reproduced ZERO-OVERLAP\n~2.50 s boundary (33 runs):\nALL 11 J=1 <= 39.23 s (>=2.77s)\nALL 22 no-J >= 39.72 s (<=2.28s)",
        xy=(39.50, 14.5),
        xytext=(36.95, 13.5),
        fontsize=7.1,
        fontweight="bold",
        color=COL_DARK,
        arrowprops=dict(arrowstyle="->", color=COL_DARK, lw=1.1),
        bbox=dict(boxstyle="round,pad=0.25", fc="#FFFDE7", ec=COL_DARK, lw=0.7),
    )
    ax.set_yticks(y_idx)
    ax.set_yticklabels(labels, fontsize=6.7)
    ax.set_xlim(36.8, 44.55)
    ax.set_xlabel("Episode Physical Clock (s)")
    ax.set_title("A. Detach -> Settle -> Exit -> DONE Across All 33 R42-B SL 40 ms Deliveries")
    leg_items = [
        Patch(fc="#95A5A6", ec=COL_DARK, label="Detach -> Settle"),
        Patch(fc=COL_B, ec=COL_DARK, label="Settle -> Exit (B / V)"),
        Patch(fc=COL_L, ec=COL_DARK, label="Settle -> Exit (L_LIFT_W triggered)"),
        Patch(fc=COL_J, ec=COL_DARK, label="Exit -> DONE (J=1)"),
        Patch(
            fc="#F5B041", ec=COL_DARK, hatch="//", label="Sustained exit OK, cut off before DONE"
        ),
        Patch(
            fc="#F1948A", ec=COL_RED, hatch="xx", label="Cut off before sustained exit / tail fail"
        ),
    ]
    ax.legend(handles=leg_items, loc="lower left", fontsize=6.9)

    # Panel B: Stage D (8/8 PASSED) vs Out-of-Sample Stage L (5/24 complete -> NOT retained) + STOP #251
    ax = axes[1]
    sd = recount_data["stage_d"]
    sl = recount_data["stage_l"]
    cats = [
        "Stage D\nat42\n(8 pr)",
        "Stage D\nexit42\n(8 pr)",
        "Stage D\nJ\n(8 pr)",
        "Stage L\nat42\n(5 pr)",
        "Stage L\nexit42\n(5 pr)",
        "Stage L\nJ\n(5 pr)",
    ]
    v_vals = [
        100.0 * sd["at42"]["control_rate"],
        100.0 * sd["delivered_exit42"]["control_rate"],
        100.0 * sd["J"]["control_rate"],
        100.0 * sl["at42"]["control_rate"],
        100.0 * sl["delivered_exit42"]["control_rate"],
        100.0 * sl["J"]["control_rate"],
    ]
    l_vals = [
        100.0 * sd["at42"]["candidate_rate"],
        100.0 * sd["delivered_exit42"]["candidate_rate"],
        100.0 * sd["J"]["candidate_rate"],
        100.0 * sl["at42"]["candidate_rate"],
        100.0 * sl["delivered_exit42"]["candidate_rate"],
        100.0 * sl["J"]["candidate_rate"],
    ]
    v_cnts = [
        f"{sd['at42']['control']}/8",
        f"{sd['delivered_exit42']['control']}/8",
        f"{sd['J']['control']}/8",
        f"{sl['at42']['control']}/5",
        f"{sl['delivered_exit42']['control']}/5",
        f"{sl['J']['control']}/5",
    ]
    l_cnts = [
        f"{sd['at42']['candidate']}/8",
        f"{sd['delivered_exit42']['candidate']}/8",
        f"{sd['J']['candidate']}/8",
        f"{sl['at42']['candidate']}/5",
        f"{sl['delivered_exit42']['candidate']}/5",
        f"{sl['J']['candidate']}/5",
    ]
    bx = np.arange(len(cats))
    bw = 0.36
    b1 = ax.bar(
        bx - bw / 2,
        v_vals,
        bw,
        color=COL_V,
        edgecolor=COL_DARK,
        lw=0.7,
        label="Control V (H40_V2)",
    )
    b2 = ax.bar(
        bx + bw / 2,
        l_vals,
        bw,
        color=COL_L,
        edgecolor=COL_DARK,
        lw=0.7,
        label="Candidate L (V + L_LIFT_W)",
    )
    for bar, txt in zip(b1, v_cnts, strict=True):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 1.5,
            txt,
            ha="center",
            va="bottom",
            fontsize=7.3,
            fontweight="bold",
            color="#B2511B",
        )
    for bar, txt in zip(b2, l_cnts, strict=True):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 1.5,
            txt,
            ha="center",
            va="bottom",
            fontsize=7.3,
            fontweight="bold",
            color="#4A235A",
        )
    ax.axvline(2.5, color=COL_DARK, lw=1.2, ls="--")
    ax.text(
        1.0,
        108.5,
        "Stage D Screening (8/8)\nGATE PASSED\nlw=1 in D01,D04,D06 -> 3/3 J=1\n0 V-only losses",
        ha="center",
        va="top",
        fontsize=7.2,
        fontweight="bold",
        color="#145A32",
        bbox=dict(boxstyle="round,pad=0.25", fc="#E9F7EF", ec=COL_J, lw=0.7),
    )
    ax.text(
        4.0,
        108.5,
        "Out-of-Sample Stage L (5/24)\nNOT RETAINED\nat42: 1W/4L (-60 pp) | J: 1W/1L (0 pp)\n24-pr J bounds: [-79.2, +79.2] pp",
        ha="center",
        va="top",
        fontsize=7.1,
        fontweight="bold",
        color=COL_RED,
        bbox=dict(boxstyle="round,pad=0.25", fc="#FFF0F0", ec=COL_RED, lw=0.7),
    )
    ax.text(
        0.50,
        -0.30,
        "Key Counterexample (R42B_L03): L_LIFT_W fired cleanly at tick 4092 (ee_z=603.9 mm, obj_z=595.3 mm),\n"
        "but pre-handoff async drift left only 1.08 s -> stuck in PRE_PLACE while V reached at42=1.\n"
        "GLOBAL STOP #251 (R42B_L06 V): Arm-neutral 1-tick deadline race under 40 ms delay (cid=1137:\n"
        "propose tick 4194 -> write tick 4199 < 4200 -> MuJoCo rx_tick=4200 late=True -> integrity_fault=1).",
        transform=ax.transAxes,
        ha="center",
        va="top",
        fontsize=7.0,
        bbox=dict(boxstyle="round,pad=0.28", fc="#FDFEFE", ec=COL_GRAY, lw=0.7),
    )
    ax.set_xticks(bx)
    ax.set_xticklabels(cats, fontsize=7.6)
    ax.set_ylabel("Success Rate (%)")
    ax.set_ylim(0, 114)
    ax.set_title("B. Screening (Stage D) vs Out-of-Sample Validation (Stage L)")
    ax.legend(loc="center left", bbox_to_anchor=(0.01, 0.70), fontsize=7.3)

    fig.suptitle(
        "R42-B Priority Output #2: Detach-to-Exit Boundary & Honest Out-of-Sample Negative Result for L_LIFT_W",
        fontsize=12.2,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0.08, 1, 0.95])
    fig.savefig(FIG_DIR / "fig2_detach_to_exit_and_dl.png", dpi=300)
    plt.close(fig)


def plot_fig3(safety: dict) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(15.8, 5.8), gridspec_kw={"width_ratios": [1.18, 1.02]})

    # Load all 251 executed R42-B ledger rows
    stage_rows = {}
    all_a_mm = []
    all_b_mm = []
    for st in ("S", "C", "X", "D", "L"):
        rows = _load_csv(f"ledgers/{st}.csv")
        stage_rows[st] = rows
        for r in rows:
            if r.get("min_nose_a_raw_mm", "NA") != "NA":
                all_a_mm.append(float(r["min_nose_a_raw_mm"]))
            if r.get("entered_station_b") == "1" and r.get("min_nose_b_raw_mm", "NA") != "NA":
                all_b_mm.append(float(r["min_nose_b_raw_mm"]))

    # Panel A: Station-B reachability vs Min 3D Nose Clearance across ALL 222 R42-B arrivals
    ax = axes[0]
    ax.axvspan(
        375,
        445,
        color="#E9F7EF",
        alpha=0.55,
        zorder=0,
        label="B_SAFE_DX reach window [375, 445] mm",
    )
    ax.axhline(
        1.0, color=COL_RED, lw=1.4, ls="--", zorder=2, label="Native collision margin (1.0 mm)"
    )
    ax.axhline(25.0, color=COL_J, lw=1.1, ls=":", zorder=2, label="Target safety band (25.0 mm)")

    # Historical R41-B C51 B Table-B crash reference point (from sealed R42-A forensics: maxX=48.6 mm -> dx=376.4 mm, nose=0.977 mm)
    ax.scatter(
        [376.4],
        [0.977],
        color=COL_RED,
        marker="X",
        s=115,
        edgecolor="black",
        lw=0.8,
        zorder=6,
        label="R41-B C51 B crash (0.98 mm, unguarded)",
    )

    stage_styles = [
        ("S", COL_TEAL, "D", 32, "Stage S"),
        ("C", COL_B, "o", 26, "Stage C"),
        ("X", COL_V, "^", 28, "Stage X (5 tmpl)"),
        ("D", COL_L, "s", 32, "Stage D"),
        ("L", "#E7298A", "P", 38, "Stage L"),
    ]
    for st, col, mk, sz, lbl in stage_styles:
        pts_b = [
            r
            for r in stage_rows[st]
            if r.get("entered_station_b") == "1"
            and r.get("min_nose_b_raw_mm", "NA") != "NA"
            and r.get("max_base_x_b_mm", "NA") != "NA"
        ]
        dxs = [425.0 - float(r["max_base_x_b_mm"]) for r in pts_b]
        nss = [float(r["min_nose_b_raw_mm"]) for r in pts_b]
        ax.scatter(
            dxs,
            nss,
            color=col,
            marker=mk,
            s=sz,
            alpha=0.82,
            edgecolor=COL_DARK,
            lw=0.35,
            zorder=5,
            label=f"{lbl} (n={len(dxs)}, min {min(nss):.1f} mm)",
        )

    ax.annotate(
        "R41-B C51 B\nTable B crash\n(0.98 mm)",
        xy=(376.4, 0.977),
        xytext=(381.0, 9.5),
        fontsize=7.6,
        fontweight="bold",
        color=COL_RED,
        arrowprops=dict(arrowstyle="->", color=COL_RED, lw=1.2),
        bbox=dict(boxstyle="round,pad=0.2", fc="#FFF0F0", ec=COL_RED, lw=0.6),
    )
    tb = safety["table_b_summary"]
    ax.annotate(
        f"ALL {tb['n']} R42-B Station-B arrivals:\n"
        f"0/{tb['n']} stops | min {tb['min_raw_mm']:.2f} mm | med {tb['median_raw_mm']:.2f} mm\n"
        f"dx_b in [{tb['dx_b_min_mm']:.1f}, {tb['dx_b_max_mm']:.1f}] mm (100% inside window)",
        xy=(412.0, 42.4),
        xytext=(377.5, 56.5),
        fontsize=7.4,
        fontweight="bold",
        color="#145A32",
        arrowprops=dict(arrowstyle="->", color=COL_J, lw=1.3),
        bbox=dict(boxstyle="round,pad=0.25", fc="#E9F7EF", ec=COL_J, lw=0.8),
    )
    ax.set_xlabel("Station-B Reach Distance at Max Base X: dx_b = 425 − max_x (mm)")
    ax.set_ylabel("Minimum 3D Nose-to-Table-B Clearance (mm)")
    ax.set_xlim(370, 448)
    ax.set_ylim(-3, 68)
    ax.set_title("A. Station-B Docking Reachability vs 3D Nose Clearance (n=222)")
    ax.legend(loc="lower right", fontsize=6.9, ncol=2)

    # Panel B: Symmetric Table A + Table B Protection (0 / 251 Safety Stops vs R41-B & R42-A Crashes)
    ax = axes[1]
    ta = safety["table_a_summary"]
    rng = np.random.default_rng(7)

    # Historical crashes vs R42-B distributions
    positions = [0, 1, 2, 3]
    xlabels = [
        "R41-B Table B\n(Unguarded)\nC51 B STOP",
        "R42-A Table A\n(Unguarded)\nC40 V STOP",
        f"R42-B Table A\n(SafeDock V2)\nn={ta['n']} | 0 stops",
        f"R42-B Table B\n(SafeDock V2)\nn={tb['n']} | 0 stops",
    ]
    ax.axhline(1.0, color=COL_RED, lw=1.4, ls="--", label="Native collision margin (1.0 mm)")

    # Plot historical crashes
    ax.scatter([0], [0.977], color=COL_RED, marker="X", s=135, edgecolor="black", lw=0.9, zorder=6)
    ax.text(
        0,
        4.2,
        "0.98 mm\nCRASH\n(R41-B #102)",
        ha="center",
        va="bottom",
        fontsize=7.3,
        fontweight="bold",
        color=COL_RED,
    )
    ax.scatter([1], [0.872], color=COL_RED, marker="X", s=135, edgecolor="black", lw=0.9, zorder=6)
    ax.text(
        1,
        4.2,
        "0.87 mm\nCRASH\n(R42-A #80)",
        ha="center",
        va="bottom",
        fontsize=7.3,
        fontweight="bold",
        color=COL_RED,
    )

    # Plot R42-B Table A & Table B jittered clouds + box quantiles
    for pos, vals, col in [(2, all_a_mm, COL_V), (3, all_b_mm, COL_J)]:
        jit = rng.uniform(-0.18, 0.18, size=len(vals))
        ax.scatter(
            pos + jit,
            vals,
            color=col,
            alpha=0.35,
            s=16,
            edgecolor="none",
            zorder=4,
        )
        q05, q50, q95 = np.percentile(vals, [5, 50, 95])
        vmin = float(min(vals))
        ax.plot([pos - 0.24, pos + 0.24], [q50, q50], color=COL_DARK, lw=2.3, zorder=6)
        ax.plot([pos, pos], [vmin, q95], color=COL_DARK, lw=1.2, zorder=5)
        ax.scatter([pos], [vmin], color=COL_DARK, marker="_", s=95, linewidths=2.2, zorder=6)
        ax.text(
            pos,
            vmin - 2.3,
            f"min {vmin:.2f} mm",
            ha="center",
            va="top",
            fontsize=7.3,
            fontweight="bold",
            color=COL_DARK,
        )
        ax.text(
            pos,
            q95 + 1.8,
            f"med {q50:.1f} mm\np05 {q05:.1f} mm",
            ha="center",
            va="bottom",
            fontsize=7.1,
            fontweight="bold",
            color="#145A32" if pos == 3 else "#A04000",
        )

    ax.text(
        0.03,
        0.97,
        "251 CONSECUTIVE COLD-START RUNS:\n"
        "• 0 / 251 safety stops (all 6 templates)\n"
        "• 0 / 251 collisions | 0 wrist stops\n"
        "• 0 / 251 unverified WG v2 retracts\n"
        f"• Min wrist A clearance: {safety['min_wrist_a_mm']:.2f} mm",
        transform=ax.transAxes,
        ha="left",
        va="top",
        fontsize=7.4,
        fontweight="bold",
        color="#145A32",
        bbox=dict(boxstyle="round,pad=0.28", fc="#E9F7EF", ec=COL_J, lw=0.8),
    )
    ax.set_xticks(positions)
    ax.set_xticklabels(xlabels, fontsize=7.6)
    ax.set_ylabel("Minimum 3D Nose-to-Table Clearance (mm)")
    ax.set_xlim(-0.55, 3.55)
    ax.set_ylim(-4, 68)
    ax.set_title("B. Symmetric Table A + B Protection vs Historical Crashes")

    fig.suptitle(
        "R42-B Priority Output #3: Symmetric SafeDock V2 Achieves 0 / 251 Safety Stops Across All 6 Templates",
        fontsize=12.4,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(FIG_DIR / "fig3_ab_docking_251_zero_stops.png", dpi=300)
    plt.close(fig)


def main() -> None:
    _setup_style()
    recount_data = _load_json("recount.json")
    dl = _load_json("dl_and_stop251_analysis.json")
    safety = _load_json("safety_ab_all251.json")
    plot_fig1(recount_data)
    plot_fig2(dl, recount_data)
    plot_fig3(safety)
    print("FIGURES_OK:", sorted(p.name for p in FIG_DIR.glob("*.png")))


if __name__ == "__main__":
    main()
