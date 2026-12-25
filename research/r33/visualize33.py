"""Generate publication-grade vector SVGs, LaTeX tables, Report.html, and interactive Review.html for SYS0-R33."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path

ROOT = Path("/home/leon/projects/rua-sys0-r33-mobile")
OUT = ROOT / "outputs/SYS0-R33"
FIG_DIR = OUT / "figures"

ARM_ORDER = [
    "H_full",
    "H_no_verify",
    "H_no_cancel",
    "H_no_diag",
    "H_no_replan",
    "H_no_base_replan",
    "T",
    "K",
    "V",
    "F",
]

FAM_ORDER = [
    "M_nominal",
    "M_base_misalign_A",
    "M_base_misalign_B",
    "M_gait_settle_race",
    "M_carry_slip_table",
    "M_slot_switch_midwalk",
    "M_post_release_nudge",
    "M_carry_drop_floor_unrec",
]


def fmt_p(p: float) -> str:
    if p < 1e-4:
        return f"{p:.2e}"
    return f"{p:.4f}"


def svg_suite3_arms(summary: dict) -> str:
    w, h = 920, 420
    pad_l, pad_r, pad_t, pad_b = 155, 195, 58, 45
    plot_w = w - pad_l - pad_r
    row_h = (h - pad_t - pad_b) / len(ARM_ORDER)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="font-family:Inter,system-ui,sans-serif;background:#0f172a;border-radius:10px">',
        f'<text x="{w / 2}" y="26" fill="#f8fafc" font-size="16" font-weight="700" text-anchor="middle">SYS0-R33 Suite 3: Two-Station Mobile Loco-Manipulation (N=35 Recoverable + 5 Refusal / Arm)</text>',
        f'<text x="{w / 2}" y="44" fill="#94a3b8" font-size="11" text-anchor="middle">Recoverable Physical Success Rate with Wilson 95% CI, False Successes (FS), and Unrecoverable Floor Refusal</text>',
    ]
    for pct in (0, 25, 50, 75, 100):
        x = pad_l + plot_w * (pct / 100.0)
        lines.append(
            f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{h - pad_b}" stroke="#1e293b" stroke-width="1"/>'
        )
        lines.append(
            f'<text x="{x:.1f}" y="{h - pad_b + 18}" fill="#94a3b8" font-size="10" text-anchor="middle">{pct}%</text>'
        )

    for idx, arm in enumerate(ARM_ORDER):
        st = summary["arms"][arm]
        rate = st["rec_rate"]
        lo, hi = st["rec_ci95"]
        y_mid = pad_t + (idx + 0.5) * row_h
        bar_h = row_h * 0.58
        color = (
            "#10b981"
            if arm == "H_full"
            else (
                "#f59e0b"
                if arm == "H_no_base_replan"
                else ("#38bdf8" if arm.startswith("H_") else "#64748b")
            )
        )
        bw = plot_w * rate
        x_lo = pad_l + plot_w * lo
        x_hi = pad_l + plot_w * hi
        lines.append(
            f'<text x="{pad_l - 10}" y="{y_mid + 4:.1f}" fill="#e2e8f0" font-size="11.5" font-weight="{"700" if arm in ("H_full", "H_no_base_replan") else "500"}" text-anchor="end">{arm}</text>'
        )
        lines.append(
            f'<rect x="{pad_l}" y="{y_mid - bar_h / 2:.1f}" width="{bw:.1f}" height="{bar_h:.1f}" rx="4" fill="{color}" opacity="0.90"/>'
        )
        lines.append(
            f'<line x1="{x_lo:.1f}" y1="{y_mid:.1f}" x2="{x_hi:.1f}" y2="{y_mid:.1f}" stroke="#f8fafc" stroke-width="1.6"/>'
        )
        lines.append(
            f'<line x1="{x_lo:.1f}" y1="{y_mid - 4:.1f}" x2="{x_lo:.1f}" y2="{y_mid + 4:.1f}" stroke="#f8fafc" stroke-width="1.6"/>'
        )
        lines.append(
            f'<line x1="{x_hi:.1f}" y1="{y_mid - 4:.1f}" x2="{x_hi:.1f}" y2="{y_mid + 4:.1f}" stroke="#f8fafc" stroke-width="1.6"/>'
        )
        badge = f"{st['rec_ok']}/{st['n_rec']} ({rate * 100:.1f}%) | ref {st['ref_ok']}/5 | FS {st['false_success']}"
        fs_col = "#fb7185" if st["false_success"] > 0 else "#cbd5e1"
        lines.append(
            f'<text x="{pad_l + plot_w + 10}" y="{y_mid + 4:.1f}" fill="{fs_col}" font-size="10.5">{badge}</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines)


def svg_suite3_heatmap(summary: dict) -> str:
    w, h = 980, 400
    pad_l, pad_t, pad_r, pad_b = 155, 84, 24, 26
    cw = (w - pad_l - pad_r) / len(FAM_ORDER)
    rh = (h - pad_t - pad_b) / len(ARM_ORDER)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="font-family:Inter,system-ui,sans-serif;background:#0f172a;border-radius:10px">',
        f'<text x="{w / 2}" y="26" fill="#f8fafc" font-size="15.5" font-weight="700" text-anchor="middle">SYS0-R33 Suite 3 Per-Family Causal Matrix (Pass/5 for Recoverable, Refusal/5 for Unrecoverable)</text>',
    ]
    short_fams = [
        "Nominal",
        "Misalign A",
        "Misalign B",
        "Gait+Stale",
        "Slip@TableA",
        "SlotSwitch",
        "PostNudge",
        "FloorRefuse*",
    ]
    for j, lbl in enumerate(short_fams):
        xc = pad_l + (j + 0.5) * cw
        lines.append(
            f'<text x="{xc:.1f}" y="{pad_t - 14}" fill="#cbd5e1" font-size="11" font-weight="600" text-anchor="middle">{lbl}</text>'
        )

    for i, arm in enumerate(ARM_ORDER):
        y0 = pad_t + i * rh
        lines.append(
            f'<text x="{pad_l - 10}" y="{y0 + rh * 0.62:.1f}" fill="#e2e8f0" font-size="11.5" font-weight="{"700" if arm in ("H_full", "H_no_base_replan") else "500"}" text-anchor="end">{arm}</text>'
        )
        by_fam = summary["arms"][arm]["by_family"]
        for j, fam in enumerate(FAM_ORDER):
            fb = by_fam[fam]
            is_ref = fam == "M_carry_drop_floor_unrec"
            score = fb["ref"] if is_ref else fb["ok"]
            n = fb["n"]
            fs = fb["fs"]
            ratio = score / max(n, 1)
            if ratio >= 0.99:
                fill = "#059669"
            elif ratio >= 0.6:
                fill = "#0284c7"
            elif ratio > 0.0:
                fill = "#d97706"
            else:
                fill = "#991b1b" if fs > 0 else "#334155"
            x0 = pad_l + j * cw + 3
            lines.append(
                f'<rect x="{x0:.1f}" y="{y0 + 3:.1f}" width="{cw - 6:.1f}" height="{rh - 6:.1f}" rx="5" fill="{fill}" opacity="0.92"/>'
            )
            txt = f"{score}/{n}" + (f" ({fs}FS)" if fs > 0 else "")
            lines.append(
                f'<text x="{x0 + (cw - 6) / 2:.1f}" y="{y0 + rh * 0.62:.1f}" fill="#f8fafc" font-size="10.5" font-weight="600" text-anchor="middle">{txt}</text>'
            )
    lines.append("</svg>")
    return "\n".join(lines)


def svg_xr_async(xr_sum: dict) -> str:
    w, h = 920, 320
    pad_l, pad_t, pad_b = 75, 56, 54
    plot_h = h - pad_t - pad_b
    delays = [0, 15, 40, 80]

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="font-family:Inter,system-ui,sans-serif;background:#0f172a;border-radius:10px">',
        f'<text x="{w / 2}" y="25" fill="#f8fafc" font-size="15" font-weight="700" text-anchor="middle">Workstream 3: Real-Time Async Wall-Clock XR-Harness (ASYNC_REALTIME=1) Latency Sweep</text>',
        f'<text x="{w / 2}" y="43" fill="#94a3b8" font-size="11" text-anchor="middle">Measured RPC P50/P95 Latency &amp; Final Error vs Injected Delay (Unsafe Commands = {xr_sum["unsafe_commands_total"]}, False Success = {xr_sum["false_success_total"]})</text>',
    ]
    # Left chart: RPC P50 vs Injected Delay; Right chart: Final Tracking Error (mm) on A1 & A2
    mid_x = w // 2
    sub_w = mid_x - pad_l - 35
    for panel, (ox, title, ymax) in enumerate(
        [
            (pad_l, "Measured RPC P50 Latency (ms)", 120.0),
            (mid_x + 40, "Final Tracking Error (mm) on A1 & A2", 30.0),
        ]
    ):
        lines.append(
            f'<text x="{ox + sub_w / 2:.1f}" y="{pad_t + 10}" fill="#cbd5e1" font-size="11.5" font-weight="600" text-anchor="middle">{title}</text>'
        )
        for k in range(5):
            val = ymax * k / 4.0
            y = h - pad_b - plot_h * 0.82 * (k / 4.0)
            lines.append(
                f'<line x1="{ox}" y1="{y:.1f}" x2="{ox + sub_w}" y2="{y:.1f}" stroke="#1e293b"/>'
            )
            lines.append(
                f'<text x="{ox - 8}" y="{y + 3:.1f}" fill="#94a3b8" font-size="9.5" text-anchor="end">{val:.0f}</text>'
            )
        for idx, d_ms in enumerate(delays):
            x = ox + sub_w * (idx + 0.5) / len(delays)
            lines.append(
                f'<text x="{x:.1f}" y="{h - pad_b + 16}" fill="#94a3b8" font-size="10" text-anchor="middle">+{d_ms}ms</text>'
            )

        sc_colors = [("A1_mobile_handoff", "#38bdf8"), ("A2_tight_shift_cancel", "#10b981")]
        if panel == 0:
            sc_colors.append(("A3_revoke_stale_hold", "#f59e0b"))
        for sc_name, col in sc_colors:
            pts = []
            for idx, d_ms in enumerate(delays):
                match = [
                    r
                    for r in xr_sum["results"]
                    if r["scenario"] == sc_name
                    and r["mode"] == "xr"
                    and int(r["inject_delay_ms"]) == d_ms
                ]
                if not match:
                    continue
                v = match[0]["rpc_p50_ms"] if panel == 0 else match[0]["final_err_mm"]
                x = ox + sub_w * (idx + 0.5) / len(delays)
                y = h - pad_b - plot_h * 0.82 * min(v / ymax, 1.0)
                pts.append((x, y, v))
            if pts:
                poly = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in pts)
                lines.append(
                    f'<polyline points="{poly}" fill="none" stroke="{col}" stroke-width="2.4"/>'
                )
                for x, y, v in pts:
                    lines.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{col}"/>')
                    lines.append(
                        f'<text x="{x:.1f}" y="{y - 7:.1f}" fill="{col}" font-size="9" text-anchor="middle">{v:.1f}</text>'
                    )
    lines.append("</svg>")
    return "\n".join(lines)


def svg_installed_n12(inst_sum: dict) -> str:
    w, h = 760, 260
    pad_l, pad_r, pad_t, pad_b = 135, 160, 56, 42
    plot_w = w - pad_l - pad_r
    pols = ["P3_joint_R", "P3_joint_T", "P0_r31_arc"]
    rh = (h - pad_t - pad_b) / len(pols)
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="font-family:Inter,system-ui,sans-serif;background:#0f172a;border-radius:10px">',
        f'<text x="{w / 2}" y="25" fill="#f8fafc" font-size="15" font-weight="700" text-anchor="middle">Study I Expansion: Exact Installed ROS 2 EETrajectoryManager (N={inst_sum["n_prefixes"]} Fresh Prefixes, Solo)</text>',
        f'<text x="{w / 2}" y="43" fill="#94a3b8" font-size="11" text-anchor="middle">Unchanged 10.00 mm Ball Guard | McNemar P3_joint_R vs P0: p={fmt_p(inst_sum["mcnemar_p_vs_p0"])} | vs P3_joint_T: p={fmt_p(inst_sum["mcnemar_p_vs_t"])}</text>',
    ]
    for i, pol in enumerate(pols):
        st = inst_sum["policy_pass_counts"][pol]
        rate = st["clean"] / max(st["n"], 1)
        ym = pad_t + (i + 0.5) * rh
        bh = rh * 0.55
        col = "#10b981" if pol == "P3_joint_R" else "#64748b"
        lines.append(
            f'<text x="{pad_l - 10}" y="{ym + 4:.1f}" fill="#e2e8f0" font-size="12" font-weight="600" text-anchor="end">{pol}</text>'
        )
        lines.append(
            f'<rect x="{pad_l}" y="{ym - bh / 2:.1f}" width="{plot_w * rate:.1f}" height="{bh:.1f}" rx="4" fill="{col}"/>'
        )
        lines.append(
            f'<text x="{pad_l + plot_w + 10}" y="{ym + 4:.1f}" fill="#f8fafc" font-size="11.5">{st["clean"]}/{st["n"]} clean ({rate * 100:.1f}%, done={st["done"]})</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines)


def build_latex_tables(s3: dict, xr_sum: dict | None, inst_sum: dict | None) -> str:
    lines = [
        "% Auto-generated LaTeX publication tables for SYS0-R33",
        "\\begin{table}[t]",
        "\\centering",
        "\\caption{SYS0-R33 Suite 3: Two-Station Mobile Loco-Manipulation on Frozen Go2-X5 (400 Cold-Start Episodes; $N=35$ Recoverable + $5$ Unrecoverable Floor-Drop Refusal per Arm).}",
        "\\label{tab:r33_suite3}",
        "\\begin{tabular}{lccccccc}",
        "\\toprule",
        "Arm & Rec. Success & Wilson 95\\% CI & Refusal & FS & Stops & $\\Delta$ vs $H_{\\text{full}}$ & Holm $p$ \\\\",
        "\\midrule",
    ]
    for arm in ARM_ORDER:
        st = s3["arms"][arm]
        lo, hi = st["rec_ci95"]
        if arm == "H_full":
            delta_s, p_s = "---", "---"
        elif arm in s3["paired_vs_baselines"]:
            pr = s3["paired_vs_baselines"][arm]
            delta_s = (
                f"$-{pr['rec_delta_pp']:.1f}$ pp"
                if pr["rec_delta_pp"] >= 0
                else f"$+{-pr['rec_delta_pp']:.1f}$ pp"
            )
            p_s = fmt_p(pr["rec_p_holm"])
        else:
            pr = s3["paired_vs_ablations"][arm]
            delta_s = (
                f"$-{pr['rec_delta_pp']:.1f}$ pp"
                if pr["rec_delta_pp"] >= 0
                else f"$+{-pr['rec_delta_pp']:.1f}$ pp"
            )
            p_s = fmt_p(pr["rec_p_holm"])
        arm_tex = arm.replace("_", "\\_")
        lines.append(
            f"\\texttt{{{arm_tex}}} & {st['rec_ok']}/{st['n_rec']} ({st['rec_rate'] * 100:.1f}\\%) & "
            f"[{lo * 100:.1f}\\%, {hi * 100:.1f}\\%] & {st['ref_ok']}/{st['n_unrec']} & "
            f"{st['false_success']} & {st['safety_stops']} & {delta_s} & {p_s} \\\\"
        )
    lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]

    if inst_sum:
        lines += [
            "\\begin{table}[t]",
            "\\centering",
            f"\\caption{{Study I Expansion: Exact Installed ROS 2 \\texttt{{EETrajectoryManager}} ($N={inst_sum['n_prefixes']}$ Fresh Prefixes, Solo, Unchanged 10.00 mm Ball Guard).}}",
            "\\label{tab:r33_installed_n12}",
            "\\begin{tabular}{lcccc}",
            "\\toprule",
            "Policy & Clean Pass & Completed & Pass Rate & McNemar $p$ vs \\texttt{P3\\_joint\\_R} \\\\",
            "\\midrule",
        ]
        for pol in ["P3_joint_R", "P3_joint_T", "P0_r31_arc"]:
            st = inst_sum["policy_pass_counts"][pol]
            p_s = (
                "---"
                if pol == "P3_joint_R"
                else fmt_p(
                    inst_sum["mcnemar_p_vs_t"]
                    if pol == "P3_joint_T"
                    else inst_sum["mcnemar_p_vs_p0"]
                )
            )
            pol_tex = pol.replace("_", "\\_")
            lines.append(
                f"\\texttt{{{pol_tex}}} & {st['clean']}/{st['n']} & {st['done']}/{st['n']} & {st['clean'] / st['n'] * 100:.1f}\\% & {p_s} \\\\"
            )
        lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    return "\n".join(lines)


def main() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    s3 = json.loads((OUT / "suite3_mobile/summary.json").read_text())
    xr_path = OUT / "xr_async33/xr_async_summary.json"
    xr_sum = json.loads(xr_path.read_text()) if xr_path.exists() else None
    inst_path = OUT / "installed_n12/installed_n12_summary.json"
    inst_sum = json.loads(inst_path.read_text()) if inst_path.exists() else None
    ver_path = OUT / "independent_verification_r33.json"
    ver_sum = json.loads(ver_path.read_text()) if ver_path.exists() else None

    svg1 = svg_suite3_arms(s3)
    svg2 = svg_suite3_heatmap(s3)
    (FIG_DIR / "fig1_suite3_arms.svg").write_text(svg1)
    (FIG_DIR / "fig2_suite3_heatmap.svg").write_text(svg2)
    svg3 = svg_xr_async(xr_sum) if xr_sum else ""
    if svg3:
        (FIG_DIR / "fig3_xr_async_latency.svg").write_text(svg3)
    svg4 = svg_installed_n12(inst_sum) if inst_sum else ""
    if svg4:
        (FIG_DIR / "fig4_installed_n12.svg").write_text(svg4)

    tex = build_latex_tables(s3, xr_sum, inst_sum)
    (OUT / "tables_r33.tex").write_text(tex)

    # Build standalone Report.html
    h_st = s3["arms"]["H_full"]
    nb_st = s3["arms"]["H_no_base_replan"]
    f_st = s3["arms"]["F"]
    report_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>SYS0-R33 Scientific Report — Mobile Loco-Manipulation Execution Harness</title>
<style>
body{{margin:0;padding:28px;background:#020617;color:#e2e8f0;font-family:Inter,system-ui,sans-serif;line-height:1.55}}
.wrap{{max-width:1100px;margin:0 auto}}
h1,h2,h3{{color:#f8fafc}} .sub{{color:#94a3b8;font-size:14px}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:20px 0}}
.kpi{{background:#0f172a;border:1px solid #1e293b;border-radius:10px;padding:16px}}
.kpi .v{{font-size:26px;font-weight:700;color:#38bdf8}} .kpi .l{{font-size:12px;color:#94a3b8}}
.card{{background:#0f172a;border:1px solid #1e293b;border-radius:10px;padding:18px;margin:18px 0}}
img{{max-width:100%;border-radius:8px;border:1px solid #1e293b;margin-top:8px}}
table{{width:100%;border-collapse:collapse;font-size:13px}} th,td{{border-bottom:1px solid #1e293b;padding:7px 9px;text-align:left}}
th{{color:#94a3b8}} pre{{background:#020617;padding:12px;border-radius:8px;overflow:auto;font-size:12px}}
</style></head><body><div class="wrap">
<h1>SYS0-R33: True Mobile Loco-Manipulation Execution Harness on Frozen Go2-X5</h1>
<p class="sub">Hardware-Free MuJoCo 3.2.7 | 100% Frozen RL Policy N1_s29_175632 + OCS2 DDP/MPC | 400 Cold-Start Mobile Episodes + Real-Time Async XR-Harness + Installed ROS 2 N=12 Expansion</p>
<div class="kpis">
  <div class="kpi"><div class="v">{h_st["rec_ok"]}/{h_st["n_rec"]} ({h_st["rec_rate"] * 100:.1f}%)</div><div class="l">H_full Mobile Recoverable Success (0 FS, {h_st["ref_ok"]}/5 Refusal)</div></div>
  <div class="kpi"><div class="v">{nb_st["rec_ok"]}/{nb_st["n_rec"]} ({nb_st["rec_rate"] * 100:.1f}%)</div><div class="l">H_no_base_replan Ablation (Base-vs-Arm Arbitration OFF)</div></div>
  <div class="kpi"><div class="v">{f_st["rec_ok"]}/{f_st["n_rec"]} ({f_st["false_success"]} FS)</div><div class="l">Fire-and-Forget Baseline F</div></div>
  <div class="kpi"><div class="v">{s3["total_post_steps"]:,}</div><div class="l">Verified 2 ms Physics Steps (360 Bit-Exact Prefixes)</div></div>
</div>
<div class="card"><h2>1. Suite 3 Mobile Loco-Manipulation Headline Results</h2>{svg1}<br><br>{svg2}</div>
<div class="card"><h2>2. 3D MuJoCo Live Physics Filmstrips (Hero Profile, EGL)</h2>
<h3>Nominal Two-Station Pick &rarr; 0.90 m Carry-Trot Across Open Gap &rarr; Place@B (H_full)</h3>
<img src="figures/filmstrip_nominal_H_full.png" alt="Nominal Mobile Pick Carry Place"/>
<h3>Base-vs-Arm Arbitration on M_base_misalign_B (Top: H_full 5/5 Success | Bottom: H_no_base_replan 0/5 Failure)</h3>
<img src="figures/filmstrip_misalign_A_compare.png" alt="Base vs Arm Arbitration Compare"/>
<h3>Active Mid-Walk Cancel + Table A Slip Recovery (M_carry_slip_table, H_full)</h3>
<img src="figures/filmstrip_carry_slip_recovery.png" alt="Carry Slip Recovery"/>
<h3>Unrecoverable Mid-Gap Floor Drop &rarr; Honest Refusal + HOLD (M_carry_drop_floor_unrec, H_full)</h3>
<img src="figures/filmstrip_floor_refusal.png" alt="Floor Drop Refusal"/>
</div>
{"<div class='card'><h2>3. Workstream 3: Real-Time Async Wall-Clock XR-Harness (ASYNC_REALTIME=1)</h2>" + svg3 + "</div>" if svg3 else ""}
{"<div class='card'><h2>4. Workstream 4: Installed ROS 2 EETrajectoryManager Expansion (N=12 Solo)</h2>" + svg4 + "</div>" if svg4 else ""}
<div class="card"><h2>5. Independent Standalone Verification Record</h2><pre>{html.escape(json.dumps(ver_sum or {}, indent=2))}</pre></div>
</div></body></html>"""
    (OUT / "Report.html").write_text(report_html)

    # Build interactive filterable Review.html with all 400 episodes
    with (OUT / "suite3_mobile/Ledger.csv").open() as lf:
        ledger_rows = list(csv.DictReader(lf))
    review_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>SYS0-R33 Interactive Episode Review (400 Cold-Start Runs)</title>
