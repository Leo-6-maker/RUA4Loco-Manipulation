"""Generate publication-grade vector SVG figures, Report.html, and interactive Review.html for SYS0-R32."""

from __future__ import annotations

import base64
import csv
import html
import json
from pathlib import Path
from typing import Any

import numpy as np

ARMS_ORDER = [
    "F",
    "V",
    "K",
    "T",
    "H_full",
    "H_no_verify",
    "H_no_cancel",
    "H_no_diag",
    "H_no_replan",
]
ARM_LABELS = {
    "F": "F (Fixed-Flow)",
    "V": "V (Verify-Only)",
    "K": "K (Fixed/Retry)",
    "T": "T (Time-Sched)",
    "H_full": "H_full (Full Harness)",
    "H_no_verify": "H − Verify",
    "H_no_cancel": "H − Cancel",
    "H_no_diag": "H − Diag",
    "H_no_replan": "H − Replan",
}
ARM_COLORS = {
    "F": "#8c96a6",
    "V": "#5c85d6",
    "K": "#e09f3e",
    "T": "#b56576",
    "H_full": "#1b998b",
    "H_no_verify": "#e76f51",
    "H_no_cancel": "#f4a261",
    "H_no_diag": "#9b5de5",
    "H_no_replan": "#457b9d",
}


