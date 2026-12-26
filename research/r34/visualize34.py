"""Publication-Grade Visualizations, LaTeX Tables, Report.html & Interactive Review.html for SYS0-R34.

Pure stdlib + numpy (zero matplotlib dependency):
  1. fig1_2x2_decomposition.svg           — 2x2 Factorial {B0, H0, B1, H1} + Skill vs Decision vs DiD forest
  2. fig2_oracle_vs_deployable_lstation.svg — Oracle (256) vs Deployable (96) vs Held-Out 90-deg L-Station (40)
  3. fig3_synchronized_trajectories.svg   — Synchronized 2 ms trajectories: H1 Win (F7_s0), B1 Win Deployable (D34_F6_s5),
                                            B0 Win vs H0 Loss (C34_F4_s5), and Path Efficiency (C34_F2_s0)
  4. fig4_xr_hosting_semantics.svg        — Direct vs Real Upstream XR-Harness (6865484ca): sync bit-exact + async latency + revoke
  5. tables_r34.tex                       — Publication-ready LaTeX tables (booktabs)
  6. Report.html & Review.html            — Visual summary report + interactive 404-episode explorer
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path("/home/leon/projects/rua-sys0-r34-decision")
OUT_ROOT = ROOT / "outputs/SYS0-R34"
FIG_DIR = OUT_ROOT / "figures"


def _load_post(run_dir: Path) -> np.ndarray:
    raw = np.fromfile(run_dir / "states.bin", dtype=np.float64).reshape(-1, 64)
    orig = 0
    for line in (run_dir / "markers.csv").read_text().splitlines()[1:]:
        p = line.split(",")
        if len(p) >= 3 and p[2] == "origin":
            orig = int(p[0])
            break
    return raw[raw[:, 0] >= orig]


def _poly(
    xs: np.ndarray,
    ys: np.ndarray,
    x0: float,
    y0: float,
    w: float,
    h: float,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> str:
    pts = []
    step = max(1, len(xs) // 260)
    for x, y in zip(xs[::step], ys[::step], strict=False):
        px = x0 + (float(x) - xmin) / max(xmax - xmin, 1e-9) * w
        py = y0 + h - (float(np.clip(y, ymin, ymax)) - ymin) / max(ymax - ymin, 1e-9) * h
        pts.append(f"{px:.1f},{py:.1f}")
    return " ".join(pts)


def make_fig1_2x2(oracle: dict[str, Any]) -> str:
    arms = oracle["arms"]
    did = oracle["did"]
    W, H = 980, 440
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="background:#0f172a;font-family:Inter,Segoe UI,Arial,sans-serif">',
        '<text x="28" y="34" fill="#f8fafc" font-size="18" font-weight="700">SYS0-R34 Core 2x2 Factorial: Skill Upgrade (G1 - G0) vs. Equal-Skill Decision (H - B)</text>',
        '<text x="28" y="54" fill="#94a3b8" font-size="12">Oracle Simulation Truth | n = 256 cold-start episodes (64 pairs across 8 families x 8 fresh seeds) | Uniform 42.0 s deadline, 15.0 mm spec</text>',
    ]
    # Left panel: grouped bars for B0, H0, B1, H1 (Composite Task OK, Delivery, Refusal)
    px0, py0, pw, ph = 56, 90, 470, 275
    lines.append(f'<rect x="{px0}" y="{py0}" width="{pw}" height="{ph}" fill="#1e293b" rx="8"/>')
    for pct in (0, 25, 50, 75, 100):
        yy = py0 + ph - 26 - (pct / 100.0) * (ph - 52)
        lines.append(
            f'<line x1="{px0 + 36}" y1="{yy:.1f}" x2="{px0 + pw - 16}" y2="{yy:.1f}" stroke="#334155" stroke-dasharray="3,3"/>'
        )
        lines.append(
            f'<text x="{px0 + 30}" y="{yy + 4:.1f}" fill="#94a3b8" font-size="10" text-anchor="end">{pct}%</text>'
        )

    arm_order = ["B0", "H0", "B1", "H1"]
    arm_labels = ["B0 (Rule+G0)", "H0 (Feas+G0)", "B1 (Rule+G1)", "H1 (Feas+G1)"]
    metric_cols = [
        ("task_ok_rate", "#38bdf8", "Task OK (n=64)"),
        ("delivery_rate", "#10b981", "Delivery (n=48)"),
        ("refusal_rate", "#f59e0b", "Refusal (n=16)"),
    ]
    for i, a in enumerate(arm_order):
        gx = px0 + 52 + i * 102
        for j, (mk, col, _) in enumerate(metric_cols):
            val = arms[a][mk] * 100.0
            bh = (val / 100.0) * (ph - 52)
            bx = gx + j * 25
            by = py0 + ph - 26 - bh
            lines.append(
                f'<rect x="{bx}" y="{by:.1f}" width="21" height="{bh:.1f}" fill="{col}" rx="3"/>'
            )
            lines.append(
                f'<text x="{bx + 10.5:.1f}" y="{by - 4:.1f}" fill="#e2e8f0" font-size="9" text-anchor="middle">{val:.0f}</text>'
            )
        lines.append(
            f'<text x="{gx + 35}" y="{py0 + ph - 8}" fill="#cbd5e1" font-size="10.5" font-weight="600" text-anchor="middle">{arm_labels[i]}</text>'
        )
    # Legend
    for j, (_, col, lbl) in enumerate(metric_cols):
        lx = px0 + 50 + j * 145
        lines.append(f'<rect x="{lx}" y="{py0 + 8}" width="11" height="11" fill="{col}" rx="2"/>')
        lines.append(
            f'<text x="{lx + 16}" y="{py0 + 17}" fill="#e2e8f0" font-size="10.5">{lbl}</text>'
        )

    # Right panel: Effect Decomposition Forest Plot (pp)
    rx0, ry0, rw, rh = 550, 90, 404, 275
    lines.append(f'<rect x="{rx0}" y="{ry0}" width="{rw}" height="{rh}" fill="#1e293b" rx="8"/>')
    lines.append(
        f'<text x="{rx0 + 16}" y="{ry0 + 24}" fill="#f8fafc" font-size="13" font-weight="700">Effect Decomposition (Percentage Points)</text>'
    )
    effects = [
        ("Skill (G1-G0) under H", did["skill_under_H_pp"], None, "#10b981", "p_holm < 1e-10"),
        ("Skill (G1-G0) under B", did["skill_under_B_pp"], None, "#34d399", "p_holm < 1e-9"),
        (
            "Decision (H1-B1) under G1",
            did["decision_under_G1_pp"],
            None,
            "#38bdf8",
            "p_holm = 0.0156",
        ),
        (
            "Decision (H0-B0) under G0",
            did["decision_under_G0_pp"],
            None,
            "#f59e0b",
            "p_holm = 0.267 (NS)",
        ),
        (
            "Interaction DiD",
            did["did_interaction_pp"],
            did["did_ci95_pp"],
            "#a78bfa",
            f"95% CI [{did['did_ci95_pp'][0]:+.1f}, {did['did_ci95_pp'][1]:+.1f}]",
        ),
    ]
    z_x = rx0 + 180 + (0.0 - (-10.0)) / 75.0 * 195.0
    lines.append(
        f'<line x1="{z_x:.1f}" y1="{ry0 + 40}" x2="{z_x:.1f}" y2="{ry0 + rh - 26}" stroke="#64748b" stroke-dasharray="4,3"/>'
    )
    for idx, (label, val, ci, col, note) in enumerate(effects):
        yy = ry0 + 62 + idx * 42
        vx = rx0 + 180 + (val - (-10.0)) / 75.0 * 195.0
        lines.append(
            f'<text x="{rx0 + 172}" y="{yy + 4}" fill="#e2e8f0" font-size="10.5" text-anchor="end">{label}</text>'
        )
        if ci is not None:
            c0 = rx0 + 180 + (ci[0] - (-10.0)) / 75.0 * 195.0
            c1 = rx0 + 180 + (ci[1] - (-10.0)) / 75.0 * 195.0
            lines.append(
                f'<line x1="{c0:.1f}" y1="{yy}" x2="{c1:.1f}" y2="{yy}" stroke="{col}" stroke-width="3"/>'
            )
            lines.append(f'<circle cx="{vx:.1f}" cy="{yy}" r="5.5" fill="{col}"/>')
        else:
            bx0 = min(z_x, vx)
            bw = abs(vx - z_x)
            lines.append(
                f'<rect x="{bx0:.1f}" y="{yy - 8}" width="{bw:.1f}" height="16" fill="{col}" rx="3"/>'
            )
        lines.append(
            f'<text x="{vx + 8:.1f}" y="{yy - 2}" fill="#f8fafc" font-size="10" font-weight="700">{val:+.1f} pp</text>'
        )
        lines.append(
            f'<text x="{vx + 8:.1f}" y="{yy + 11}" fill="#94a3b8" font-size="9">{note}</text>'
        )

    # Footer key takeaway
    lines.append('<rect x="56" y="380" width="898" height="44" fill="#172554" rx="6"/>')
    lines.append(
        '<text x="72" y="399" fill="#bfdbfe" font-size="11" font-weight="600">Finding: Skill upgrade (G1-G0 = +50.0 to +54.7 pp) drives 100% of recoverable delivery gains (B1=H1=48/48). Equal-skill decision H1 adds +12.5 pp</text>'
    )
    lines.append(
        '<text x="72" y="415" fill="#93c5fd" font-size="11">(8/8 vs 0/8 honest time-infeasible refusals on F7, p_holm=0.0156) and cuts base path -11.1%, whereas H0 under unstable G0 causes 32 false refusals &amp; 2 stops.</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines)


def make_fig2_validity(
    oracle: dict[str, Any], deployable: dict[str, Any], lstation: dict[str, Any]
) -> str:
    W, H = 980, 410
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="background:#0f172a;font-family:Inter,Segoe UI,Arial,sans-serif">',
        '<text x="28" y="34" fill="#f8fafc" font-size="18" font-weight="700">Generalization &amp; Validity Boundary: Oracle vs. Deployable Perception vs. Held-Out 90-deg L-Station</text>',
        '<text x="28" y="54" fill="#94a3b8" font-size="12">Identical frozen B1 vs H1 controllers (zero retuning) | 392 pre-registered cold-start runs (256 Oracle + 96 Deployable + 40 L-Station) | 0 False Successes</text>',
    ]
    panels = [
        (
            "Parallel Oracle (n=64 pairs)",
            oracle["arms"]["B1"],
            oracle["arms"]["H1"],
            oracle["contrasts"]["H1_vs_B1"],
        ),
        (
            "Deployable Noisy/30ms/5% Drop (n=48)",
            deployable["arms"]["B1"],
            deployable["arms"]["H1"],
            deployable["contrasts"]["H1_vs_B1"],
        ),
        (
            "Held-Out 90-deg L-Station (n=20)",
            lstation["arms"]["B1"],
            lstation["arms"]["H1"],
            lstation["contrasts"]["H1_vs_B1"],
        ),
    ]
    for idx, (title, b1, h1, con) in enumerate(panels):
        px = 28 + idx * 316
        py, pw, ph = 78, 298, 286
        lines.append(f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" fill="#1e293b" rx="8"/>')
        lines.append(
            f'<text x="{px + 14}" y="{py + 24}" fill="#f8fafc" font-size="12.5" font-weight="700">{title}</text>'
        )
        lines.append(
            f'<text x="{px + 14}" y="{py + 42}" fill="{"#34d399" if con["diff_pp"] > 0 else "#fbbf24"}" font-size="11">'
            f"H1 - B1: {con['diff_pp']:+.1f} pp (p={con['mcnemar_p']:.4f}) | H1:{con['H1_only']} vs B1:{con['B1_only']}</text>"
        )
        metrics = [
            ("Overall OK", b1["task_ok_rate"] * 100, h1["task_ok_rate"] * 100),
            ("Delivery", b1["delivery_rate"] * 100, h1["delivery_rate"] * 100),
            ("Refusal", b1["refusal_rate"] * 100, h1["refusal_rate"] * 100),
        ]
        for mi, (mlbl, bv, hv) in enumerate(metrics):
            gx = px + 34 + mi * 86
            for bi, (v, col) in enumerate(((bv, "#6366f1"), (hv, "#10b981"))):
                bh = (v / 100.0) * 140.0
                bx = gx + bi * 28
                by = py + 206 - bh
                lines.append(
                    f'<rect x="{bx}" y="{by:.1f}" width="24" height="{bh:.1f}" fill="{col}" rx="3"/>'
                )
                lines.append(
                    f'<text x="{bx + 12}" y="{by - 4:.1f}" fill="#e2e8f0" font-size="9.5" text-anchor="middle">{v:.0f}%</text>'
                )
            lines.append(
                f'<text x="{gx + 26}" y="{py + 222}" fill="#cbd5e1" font-size="10" text-anchor="middle">{mlbl}</text>'
            )
        # Bottom stats strip
        lines.append(
            f'<line x1="{px + 12}" y1="{py + 236}" x2="{px + pw - 12}" y2="{py + 236}" stroke="#334155"/>'
        )
        lines.append(
            f'<text x="{px + 14}" y="{py + 254}" fill="#a5b4fc" font-size="10">B1: stops={b1["safety_stops"]} FR={b1["false_refusal"]} path={b1["mean_base_path_m"]:.2f}m</text>'
        )
        lines.append(
            f'<text x="{px + 14}" y="{py + 271}" fill="#6ee7b7" font-size="10">H1: stops={h1["safety_stops"]} FR={h1["false_refusal"]} path={h1["mean_base_path_m"]:.2f}m</text>'
        )

    # Legend bar
    lines.append(
        '<rect x="28" y="376" width="14" height="12" fill="#6366f1" rx="2"/><text x="48" y="386" fill="#e2e8f0" font-size="11">B1 (Strong Rule Baseline + G1)</text>'
    )
    lines.append(
        '<rect x="260" y="376" width="14" height="12" fill="#10b981" rx="2"/><text x="280" y="386" fill="#e2e8f0" font-size="11">H1 (State/Time Feasibility Decision + G1)</text>'
    )
    lines.append(
        '<text x="952" y="386" fill="#fbbf24" font-size="11" text-anchor="end">Deployable Boundary: B1 recentering beats H1 on recoverable delivery (-16.7 pp)</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines)


def make_fig3_trajectories() -> str:
    W, H = 980, 560
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="background:#0f172a;font-family:Inter,Segoe UI,Arial,sans-serif">',
        '<text x="28" y="32" fill="#f8fafc" font-size="18" font-weight="700">Synchronized 2 ms Physical Trajectories: H-Win, B-Win Counterexamples, and Path Efficiency</text>',
        '<text x="28" y="51" fill="#94a3b8" font-size="12">Direct reconstructions from immutable states.bin (500 Hz physics) showing exact causal mechanisms of wins and losses</text>',
    ]
    specs = [
        (
            "1. H1 Win vs B1 Loss — C34_F7_late_time_infeasible_b_s0 (Oracle)",
            "H1 cleanly refuses + HOLD @ 31.4 s (0.33 m saved) | B1 blindly walks into 42.6 s timeout",
            OUT_ROOT / "confirm34_oracle/C34_F7_late_time_infeasible_b_s0_H1",
            OUT_ROOT / "confirm34_oracle/C34_F7_late_time_infeasible_b_s0_B1",
            "path",
            "Cumulative Base Path (m)",
            (0.0, 2.0),
            "#10b981",
            "#f43f5e",
            "H1 (HOLD @ 31.4s)",
            "B1 (Timeout @ 42.6s)",
        ),
        (
            "2. B1 Win vs H1 Loss — D34_F6_sideways_cube_nudge_s5 (Deployable Obs)",
            "B1 re-centers base & delivers (6.4 mm @ 38.5 s) | H1 borderline arm_only drops cube @ 23.0 s",
            OUT_ROOT / "confirm34_deployable/D34_F6_sideways_cube_nudge_s5_H1",
            OUT_ROOT / "confirm34_deployable/D34_F6_sideways_cube_nudge_s5_B1",
            "cube_z",
            "Cube Height Z (m)",
            (0.0, 0.72),
            "#f59e0b",
            "#38bdf8",
            "H1 (Floor drop @ 23.0s)",
            "B1 (Delivered 6.4mm)",
        ),
        (
            "3. B0 Win vs H0 Loss — C34_F4_switch_plus_nudge_s5 (Legacy G0)",
            "B0 finishes @ 39.0 s (4.7 mm) | H0 oscillatory D2 polish hits lost_foot_support @ 35.3 s",
            OUT_ROOT / "confirm34_oracle/C34_F4_switch_plus_nudge_s5_H0",
            OUT_ROOT / "confirm34_oracle/C34_F4_switch_plus_nudge_s5_B0",
            "tilt",
            "Base Tilt Angle (deg)",
            (0.0, 14.0),
            "#fb7185",
            "#a5b4fc",
            "H0 (Stop @ 35.3s)",
            "B0 (Delivered 4.7mm)",
        ),
        (
            "4. Borderline Path Efficiency — C34_F2_borderline_offset_nudge_s0 (Oracle)",
            "Both deliver 100%; H1 skips Station A & Table B walks (-28% base path: 1.05 m vs 1.46 m)",
            OUT_ROOT / "confirm34_oracle/C34_F2_borderline_offset_nudge_s0_H1",
            OUT_ROOT / "confirm34_oracle/C34_F2_borderline_offset_nudge_s0_B1",
            "path",
            "Cumulative Base Path (m)",
            (0.0, 1.8),
            "#10b981",
            "#6366f1",
            "H1 (1.05 m)",
            "B1 (1.46 m)",
        ),
    ]

    for idx, (title, sub, p_h, p_b, mode, ylabel, ylim, col_h, col_b, lbl_h, lbl_b) in enumerate(
        specs
    ):
        col_i = idx % 2
        row_i = idx // 2
        x0 = 28 + col_i * 474
        y0 = 70 + row_i * 242
        w, h = 454, 224
        lines.append(f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="#1e293b" rx="8"/>')
        lines.append(
            f'<text x="{x0 + 14}" y="{y0 + 20}" fill="#f8fafc" font-size="11.5" font-weight="700">{html.escape(title)}</text>'
        )
        lines.append(
            f'<text x="{x0 + 14}" y="{y0 + 35}" fill="#94a3b8" font-size="9.5">{html.escape(sub)}</text>'
        )

        px0, py0, pw, ph = x0 + 46, y0 + 50, w - 62, h - 82
        lines.append(
            f'<rect x="{px0}" y="{py0}" width="{pw}" height="{ph}" fill="#0f172a" rx="4"/>'
        )
        for frac in (0.0, 0.5, 1.0):
            yy = py0 + ph - frac * ph
            val = ylim[0] + frac * (ylim[1] - ylim[0])
            lines.append(
                f'<line x1="{px0}" y1="{yy:.1f}" x2="{px0 + pw}" y2="{yy:.1f}" stroke="#1e293b"/>'
            )
            lines.append(
                f'<text x="{px0 - 5}" y="{yy + 3:.1f}" fill="#94a3b8" font-size="9" text-anchor="end">{val:.2f}</text>'
            )
        for ts in (0, 10, 20, 30, 42):
            xx = px0 + (ts / 43.0) * pw
            lines.append(
                f'<text x="{xx:.1f}" y="{py0 + ph + 13}" fill="#94a3b8" font-size="9" text-anchor="middle">{ts}s</text>'
            )
        lines.append(
            f'<text x="{px0 - 34}" y="{py0 + ph / 2:.1f}" fill="#cbd5e1" font-size="9" text-anchor="middle" transform="rotate(-90 {px0 - 34} {py0 + ph / 2:.1f})">{ylabel}</text>'
        )

        for p_run, col in ((p_b, col_b), (p_h, col_h)):
            post = _load_post(p_run)
            ts = np.arange(len(post)) * 0.002
            if mode == "path":
                dxy = np.linalg.norm(np.diff(post[:, 8:10], axis=0), axis=1)
                ys = np.concatenate([[0.0], np.cumsum(dxy)])
            elif mode == "cube_z":
                ys = post[:, 51]
            else:
                ys = post[:, 62]
            pts = _poly(ts, ys, px0, py0, pw, ph, 0.0, 43.0, ylim[0], ylim[1])
            lines.append(
                f'<polyline fill="none" stroke="{col}" stroke-width="2.2" points="{pts}"/>'
            )

        # Legend inside card
        lines.append(
            f'<rect x="{px0 + 6}" y="{py0 + ph + 17}" width="10" height="8" fill="{col_h}" rx="2"/><text x="{px0 + 20}" y="{py0 + ph + 25}" fill="#e2e8f0" font-size="9.5">{html.escape(lbl_h)}</text>'
        )
        lines.append(
            f'<rect x="{px0 + 175}" y="{py0 + ph + 17}" width="10" height="8" fill="{col_b}" rx="2"/><text x="{px0 + 189}" y="{py0 + ph + 25}" fill="#e2e8f0" font-size="9.5">{html.escape(lbl_b)}</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines)


def make_fig4_xr(xr: dict[str, Any]) -> str:
    W, H = 980, 320
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" style="background:#0f172a;font-family:Inter,Segoe UI,Arial,sans-serif">',
        '<text x="28" y="34" fill="#f8fafc" font-size="18" font-weight="700">Stage 3B: Paired Direct vs. Real Upstream XR-Harness (6865484ca) on Identical R34 H1 Script</text>',
        '<text x="28" y="54" fill="#94a3b8" font-size="12">Separating Transport/Authorization Semantics from Physical Delivery | 12 SOLO Runs (6 Sync + 4 Async Wall-Clock + 2 Live Revocation)</text>',
    ]
    # Table-like clean visual cards for Sync, Async, Revoke
    runs = xr["runs"]
    sync_runs = [r for r in runs if r["id"].startswith("sync_")]
    async_runs = [r for r in runs if r["id"].startswith("async_")]
    rev_runs = [r for r in runs if r["id"].startswith("revoke_")]

    # Left card: Sync bit-exact parity
    lines.append('<rect x="28" y="76" width="300" height="218" fill="#1e293b" rx="8"/>')
    lines.append(
        '<text x="42" y="100" fill="#34d399" font-size="13" font-weight="700">A. Sync Paired Equivalence (6 runs)</text>'
    )
    lines.append(
        f'<text x="42" y="120" fill="#cbd5e1" font-size="11">All pairs bit-exact states.bin: {xr["sync_bit_exact_all"]}</text>'
    )
    for i, sp in enumerate(xr["sync_pairs"]):
        yy = 148 + i * 44
        xr_r = [r for r in sync_runs if r["id"] == f"sync_{sp['family']}_xr"][0]
        lines.append(f'<rect x="42" y="{yy - 16}" width="272" height="36" fill="#0f172a" rx="5"/>')
        lines.append(
            f'<text x="50" y="{yy}" fill="#f8fafc" font-size="10.5" font-weight="600">{sp["family"]}</text>'
        )
        lines.append(
            f'<text x="50" y="{yy + 14}" fill="#94a3b8" font-size="9.5">sha={sp["xr_sha"]} | skills={xr_r["skill_dispatch_count"]} | p50={xr_r["xr_rpc_latency"]["p50_ms"]:.2f}ms</text>'
        )

    # Middle card: Async wall-clock
    lines.append('<rect x="342" y="76" width="312" height="218" fill="#1e293b" rx="8"/>')
    lines.append(
        '<text x="356" y="100" fill="#38bdf8" font-size="13" font-weight="700">B. Async Wall-Clock (ASYNC_REALTIME=1)</text>'
    )
    for i, r in enumerate(async_runs):
        yy = 128 + i * 40
        ok_txt = "PASS" if r["physical_success"] else "FAIL"
        col = "#10b981" if r["physical_success"] else "#f43f5e"
        lines.append(f'<rect x="356" y="{yy - 14}" width="284" height="33" fill="#0f172a" rx="5"/>')
        lines.append(
            f'<text x="364" y="{yy + 1}" fill="#f8fafc" font-size="10.5" font-weight="600">{r["transport"].upper()} +{int(r["inject_delay_ms"])}ms</text>'
        )
        lines.append(
            f'<text x="480" y="{yy + 1}" fill="{col}" font-size="10.5" font-weight="700">{ok_txt} ({r["final_xy_err_mm"]:.1f}mm)</text>'
        )
        lines.append(
            f'<text x="364" y="{yy + 14}" fill="#94a3b8" font-size="9.2">t={r["completion_s"]:.1f}s | safe={int(r["safety_ok"])} | p50={r["xr_rpc_latency"]["p50_ms"]:.1f}ms p95={r["xr_rpc_latency"]["p95_ms"]:.1f}ms</text>'
        )

    # Right card: Live Revocation -> PERMISSION_DENIED -> HOLD
    lines.append('<rect x="668" y="76" width="284" height="218" fill="#1e293b" rx="8"/>')
    lines.append(
        '<text x="682" y="100" fill="#f59e0b" font-size="13" font-weight="700">C. Mid-Carry Revocation &amp; HOLD</text>'
    )
    for i, r in enumerate(rev_runs):
        yy = 136 + i * 74
        ev = r.get("revoke_evidence", {})
        lines.append(f'<rect x="682" y="{yy - 16}" width="256" height="62" fill="#0f172a" rx="5"/>')
        lines.append(
            f'<text x="692" y="{yy}" fill="#f8fafc" font-size="11" font-weight="600">{r["id"]}</text>'
        )
        lines.append(
            f'<text x="692" y="{yy + 16}" fill="#fbbf24" font-size="10">Revoked RPC: {ev.get("denied_err_code", "N/A")}</text>'
        )
        lines.append(
            f'<text x="692" y="{yy + 32}" fill="#34d399" font-size="10">Re-auth HOLD: ref_ok={int(r["refusal_correct"])} safe={int(r["safety_ok"])} FS={int(r["false_success"])}</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines)


def make_latex_tables(
    oracle: dict[str, Any], deployable: dict[str, Any], lstation: dict[str, Any], xr: dict[str, Any]
) -> str:
    oa = oracle["arms"]
    da = deployable["arms"]
    la = lstation["arms"]
    did = oracle["did"]
    oc = oracle["contrasts"]
    dc = deployable["contrasts"]["H1_vs_B1"]
    lc = lstation["contrasts"]["H1_vs_B1"]
    dsub = deployable["sub_contrasts"]

    tex = r"""% Auto-generated publication-ready LaTeX tables for SYS0-R34