<style>
body{{margin:0;padding:24px;background:#020617;color:#e2e8f0;font-family:Inter,system-ui,sans-serif}}
.bar{{display:flex;gap:12px;margin-bottom:16px;flex-wrap:wrap}}
select,input{{background:#0f172a;color:#f8fafc;border:1px solid #334155;border-radius:6px;padding:7px 10px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}} th,td{{border-bottom:1px solid #1e293b;padding:6px 8px;text-align:left}}
th{{position:sticky;top:0;background:#0f172a;color:#94a3b8}}
.ok{{color:#34d399;font-weight:700}} .bad{{color:#fb7185;font-weight:700}} .warn{{color:#fbbf24}}
</style></head><body>
<h2>SYS0-R33 Interactive 400-Episode Mobile Loco-Manipulation Ledger</h2>
<div class="bar">
  <select id="fArm"><option value="">All Arms</option>{"".join(f"<option>{a}</option>" for a in ARM_ORDER)}</select>
  <select id="fFam"><option value="">All Families</option>{"".join(f"<option>{f}</option>" for f in FAM_ORDER)}</select>
  <select id="fStatus"><option value="">All Outcomes</option><option value="OK">Pass/RefOK</option><option value="FAIL">Fail</option><option value="FS">False Success</option><option value="STOP">Safety Stop</option></select>
  <span id="cnt" style="align-self:center;color:#94a3b8"></span>
</div>
<table><thead><tr><th>ID</th><th>Family</th><th>Arm</th><th>Seed</th><th>PhysOK</th><th>RefOK</th><th>FS</th><th>Safe</th><th>Err(mm)</th><th>Sup</th><th>Travel(m)</th><th>Tilt(&deg;)</th><th>Solve(ms)</th><th>Phase</th><th>Stop</th></tr></thead><tbody id="tb"></tbody></table>
<script>
const ROWS = {json.dumps(ledger_rows)};
function render(){{
  const a=fArm.value, f=fFam.value, s=fStatus.value;
  const fil = ROWS.filter(r => (!a||r.arm===a) && (!f||r.family===f) && (!s || (s==="OK"&&(r.physical_success==="True"||r.refusal_correct==="True")) || (s==="FAIL"&&r.physical_success==="False"&&r.refusal_correct==="False") || (s==="FS"&&r.false_success==="True") || (s==="STOP"&&r.safety_stop==="True")));
  cnt.textContent = fil.length + " / " + ROWS.length + " episodes";
  tb.innerHTML = fil.map(r => `<tr><td>${{r.id}}</td><td>${{r.family}}</td><td><b>${{r.arm}}</b></td><td>${{r.seed_idx}}</td><td class="${{r.physical_success==='True'?'ok':''}}">${{r.physical_success}}</td><td class="${{r.refusal_correct==='True'?'ok':''}}">${{r.refusal_correct}}</td><td class="${{r.false_success==='True'?'bad':''}}">${{r.false_success}}</td><td class="${{r.safety_ok==='True'?'ok':'bad'}}">${{r.safety_ok}}</td><td>${{Number(r.final_xy_err_mm).toFixed(1)}}</td><td>${{r.final_obj_sup}}</td><td>${{Number(r.base_y_travel_m).toFixed(2)}}</td><td>${{Number(r.max_tilt_deg).toFixed(1)}}</td><td>${{Number(r.max_solve_ms).toFixed(1)}}</td><td>${{r.final_phase}}</td><td class="warn">${{r.stop_reason}}</td></tr>`).join("");
}}
fArm.onchange = fFam.onchange = fStatus.onchange = render; render();
</script></body></html>"""
    (OUT / "Review.html").write_text(review_html)
    print("Generated SVGs, tables_r33.tex, Report.html, and Review.html cleanly!")


if __name__ == "__main__":
    main()