def svg_bar_comparison(results: dict[str, Any]) -> str:
    """Figure 1: Grouped bar chart of Clean Completion Rate (Recoverable) & False Successes across S1 & S2."""
    w, h = 980, 390
    main_arms = ["F", "V", "K", "T", "H_full"]
    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" style="background:#fff;border:1px solid #e2e8f0;border-radius:8px;">',
        "<style>text{font-family:system-ui,-apple-system,Segoe UI,sans-serif;fill:#1e293b}.ttl{font-size:15px;font-weight:700}.sub{font-size:11px;fill:#64748b}.lbl{font-size:11px;font-weight:600}.val{font-size:11px;font-weight:700}</style>",
        '<text x="20" y="26" class="ttl">Figure 1. Physical Clean Completion Rate (Recoverable Tasks) &amp; False-Success Audit Across Frozen Go2-X5 Suites</text>',
    ]
    for s_idx, (suite, title) in enumerate(
        [
            ("S1", "Suite 1: 3D Disturbed Skill Handoff"),
            ("S2", "Suite 2: Tabletop Physical Pick-Lift-Place"),
        ]
    ):
        ox = 55 + s_idx * 475
        oy, gw, gh = 65, 410, 230
        parts.append(
            f'<text x="{ox + gw / 2}" y="{oy - 14}" text-anchor="middle" class="lbl" style="font-size:13px">{title}</text>'
        )
        for pct in (0, 25, 50, 75, 100):
            yy = oy + gh - gh * pct / 100.0
            parts.append(
                f'<line x1="{ox}" y1="{yy:.1f}" x2="{ox + gw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{ox - 6}" y="{yy + 4:.1f}" text-anchor="end" class="sub">{pct}%</text>'
            )
        parts.append(
            f'<line x1="{ox}" y1="{oy}" x2="{ox}" y2="{oy + gh}" stroke="#475569" stroke-width="1.2"/>'
        )
        parts.append(
            f'<line x1="{ox}" y1="{oy + gh}" x2="{ox + gw}" y2="{oy + gh}" stroke="#475569" stroke-width="1.2"/>'
        )

        s_arms = results[suite]["arms"]
        slot_w = gw / len(main_arms)
        for i, arm in enumerate(main_arms):
            st = s_arms[arm]
            rate = st["clean_rec_rate"] * 100.0
            bh = gh * rate / 100.0
            bx = ox + i * slot_w + 14
            bw = slot_w - 28
            by = oy + gh - bh
            col = ARM_COLORS[arm]
            parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="4" fill="{col}"/>'
            )
            parts.append(
                f'<text x="{bx + bw / 2:.1f}" y="{by - 6:.1f}" text-anchor="middle" class="val">{rate:.1f}%</text>'
            )
            parts.append(
                f'<text x="{bx + bw / 2:.1f}" y="{oy + gh + 16}" text-anchor="middle" class="lbl">{arm}</text>'
            )
            parts.append(
                f'<text x="{bx + bw / 2:.1f}" y="{oy + gh + 30}" text-anchor="middle" class="sub">{st["clean_rec"]}/{st["n_rec"]}</text>'
            )
            fs = st["false_success"]
            fcol = "#dc2626" if fs > 0 else "#15803d"
            parts.append(
                f'<text x="{bx + bw / 2:.1f}" y="{oy + gh + 45}" text-anchor="middle" style="font-size:10px;font-weight:700;fill:{fcol}">FS: {fs}</text>'
            )
    parts.append(
        '<text x="20" y="376" class="sub">FS = False-Success count across ALL assigned scenarios (including unrecoverable negative controls; target = 0). Denominators include all assigned cold-start episodes.</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def svg_forest_paired(results: dict[str, Any]) -> str:
    """Figure 2: Paired effect-size forest plot (pp + 95% bootstrap CI + McNemar p) for main controls & ablations."""
    w, h = 980, 440
    cmp_keys = [
        ("H_full_vs_F", "H_full − F (Fixed-Flow)"),
        ("H_full_vs_V", "H_full − V (Verify-Only)"),
        ("H_full_vs_K", "H_full − K (Fixed/Retry)"),
        ("H_full_vs_T", "H_full − T (Time-Sched)"),
        ("H_full_vs_H_no_verify", "Ablation: H_full − H_no_verify (strict)"),
        ("H_full_vs_H_no_cancel", "Ablation: H_full − H_no_cancel"),
        ("H_full_vs_H_no_diag", "Ablation: H_full − H_no_diag"),
        ("H_full_vs_H_no_replan", "Ablation: H_full − H_no_replan"),
    ]
    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" style="background:#fff;border:1px solid #e2e8f0;border-radius:8px;">',
        "<style>text{font-family:system-ui,-apple-system,Segoe UI,sans-serif;fill:#1e293b}.ttl{font-size:15px;font-weight:700}.sub{font-size:10.5px;fill:#64748b}.lbl{font-size:11px;font-weight:600}</style>",
        '<text x="20" y="26" class="ttl">Figure 2. Paired Effect Sizes (Percentage Points, 95% Bootstrap CI, Exact Two-Sided McNemar p)</text>',
    ]
    for s_idx, (suite, title) in enumerate(
        [("S1", "Suite 1 (3D Handoff)"), ("S2", "Suite 2 (Tabletop Pick-Place)")]
    ):
        ox = 230 + s_idx * 485
        oy, gw, gh = 64, 240, 320
        parts.append(
            f'<text x="{ox + gw / 2}" y="{oy - 14}" text-anchor="middle" class="lbl" style="font-size:12.5px">{title}</text>'
        )

        # x-axis from -25 pp to +105 pp
        def x_of(pp: float, _ox=ox, _gw=gw) -> float:
            return _ox + (pp + 25.0) / 130.0 * _gw

        for tick in (-20, 0, 20, 40, 60, 80, 100):
            xx = x_of(tick)
            stroke = "#94a3b8" if tick == 0 else "#e2e8f0"
            dash = ' stroke-dasharray="4,3"' if tick == 0 else ""
            parts.append(
                f'<line x1="{xx:.1f}" y1="{oy}" x2="{xx:.1f}" y2="{oy + gh}" stroke="{stroke}" stroke-width="1.1"{dash}/>'
            )
            parts.append(
                f'<text x="{xx:.1f}" y="{oy + gh + 16}" text-anchor="middle" class="sub">{tick:+d}</text>'
            )

        row_h = gh / len(cmp_keys)
        for r_idx, (key, label) in enumerate(cmp_keys):
            cy = oy + (r_idx + 0.5) * row_h
            if s_idx == 0:
                parts.append(
                    f'<text x="{ox - 10}" y="{cy + 4:.1f}" text-anchor="end" class="lbl">{label}</text>'
                )
            cdict = results[suite]["comparisons"][key]
            # Use all_strict for H_no_verify (since verify prevents false-success / erroneous handoff), recoverable for rest
            stat = cdict["all_strict"] if key == "H_full_vs_H_no_verify" else cdict["recoverable"]
            g = stat["gain"] * 100.0
            lo = stat["boot_ci95"][0] * 100.0
            hi = stat["boot_ci95"][1] * 100.0
            p = stat["mcnemar_p"]
            col = "#1b998b" if lo > 0 else ("#64748b" if g >= 0 else "#dc2626")
            parts.append(
                f'<line x1="{x_of(lo):.1f}" y1="{cy:.1f}" x2="{x_of(hi):.1f}" y2="{cy:.1f}" stroke="{col}" stroke-width="2.5"/>'
            )
            parts.append(f'<circle cx="{x_of(g):.1f}" cy="{cy:.1f}" r="5" fill="{col}"/>')
            p_str = f"p={p:.4f}" if p >= 0.0001 else "p<1e-4"
            parts.append(
                f'<text x="{ox + gw + 6:.1f}" y="{cy + 4:.1f}" class="sub" style="fill:#0f172a">{g:+.1f}pp ({p_str})</text>'
            )
    parts.append(
        '<text x="20" y="424" class="sub">Positive values favor H_full. Green indicates 95% paired bootstrap CI strictly above zero. H_no_verify evaluated on strict correctness (clean without false success &amp; safe refusal).</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def svg_heatmap(results: dict[str, Any]) -> str:
    """Figure 3: Family x Arm outcome heatmap for Suite 1 and Suite 2."""
    w, h = 980, 490
    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" style="background:#fff;border:1px solid #e2e8f0;border-radius:8px;">',
        "<style>text{font-family:system-ui,-apple-system,Segoe UI,sans-serif;fill:#1e293b}.ttl{font-size:15px;font-weight:700}.sub{font-size:10px;fill:#475569}.lbl{font-size:11px;font-weight:600}</style>",
        '<text x="20" y="25" class="ttl">Figure 3. Scenario Family × Strategy Outcome Matrix (Clean / N, with False-Success * markers)</text>',
    ]
    cw, ch = 78, 28
    ox = 230
    for i, arm in enumerate(ARMS_ORDER):
        parts.append(
            f'<text x="{ox + i * cw + cw / 2:.1f}" y="52" text-anchor="middle" class="lbl" style="font-size:10.5px">{arm}</text>'
        )

    y_cur = 62
    for suite, stitle in [("S1", "SUITE 1: 3D Handoff"), ("S2", "SUITE 2: Tabletop Pick-Place")]:
        parts.append(
            f'<text x="20" y="{y_cur + 14}" class="lbl" style="fill:#0f766e">{stitle}</text>'
        )
        y_cur += 22
        for fam, fdict in results[suite]["by_family"].items():
            is_unrec = "unrecoverable" in fam
            parts.append(
                f'<text x="{ox - 10}" y="{y_cur + 18}" text-anchor="end" class="lbl" style="font-size:10.5px">{fam}</text>'
            )
            for i, arm in enumerate(ARMS_ORDER):
                cell = fdict[arm]
                n = cell["n"]
                fs = cell["false_success"]
                ok = cell["safe_refusal"] if is_unrec else cell["clean"]
                frac = ok / max(1, n)
                if fs > 0:
                    bg = "#fee2e2"
                    fg = "#991b1b"
                elif frac >= 0.99:
                    bg = "#d1fae5"
                    fg = "#065f46"
                elif frac >= 0.5:
                    bg = "#fef3c7"
                    fg = "#92400e"
                else:
                    bg = "#f1f5f9"
                    fg = "#475569"
                x = ox + i * cw + 2
                parts.append(
                    f'<rect x="{x}" y="{y_cur}" width="{cw - 4}" height="{ch - 4}" rx="4" fill="{bg}" stroke="#cbd5e1" stroke-width="0.6"/>'
                )
                tag = f"{ok}/{n}" + (f" ({fs}FS)" if fs > 0 else (" ref" if is_unrec else ""))
                parts.append(
                    f'<text x="{x + (cw - 4) / 2:.1f}" y="{y_cur + 16}" text-anchor="middle" style="font-size:10px;font-weight:700;fill:{fg}">{tag}</text>'
                )
            y_cur += ch
        y_cur += 12
    parts.append("</svg>")
    return "\n".join(parts)