\begin{table}[t]
\centering
\caption{SYS0-R34 Equal-Skill $2 \times 2$ Factorial ($\{B, H\} \times \{G_0, G_1\}$) on Parallel Two-Station Oracle Truth ($n=256$), Matched Deployable Perception ($n=96$), and Held-Out $90^\circ$ L-Station ($n=40$). All arms share identical skills, safety guards, 42.0\,s deadline, and 15.0\,mm tolerance.}
\label{tab:r34_main}
\small
\begin{tabular}{lcccccccccc}
\toprule
Suite / Arm & Task OK & Deliv. & Refusal & FS & FR & Stops & Viol. & Time (s) & Path (m) & Err (mm) \\
\midrule
"""
    for label, a in [
        (r"Oracle $B_0$ (Rule+$G_0$)", oa["B0"]),
        (r"Oracle $H_0$ (Feas+$G_0$)", oa["H0"]),
        (r"Oracle $B_1$ (Rule+$G_1$)", oa["B1"]),
        (r"Oracle $H_1$ (Feas+$G_1$)", oa["H1"]),
    ]:
        tex += (
            f"{label} & {a['task_ok']}/{a['n_total']} ({a['task_ok_rate'] * 100:.1f}\\%) & "
            f"{a['delivery_ok']}/{a['n_recoverable']} ({a['delivery_rate'] * 100:.1f}\\%) & "
            f"{a['refusal_ok']}/{a['n_unrecoverable']} ({a['refusal_rate'] * 100:.1f}\\%) & "
            f"{a['false_success']} & {a['false_refusal']} & {a['safety_stops']} & {a['indep_phys_violations']} & "
            f"{a['mean_completion_s_all']:.1f} & {a['mean_base_path_m']:.2f} & {a['mean_err_mm_delivered']:.1f} \\\\\n"
        )
    tex += r"\midrule" + "\n"
    for label, a in [
        (r"Deployable $B_1$ (Noise/30ms/5\%)", da["B1"]),
        (r"Deployable $H_1$ (Noise/30ms/5\%)", da["H1"]),
        (r"Held-Out $90^\circ$ L-Stn $B_1$", la["B1"]),
        (r"Held-Out $90^\circ$ L-Stn $H_1$", la["H1"]),
    ]:
        tex += (
            f"{label} & {a['task_ok']}/{a['n_total']} ({a['task_ok_rate'] * 100:.1f}\\%) & "
            f"{a['delivery_ok']}/{a['n_recoverable']} ({a['delivery_rate'] * 100:.1f}\\%) & "
            f"{a['refusal_ok']}/{a['n_unrecoverable']} ({a['refusal_rate'] * 100:.1f}\\%) & "
            f"{a['false_success']} & {a['false_refusal']} & {a['safety_stops']} & {a['indep_phys_violations']} & "
            f"{a['mean_completion_s_all']:.1f} & {a['mean_base_path_m']:.2f} & {a['mean_err_mm_delivered']:.1f} \\\\\n"
        )
    tex += r"""\bottomrule
\end{tabular}
\end{table}

\begin{table}[t]
\centering
\caption{Exact Paired $2 \times 2$ Contingencies, McNemar / Holm Tests, and Skill$\times$Decision DiD Decomposition.}
\label{tab:r34_paired}
\small
\begin{tabular}{lccccccc}
\toprule
Paired Contrast & $n$ & Both OK & A Only & B Only & Both Fail & $\Delta$ (pp) & Exact $p$ ($p_{\text{Holm}}$) \\
\midrule
"""
    rows_c = [
        (r"Oracle $H_1$ vs $B_1$ (All)", oc["H1_vs_B1"], "H1", "B1", True),
        (r"Oracle $H_0$ vs $B_0$ (All)", oc["H0_vs_B0"], "H0", "B0", True),
        (r"Oracle $B_1$ vs $B_0$ (Skill)", oc["B1_vs_B0"], "B1", "B0", True),
        (r"Oracle $H_1$ vs $H_0$ (Skill)", oc["H1_vs_H0"], "H1", "H0", True),
        (r"Deployable $H_1$ vs $B_1$ (All)", dc, "H1", "B1", False),
        (r"Deployable $H_1$ vs $B_1$ (Recov.)", dsub["H1_vs_B1_recoverable"], "H1", "B1", False),
        (r"Deployable $H_1$ vs $B_1$ (Unrec.)", dsub["H1_vs_B1_unrecoverable"], "H1", "B1", False),
        (r"Held-Out $90^\circ$ $H_1$ vs $B_1$", lc, "H1", "B1", False),
    ]
    for lbl, c, a, b, has_h in rows_c:
        p_s = f"{c['mcnemar_p']:.4g}"
        if has_h:
            p_s += f" ({c['mcnemar_p_holm']:.4g})"
        tex += f"{lbl} & {c['n_pairs']} & {c['both_ok']} & {c[a + '_only']} & {c[b + '_only']} & {c['both_fail']} & {c['diff_pp']:+.2f} & {p_s} \\\\\n"
    tex += (
        r"\midrule"
        + f"\n\\multicolumn{{8}}{{l}}{{Oracle Skill$\\times$Decision DiD: $({did['decision_under_G1_pp']:+.2f}) - ({did['decision_under_G0_pp']:+.2f}) = {did['did_interaction_pp']:+.2f}$ pp (95\\% boot CI $[{did['did_ci95_pp'][0]:+.2f}, {did['did_ci95_pp'][1]:+.2f}]$ pp).}} \\\\\n"
        + f"\\multicolumn{{8}}{{l}}{{Stage 3B XR-Harness (6865484ca): sync bit-exact={xr['sync_bit_exact_all']} (3/3 pairs), 0 unsafe dispatches, live revoke PERMISSION\\_DENIED $\\to$ HOLD.}} \\\\\n"
        + r"""\bottomrule