def svg_witness_traces(out_root: Path, s1_sid: str, s2_sid: str) -> str:
    """Figure 4: Real 2 ms physical witness traces showing first divergence and closed-loop recovery."""
    w, h = 980, 360
    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" style="background:#fff;border:1px solid #e2e8f0;border-radius:8px;">',
        "<style>text{font-family:system-ui,-apple-system,Segoe UI,sans-serif;fill:#1e293b}.ttl{font-size:14px;font-weight:700}.sub{font-size:10px;fill:#64748b}.lbl{font-size:11px;font-weight:600}</style>",
        '<text x="20" y="24" class="ttl">Figure 4. Real 2 ms MuJoCo Physical Witness Trajectories (Matched Cold-Start Initial Prefixes)</text>',
    ]
    # Left panel: Suite 1 EE 3D error to W1/W2/W3 (active phase)
    arms_show = ["F", "K", "T", "H_full"]
    ox, oy, gw, gh = 55, 60, 410, 230
    parts.append(
        f'<text x="{ox + gw / 2}" y="{oy - 12}" text-anchor="middle" class="lbl">Suite 1 Witness ({s1_sid}): 3D EE Error to Active Target (mm)</text>'
    )
    s1_dir = out_root / "confirm_s1"
    s1_sc = json.loads((s1_dir / f"{s1_sid}_H_full/scenario.json").read_text())
    pub1 = s1_sc["public_task"]
    t_max1 = pub1["t_end"] * 0.01
    y_max1 = 25.0
    # Tolerance threshold band 4 mm
    y_tol = oy + gh - (4.0 / y_max1) * gh
    parts.append(
        f'<rect x="{ox}" y="{y_tol:.1f}" width="{gw}" height="{oy + gh - y_tol:.1f}" fill="#ecfdf5"/>'
    )
    parts.append(
        f'<line x1="{ox}" y1="{y_tol:.1f}" x2="{ox + gw}" y2="{y_tol:.1f}" stroke="#10b981" stroke-dasharray="4,3"/>'
    )
    for yv in (0, 5, 10, 15, 20, 25):
        yy = oy + gh - (yv / y_max1) * gh
        parts.append(
            f'<line x1="{ox}" y1="{yy:.1f}" x2="{ox + gw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="0.8"/>'
        )
        parts.append(
            f'<text x="{ox - 6}" y="{yy + 3:.1f}" text-anchor="end" class="sub">{yv}</text>'
        )
    # Mark handoff line
    x_ho = ox + (pub1["t_handoff"] * 0.01 / t_max1) * gw
    parts.append(
        f'<line x1="{x_ho:.1f}" y1="{oy}" x2="{x_ho:.1f}" y2="{oy + gh}" stroke="#64748b" stroke-dasharray="3,3"/>'
    )
    parts.append(f'<text x="{x_ho + 3:.1f}" y="{oy + 12}" class="sub">Handoff</text>')

    for arm in arms_show:
        rd = s1_dir / f"{s1_sid}_{arm}"
        st = np.fromfile(rd / "states.bin", dtype="<f8").reshape(-1, 64)
        with (rd / "markers.csv").open() as f:
            k0 = next((int(r["step"]) for r in csv.DictReader(f) if r["event"] == "origin"), None)
        if k0 is None:
            continue
        p0 = st[k0, 15:18]
        w1 = p0 + np.array(pub1["d1"])
        d2f = pub1["d2_new"] if pub1.get("d2_new") is not None else pub1["d2"]
        w2 = p0 + np.array(d2f)
        w3 = p0 + np.array(pub1["d3"])
        pts = []
        for si in range(k0, len(st), 15):
            dt_s = (si - k0) * 0.002
            if dt_s > t_max1 or st[si, 2] != 2:
                break
            tick = dt_s * 100.0
            goal = w1 if tick < pub1["t_handoff"] else (w2 if tick < pub1["t_stage2_end"] else w3)
            err = min(y_max1, float(np.linalg.norm(st[si, 15:18] - goal) * 1000.0))
            xx = ox + (dt_s / t_max1) * gw
            yy = oy + gh - (err / y_max1) * gh
            pts.append(f"{xx:.1f},{yy:.1f}")
        sw = 2.4 if arm == "H_full" else 1.5
        parts.append(
            f'<polyline fill="none" stroke="{ARM_COLORS[arm]}" stroke-width="{sw}" points="{" ".join(pts)}"/>'
        )

    # Right panel: Suite 2 Cube Z height (m) showing slip drop + recovery!
    ox2 = 530
    parts.append(
        f'<text x="{ox2 + gw / 2}" y="{oy - 12}" text-anchor="middle" class="lbl">Suite 2 Witness ({s2_sid}): Physical Cube Z Height (mm above table)</text>'
    )
    s2_dir = out_root / "confirm_s2"
    s2_sc = json.loads((s2_dir / f"{s2_sid}_H_full/scenario.json").read_text())
    t_max2 = s2_sc["public_task"]["t_end"] * 0.01
    y_max2 = 100.0
    # Lift verification threshold (+55 mm above table = cube_z 0.555m)
    y_lift = oy + gh - (55.0 / y_max2) * gh
    parts.append(
        f'<line x1="{ox2}" y1="{y_lift:.1f}" x2="{ox2 + gw}" y2="{y_lift:.1f}" stroke="#10b981" stroke-dasharray="4,3"/>'
    )
    parts.append(
        f'<text x="{ox2 + 4}" y="{y_lift - 4:.1f}" class="sub" style="fill:#059669">Lift verify (+55 mm)</text>'
    )
    for yv in (0, 20, 40, 60, 80, 100):
        yy = oy + gh - (yv / y_max2) * gh
        parts.append(
            f'<line x1="{ox2}" y1="{yy:.1f}" x2="{ox2 + gw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="0.8"/>'
        )
        parts.append(
            f'<text x="{ox2 - 6}" y="{yy + 3:.1f}" text-anchor="end" class="sub">{yv}</text>'
        )
    for arm in arms_show:
        rd = s2_dir / f"{s2_sid}_{arm}"
        st = np.fromfile(rd / "states.bin", dtype="<f8").reshape(-1, 64)
        with (rd / "markers.csv").open() as f:
            k0 = next((int(r["step"]) for r in csv.DictReader(f) if r["event"] == "origin"), None)
        if k0 is None:
            continue
        pts = []
        for si in range(k0, len(st), 15):
            dt_s = (si - k0) * 0.002
            if dt_s > t_max2 or st[si, 2] != 2:
                break
            dz = max(0.0, min(y_max2, (st[si, 51] - 0.500) * 1000.0))
            xx = ox2 + (dt_s / t_max2) * gw
            yy = oy + gh - (dz / y_max2) * gh
            pts.append(f"{xx:.1f},{yy:.1f}")
        sw = 2.4 if arm == "H_full" else 1.5
        parts.append(
            f'<polyline fill="none" stroke="{ARM_COLORS[arm]}" stroke-width="{sw}" points="{" ".join(pts)}"/>'
        )

    # Legend
    lx = 260
    for arm in arms_show:
        parts.append(
            f'<line x1="{lx}" y1="330" x2="{lx + 20}" y2="330" stroke="{ARM_COLORS[arm]}" stroke-width="3"/>'
        )
        parts.append(f'<text x="{lx + 26}" y="334" class="lbl">{ARM_LABELS[arm]}</text>')
        lx += 145
    parts.append("</svg>")
    return "\n".join(parts)


def build_report_and_review(
    out_root: Path,
    export_dir: Path,
    results: dict[str, Any],
    ledger: list[dict[str, Any]],
    verify_summary: dict[str, Any],
    s1_witness: str,
    s2_witness: str,
    filmstrip_h_png: Path | None,
    filmstrip_k_png: Path | None,
) -> None:
    fig1 = svg_bar_comparison(results)
    fig2 = svg_forest_paired(results)
    fig3 = svg_heatmap(results)
    fig4 = svg_witness_traces(out_root, s1_witness, s2_witness)

    # Save standalone SVGs too
    fig_dir = export_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    (fig_dir / "fig1_main_comparison.svg").write_text(fig1)
    (fig_dir / "fig2_paired_effects.svg").write_text(fig2)
    (fig_dir / "fig3_family_heatmap.svg").write_text(fig3)
    (fig_dir / "fig4_witness_traces.svg").write_text(fig4)

    img_html = ""
    if filmstrip_h_png and filmstrip_h_png.exists():
        b64_h = base64.b64encode(filmstrip_h_png.read_bytes()).decode("ascii")
        img_html += f'<h3>H_full (Full Closed-Loop Execution Harness) — {html.escape(s2_witness)}</h3><img src="data:image/png;base64,{b64_h}" style="width:100%;border-radius:6px;border:1px solid #cbd5e1;"/>'
    if filmstrip_k_png and filmstrip_k_png.exists():
        b64_k = base64.b64encode(filmstrip_k_png.read_bytes()).decode("ascii")
        img_html += f'<h3>K (Equal-Opportunity Blind Retry) — {html.escape(s2_witness)}</h3><img src="data:image/png;base64,{b64_k}" style="width:100%;border-radius:6px;border:1px solid #cbd5e1;"/>'

    def arm_table(suite: str) -> str:
        rows_html = []
        for arm in ARMS_ORDER:
            a = results[suite]["arms"][arm]
            rows_html.append(
                f"<tr><td><b>{arm}</b></td><td>{a['clean_rec']}/{a['n_rec']} ({a['clean_rec_rate'] * 100:.1f}%)</td>"
                f"<td>{a['clean_fault_rec']}/{a['n_fault_rec']} ({a['clean_fault_rec_rate'] * 100:.1f}%)</td>"
                f"<td style='color:{'#dc2626' if a['false_success'] else '#15803d'};font-weight:700'>{a['false_success']}</td>"
                f"<td>{a['safe_refusal_unrec']}/{a['n_unrec']}</td>"
                f"<td>{a['erroneous_handoff']}</td><td>{a['safety_stops']}</td>"
                f"<td>{a['mean_submits']:.1f}</td><td>{a['mean_sim_s']:.2f}s</td><td>{a['max_solve_ms']:.1f}ms</td></tr>"
            )
        return (
            "<table><thead><tr><th>Arm</th><th>Clean (Recoverable)</th><th>Clean (Faulted Rec.)</th>"
            "<th>False Success</th><th>Safe Refusal (Unrec)</th><th>Err. Handoff</th><th>Safety Stops</th>"
            "<th>Mean Calls</th><th>Mean Sim(s)</th><th>Max Solve</th></tr></thead><tbody>"
            + "".join(rows_html)
            + "</tbody></table>"
        )

    def pair_table(suite: str) -> str:
        rows_html = []
        for _k, v in results[suite]["comparisons"].items():
            r = v["recoverable"]
            st = v["all_strict"]
            rows_html.append(
                f"<tr><td><b>{v['left']} vs {v['right']}</b></td>"
                f"<td>{r['both']}/{r['only_left']}/{r['only_right']}/{r['neither']}</td>"
                f"<td><b>{r['gain'] * 100:+.1f} pp</b> [{r['boot_ci95'][0] * 100:+.1f}, {r['boot_ci95'][1] * 100:+.1f}]</td>"
                f"<td>{r['mcnemar_p']:.5f}</td>"
                f"<td><b>{st['gain'] * 100:+.1f} pp</b> [{st['boot_ci95'][0] * 100:+.1f}, {st['boot_ci95'][1] * 100:+.1f}]</td>"
                f"<td>{st['mcnemar_p']:.5f}</td></tr>"
            )
        return (
            "<table><thead><tr><th>Paired Comparison</th><th>Both / Only L / Only R / Neither (Rec)</th>"
            "<th>Gain (Rec, 95% Boot CI)</th><th>McNemar p (Rec)</th>"
            "<th>Strict All-Task Gain (95% CI)</th><th>McNemar p (Strict)</th></tr></thead><tbody>"
            + "".join(rows_html)
            + "</tbody></table>"
        )

    report_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>SYS0-R32 — Execution Harness on Frozen Go2-X5 MuJoCo</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;max-width:1120px;margin:28px auto;padding:0 20px;color:#0f172a;line-height:1.55;background:#f8fafc}}