\end{tabular}
\end{table}
"""
    )
    return tex


def make_report_and_review(
    oracle: dict[str, Any],
    deployable: dict[str, Any],
    lstation: dict[str, Any],
    xr: dict[str, Any],
    all_rows: list[dict[str, Any]],
) -> tuple[str, str]:
    report_html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>SYS0-R34 Scientific Report</title>
<style>
body{background:#0b1120;color:#e2e8f0;font-family:Inter,Segoe UI,Arial,sans-serif;max-width:1120px;margin:0 auto;padding:28px;line-height:1.55}
h1,h2,h3{color:#f8fafc} .card{background:#1e293b;border-radius:10px;padding:18px;margin:16px 0}
table{border-collapse:collapse;width:100%;font-size:13px} th,td{border-bottom:1px solid #334155;padding:7px 9px;text-align:right}
th:first-child,td:first-child{text-align:left} th{color:#93c5fd} img,object{max-width:100%;border-radius:8px;margin:10px 0}
.badge{display:inline-block;padding:3px 9px;border-radius:999px;font-size:12px;font-weight:700;margin-right:6px}
.ok{background:#065f46;color:#6ee7b7} .warn{background:#78350f;color:#fde68a}
</style></head><body>
<h1>SYS0-R34: Equal-Skill Recovery Decision vs. Manipulation Skill Upgrade</h1>
<p><span class="badge ok">404 Pre-Registered Cold-Start Runs</span><span class="badge ok">0/404 False Successes</span><span class="badge warn">Oracle-to-Deployable Boundary Exposed</span></p>
<div class="card"><h2>1. Core 2x2 Skill x Decision Decomposition</h2>
<img src="figures/fig1_2x2_decomposition.svg" alt="2x2 Decomposition"/>
<img src="figures/fig2_oracle_vs_deployable_lstation.svg" alt="Validity Boundary"/></div>
<div class="card"><h2>2. Synchronized 2 ms Trajectories (H-Win &amp; B-Win Counterexamples)</h2>
<img src="figures/fig3_synchronized_trajectories.svg" alt="Synchronized Trajectories"/></div>
<div class="card"><h2>3. 3D MuJoCo EGL Filmstrips</h2>
<h3>3.1 Held-Out 90-deg L-Station Real Yaw-Turn Carry (Zero Retuning)</h3>
<img src="figures/filmstrip_r34_lstation_90deg.png" alt="L-Station 90 deg"/>
<h3>3.2 H1 Win vs B1 Loss (C34_F7_late_time_infeasible_b_s0)</h3>
<img src="figures/filmstrip_r34_H1_win_vs_B1.png" alt="H1 win vs B1"/>
<h3>3.3 B1 Win vs H1 Loss under Deployable Perception (D34_F6_sideways_cube_nudge_s5)</h3>
<img src="figures/filmstrip_r34_B1_win_deployable.png" alt="B1 win deployable"/>
<h3>3.4 Borderline Path Efficiency (C34_F2_borderline_offset_nudge_s0: -28% Path)</h3>
<img src="figures/filmstrip_r34_F2_path_efficiency.png" alt="F2 path efficiency"/></div>
<div class="card"><h2>4. Stage 3B: Paired Direct vs. Real Upstream XR-Harness Hosting</h2>
<img src="figures/fig4_xr_hosting_semantics.svg" alt="XR Hosting"/></div>
</body></html>"""

    compact_rows = [
        {
            "suite": r["suite"],
            "id": r["id"],
            "family": r["family"],
            "arm": r["arm"],
            "ok": int(r["refusal_correct"] if r["expect_refusal"] else r["physical_success"]),
            "exp_ref": int(r["expect_refusal"]),
            "fs": int(r["false_success"]),
            "fr": int(r["false_refusal"]),
            "safe": int(r["safety_ok"]),
            "t": r["completion_s"],
            "err": round(r["final_xy_err_mm"], 1),
            "path": round(r["base_path_m"], 2),
            "phase": r["final_phase"],
            "reason": r.get("abort_reason") or r.get("stop_reason") or "",
        }
        for r in all_rows
    ]
    review_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>SYS0-R34 Interactive 404-Run Explorer</title>