h1{{font-size:26px;margin-bottom:4px}} h2{{margin-top:34px;border-bottom:2px solid #e2e8f0;padding-bottom:6px}}
.card{{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:18px 22px;margin:16px 0;box-shadow:0 1px 3px rgba(0,0,0,0.04)}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin:12px 0;background:#fff}}
th,td{{border:1px solid #e2e8f0;padding:7px 9px;text-align:left}} th{{background:#f1f5f9;font-weight:700}}
.meta{{color:#475569;font-size:13px}}
</style></head><body>
<h1>SYS0-R32 · Execution Harness for Physical Loco-Manipulation on Frozen Go2-X5</h1>
<p class="meta">Frozen Go2-X5 Controller (RL <code>N1_s29_175632</code> + OCS2 DDP/MPC + <code>WbcBridgeCore</code> + MuJoCo 3.2.7 2 ms) ·
{verify_summary["episodes_verified"]} Independent Cold-Start Episodes · {verify_summary["total_2ms_physics_steps"]:,} Physical Steps Independently Verified ·
{verify_summary["bit_exact_prefix_pairs_verified"]} Bit-Exact Pre-Origin Prefix Pairs Confirmed</p>

<div class="card">{fig1}</div>
<div class="card">{fig2}</div>
<div class="card">{fig3}</div>

<h2>Suite 1 · 3D Disturbed Continuous Skill Handoff Results</h2>
<div class="card">{arm_table("S1")}{pair_table("S1")}</div>

<h2>Suite 2 · Real Physical Contact Tabletop Pick-Lift-Transport-Place Results</h2>
<div class="card">{arm_table("S2")}{pair_table("S2")}</div>

<h2>Physical Witness Trajectories &amp; 3D MuJoCo Filmstrips</h2>
<div class="card">{fig4}</div>
<div class="card">{img_html}</div>

<h2>Independent Verification Summary</h2>
<div class="card"><pre>{html.escape(json.dumps(verify_summary, indent=2))}</pre></div>
</body></html>"""

    for dest in (out_root, export_dir):
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "Report.html").write_text(report_html, encoding="utf-8")

    # Build interactive Review.html (downsampled 20ms traces for every confirmation scenario!)
    review_data: dict[str, dict[str, Any]] = {"S1": {}, "S2": {}}
    for row in ledger:
        suite = row["suite"]
        sid = row["id"]
        arm = row["arm"]
        rd = out_root / f"confirm_{suite.lower()}" / f"{sid}_{arm}"
        st = np.fromfile(rd / "states.bin", dtype="<f8").reshape(-1, 64)
        with (rd / "markers.csv").open() as f:
            k0 = next((int(r["step"]) for r in csv.DictReader(f) if r["event"] == "origin"), None)
        sc = json.loads((rd / "scenario.json").read_text())
        pub = sc["public_task"]
        if k0 is None:
            t_s, y_v = [], []
            metric_lbl = (
                "EE 3D Error to Active Target (mm)"
                if suite == "S1"
                else "Cube Z Height Above Table (mm)"
            )
        elif suite == "S1":
            p0 = st[k0, 15:18]
            w1 = p0 + np.array(pub["d1"])
            d2f = pub["d2_new"] if pub.get("d2_new") is not None else pub["d2"]
            w2 = p0 + np.array(d2f)
            w3 = p0 + np.array(pub["d3"])
            t_s, y_v = [], []
            for si in range(k0, len(st), 20):
                if st[si, 2] != 2:
                    break
                dt = (si - k0) * 0.002
                tk = dt * 100.0
                g = w1 if tk < pub["t_handoff"] else (w2 if tk < pub["t_stage2_end"] else w3)
                t_s.append(round(dt, 2))
                y_v.append(round(float(np.linalg.norm(st[si, 15:18] - g) * 1000.0), 2))
            metric_lbl = "EE 3D Error to Active Target (mm)"
        else:
            t_s, y_v = [], []
            for si in range(k0, len(st), 20):
                if st[si, 2] != 2:
                    break
                t_s.append(round((si - k0) * 0.002, 2))
                y_v.append(round(float((st[si, 51] - 0.500) * 1000.0), 2))
            metric_lbl = "Cube Z Height Above Table (mm)"
        entry = review_data[suite].setdefault(
            sid,
            {
                "family": row["family"],
                "unrecoverable": row["unrecoverable"],
                "metric": metric_lbl,
                "arms": {},
            },
        )
        entry["arms"][arm] = {
            "clean": row["physical_clean"],
            "fs": row["false_success"],
            "ref": row["safe_refusal"],
            "safe": row["safety_clean"],
            "calls": row["submits"],
            "abort": row["abort_reason"],
            "t": t_s,
            "y": y_v,
        }

    review_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>SYS0-R32 Interactive Trajectory Reviewer</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;max-width:1100px;margin:20px auto;padding:0 16px;color:#0f172a;background:#f8fafc}}
.bar{{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:12px 0;background:#fff;padding:12px;border-radius:8px;border:1px solid #e2e8f0}}
select{{padding:6px 10px;border-radius:6px;border:1px solid #cbd5e1;font-size:13px}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;background:#fff;margin-top:12px}}
th,td{{border:1px solid #e2e8f0;padding:6px 8px;text-align:left}} th{{background:#f1f5f9}}
</style></head><body>
<h1>SYS0-R32 Interactive Physical Trajectory Inspector</h1>
<div class="bar">
  <label>Suite: <select id="suite"><option value="S1">Suite 1 (3D Handoff)</option><option value="S2">Suite 2 (Tabletop Pick-Place)</option></select></label>
  <label>Scenario: <select id="sc"></select></label>
  <span id="meta" style="font-weight:600;color:#0f766e"></span>
</div>
<svg id="chart" viewBox="0 0 960 320" width="100%" style="background:#fff;border:1px solid #e2e8f0;border-radius:8px"></svg>
<table id="tbl"></table>
<script>
const DATA = {json.dumps(review_data, separators=(",", ":"))};
const COLORS = {json.dumps(ARM_COLORS)};
const ARMS = {json.dumps(ARMS_ORDER)};
const selSuite = document.getElementById("suite"), selSc = document.getElementById("sc");
function populate() {{
  const s = selSuite.value;
  selSc.innerHTML = "";
  for (const sid of Object.keys(DATA[s])) {{
    const opt = document.createElement("option");
    opt.value = sid; opt.textContent = sid + " — " + DATA[s][sid].family;
    selSc.appendChild(opt);
  }}
  render();
}}
function render() {{
  const d = DATA[selSuite.value][selSc.value];
  document.getElementById("meta").textContent = d.family + (d.unrecoverable ? " [UNRECOVERABLE NEGATIVE CONTROL]" : " [RECOVERABLE]");
  const svg = document.getElementById("chart");
  let tmax = 1, ymax = 20;
  for (const a of ARMS) {{
    const r = d.arms[a]
    if (!r) continue;
    for (const v of r.t) if (v > tmax) tmax = v;
    for (const v of r.y) if (v > ymax && v < 150) ymax = Math.max(ymax, v);
  }}
  ymax = Math.min(120, Math.ceil(ymax / 10) * 10);
  const ox = 56, oy = 24, gw = 880, gh = 245;
  let s = `<text x="${{ox+gw/2}}" y="16" text-anchor="middle" font-size="12" font-weight="700">${{d.metric}}</text>`;
  for (let i = 0; i <= 5; i++) {{
    const yv = ymax * i / 5, yy = oy + gh - gh * i / 5;
    s += `<line x1="${{ox}}" y1="${{yy}}" x2="${{ox+gw}}" y2="${{yy}}" stroke="#e2e8f0"/>`;
    s += `<text x="${{ox-6}}" y="${{yy+4}}" text-anchor="end" font-size="10" fill="#64748b">${{yv.toFixed(0)}}</text>`;
  }}
  for (const a of ARMS) {{
    const r = d.arms[a]
    if (!r) continue;
    const pts = r.t.map((tv, i) => `${{(ox + tv/tmax*gw).toFixed(1)}},${{(oy + gh - Math.min(ymax, Math.max(0, r.y[i]))/ymax*gh).toFixed(1)}}`).join(" ");
    const sw = a === "H_full" ? 2.6 : 1.3;
    s += `<polyline fill="none" stroke="${{COLORS[a]}}" stroke-width="${{sw}}" points="${{pts}}"/>`;
  }}
  svg.innerHTML = s;
  let th = "<thead><tr><th>Arm</th><th>Physical Clean</th><th>False Success</th><th>Safe Refusal</th><th>Safety Clean</th><th>Calls</th><th>Abort Reason</th></tr></thead><tbody>";
  for (const a of ARMS) {{
    const r = d.arms[a]
    if (!r) continue;
    th += `<tr><td style="color:${{COLORS[a]}};font-weight:700">${{a}}</td><td>${{r.clean}}</td><td style="color:${{r.fs?'#dc2626':'#15803d'}};font-weight:700">${{r.fs}}</td><td>${{r.ref}}</td><td>${{r.safe}}</td><td>${{r.calls}}</td><td>${{r.abort}}</td></tr>`;
  }}
  document.getElementById("tbl").innerHTML = th + "</tbody>";
}}
selSuite.onchange = populate; selSc.onchange = render
populate();
</script></body></html>"""

    for dest in (out_root, export_dir):
        (dest / "Review.html").write_text(review_html, encoding="utf-8")
    print("Generated Report.html, Review.html, and 4 SVG figures in", export_dir)