<style>
body{{background:#0b1120;color:#e2e8f0;font-family:Inter,Segoe UI,Arial,sans-serif;margin:0;padding:20px}}
.bar{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}}
select,input{{background:#1e293b;color:#f8fafc;border:1px solid #334155;padding:6px 10px;border-radius:6px}}
table{{border-collapse:collapse;width:100%;font-size:12.5px}} th,td{{border-bottom:1px solid #1e293b;padding:5px 8px;text-align:left}}
th{{background:#1e293b;position:sticky;top:0}} .pass{{color:#34d399;font-weight:700}} .fail{{color:#fb7185;font-weight:700}}
</style></head><body>
<h2>SYS0-R34 Interactive Audit Explorer (404 Pre-Registered Episodes)</h2>
<div class="bar">
<select id="suite"><option value="">All Suites</option><option>oracle</option><option>deployable</option><option>lstation</option><option>xr</option></select>
<select id="arm"><option value="">All Arms</option><option>B0</option><option>H0</option><option>B1</option><option>H1</option></select>
<select id="ok"><option value="">All Outcomes</option><option value="1">PASS</option><option value="0">FAIL</option></select>
<input id="q" placeholder="Filter family/id/reason..."/>
<span id="cnt" style="align-self:center;color:#93c5fd"></span>
</div>
<table><thead><tr><th>Suite</th><th>ID</th><th>Family</th><th>Arm</th><th>OK</th><th>FS</th><th>FR</th><th>Safe</th><th>t(s)</th><th>Err(mm)</th><th>Path(m)</th><th>Phase</th><th>Reason</th></tr></thead><tbody id="tb"></tbody></table>
<script>
const DATA = {json.dumps(compact_rows)};
function render(){{
  const s=document.getElementById('suite').value, a=document.getElementById('arm').value, o=document.getElementById('ok').value, q=document.getElementById('q').value.toLowerCase();
  const f=DATA.filter(r=>(!s||r.suite===s)&&(!a||r.arm===a)&&(!o||String(r.ok)===o)&&(!q||(r.id+r.family+r.reason+r.phase).toLowerCase().includes(q)));
  document.getElementById('cnt').textContent = f.length + ' / ' + DATA.length + ' episodes | OK=' + f.filter(r=>r.ok).length + ' | Safe=' + f.filter(r=>r.safe).length + ' | FS=' + f.filter(r=>r.fs).length;
  document.getElementById('tb').innerHTML = f.map(r=>`<tr><td>${{r.suite}}</td><td>${{r.id}}</td><td>${{r.family}}</td><td>${{r.arm}}</td><td class="${{r.ok?'pass':'fail'}}">${{r.ok?'PASS':'FAIL'}}</td><td>${{r.fs}}</td><td>${{r.fr}}</td><td>${{r.safe}}</td><td>${{r.t}}</td><td>${{r.err}}</td><td>${{r.path}}</td><td>${{r.phase}}</td><td>${{r.reason}}</td></tr>`).join('');
}}
['suite','arm','ok','q'].forEach(id=>document.getElementById(id).addEventListener('input',render));
render();
</script></body></html>"""
    return report_html, review_html


def main() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    oracle = json.loads((OUT_ROOT / "confirm34_oracle/summary.json").read_text())
    deployable = json.loads((OUT_ROOT / "confirm34_deployable/summary.json").read_text())
    lstation = json.loads((OUT_ROOT / "confirm34_lstation/summary.json").read_text())
    xr = json.loads((OUT_ROOT / "xr_paired34/summary.json").read_text())

    (FIG_DIR / "fig1_2x2_decomposition.svg").write_text(make_fig1_2x2(oracle))
    (FIG_DIR / "fig2_oracle_vs_deployable_lstation.svg").write_text(
        make_fig2_validity(oracle, deployable, lstation)
    )
    (FIG_DIR / "fig3_synchronized_trajectories.svg").write_text(make_fig3_trajectories())
    (FIG_DIR / "fig4_xr_hosting_semantics.svg").write_text(make_fig4_xr(xr))
    (OUT_ROOT / "tables_r34.tex").write_text(make_latex_tables(oracle, deployable, lstation, xr))

    all_rows: list[dict[str, Any]] = []
    for tag, p in [
        ("oracle", OUT_ROOT / "confirm34_oracle/ledger.json"),
        ("deployable", OUT_ROOT / "confirm34_deployable/ledger.json"),
        ("lstation", OUT_ROOT / "confirm34_lstation/ledger.json"),
    ]:
        for r in json.loads(p.read_text()):
            all_rows.append({"suite": tag, **r})
    for r in xr["runs"]:
        all_rows.append({"suite": "xr", **r})

    rep_html, rev_html = make_report_and_review(oracle, deployable, lstation, xr, all_rows)
    (OUT_ROOT / "Report.html").write_text(rep_html)
    (OUT_ROOT / "Review.html").write_text(rev_html)
    print(
        f"Generated 4 SVGs, tables_r34.tex, Report.html, and Review.html ({len(all_rows)} runs) -> {OUT_ROOT}"
    )


if __name__ == "__main__":
    main()
