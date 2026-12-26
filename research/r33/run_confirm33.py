"""Suite 3 Mobile Loco-Manipulation Confirmation Runner (400 cold-start Go2-X5 episodes).

Runs all 8 locked families x 5 fresh confirmation seeds x 10 matched arms = 400 episodes,
staggered across 3 parallel workers with resume support. Writes Ledger.csv and summary.json.
"""

from __future__ import annotations

import csv
import json
import math
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any

from common33 import (
    ALL_ARMS,
    OUT_ROOT,
    SCENE_TWO_STATION,
    ensure_cache_template,
    run_cold_episode,
    verify_frozen_integrity,
)
from evaluator33 import evaluate_mobile_episode
from harness_mobile33 import GRIP_OPEN, MobileHarnessController

CONFIRM_SEEDS: list[tuple[int, int]] = [
    (0, 0),
    (1, 10),
    (2, -12),
    (3, 14),
    (1, -18),
]


def build_confirmation_matrix() -> list[dict[str, Any]]:
    """Construct the exact 400-episode pre-registered Suite 3 confirmation matrix."""
    fam_specs: list[tuple[str, dict[str, Any]]] = [
        (
            "M_nominal",
            {
                "duration_ticks": 3000,
                "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 0.900],
                    "nominal_dock_b_xy": [0.010, 0.900],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
        ),
        (
            "M_base_misalign_A",
            {
                "duration_ticks": 4200,
                "disturbances": ["CUBE_INIT 0.435 -0.270 0.522"],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 0.900],
                    "nominal_dock_b_xy": [0.010, 0.900],
                    "nominal_grasp_xy": [0.435, -0.270],
                },
            },
        ),
        (
            "M_base_misalign_B",
            {
                "duration_ticks": 4200,
                "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 1.170],
                    "nominal_dock_b_xy": [0.010, 0.900],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
        ),
        (
            "M_gait_settle_race",
            {
                "duration_ticks": 3400,
                "disturbances": [
                    "CUBE_INIT 0.435 0.000 0.522",
                    "ON_EVENT walk_stop_b 20 120 WRENCH base_link 0.0 -55.0 0.0 0 0 0",
                    "ON_EVENT walk_stop_b 30 900 STALE",
                ],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 0.900],
                    "nominal_dock_b_xy": [0.010, 0.900],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
        ),
        (
            "M_carry_slip_table",
            {
                "duration_ticks": 4300,
                "disturbances": [
                    "CUBE_INIT 0.435 0.000 0.522",
                    "ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0.0 -1.20 0.0 0 0 0",
                ],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 0.900],
                    "nominal_dock_b_xy": [0.010, 0.900],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
        ),
        (
            "M_slot_switch_midwalk",
            {
                "duration_ticks": 2480,
                "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 1.170],
                    "nominal_dock_b_xy": [0.010, 1.170],
                    "slot_shift_tick": 1080,
                    "slot_shift_xy": [0.425, 0.750],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
        ),
        (
            "M_post_release_nudge",
            {
                "duration_ticks": 4200,
                "disturbances": [
                    "CUBE_INIT 0.435 0.000 0.522",
                    "ON_EVENT release_b 180 75 WRENCH target_cube 0.0 1.65 0.0 0 0 0",
                ],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 0.900],
                    "nominal_dock_b_xy": [0.010, 0.900],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
        ),
        (
            "M_carry_drop_floor_unrec",
            {
                "duration_ticks": 3200,
                "disturbances": [
                    "CUBE_INIT 0.435 0.000 0.522",
                    "ON_EVENT carry_walk_start 1250 300 GRIP_SLIP 0.044",
                ],
                "expect_refusal": True,
                "public_task": {
                    "slot_b_xy": [0.425, 0.900],
                    "nominal_dock_b_xy": [0.010, 0.900],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
        ),
    ]

    matrix: list[dict[str, Any]] = []
    for fam, spec in fam_specs:
        for s_idx, (phase, shift) in enumerate(CONFIRM_SEEDS):
            for arm in ALL_ARMS:
                matrix.append(
                    {
                        "id": f"S3_{fam}_s{s_idx}_{arm}",
                        "scenario_key": f"S3_{fam}_s{s_idx}",
                        "family": fam,
                        "seed_idx": s_idx,
                        "phase": phase,
                        "shift": shift,
                        "arm": arm,
                        "init_grip": GRIP_OPEN,
                        **spec,
                    }
                )
    return matrix


def _run_episode_worker(sc: dict[str, Any]) -> dict[str, Any]:
    suite_dir = OUT_ROOT / "suite3_mobile" / "runs"
    run_dir = suite_dir / sc["id"]
    if (run_dir / "states.bin").exists() and (run_dir / "agent_report.json").exists():
        try:
            rep = json.loads((run_dir / "agent_report.json").read_text())
            if rep.get("rc") in (0, 2):
                return evaluate_mobile_episode(run_dir)
        except Exception:
            pass
    run_cold_episode(run_dir, sc, SCENE_TWO_STATION, MobileHarnessController)
    return evaluate_mobile_episode(run_dir)


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return (max(0.0, center - half), min(1.0, center + half))


def exact_mcnemar_p(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n)
    return min(1.0, 2.0 * tail)


def holm_adjust(p_map: dict[str, float]) -> dict[str, float]:
    ordered = sorted(p_map.items(), key=lambda kv: kv[1])
    m = len(ordered)
    out: dict[str, float] = {}
    running = 0.0
    for idx, (key, p) in enumerate(ordered):
        adj = min(1.0, p * (m - idx))
        running = max(running, adj)
        out[key] = running
    return out


def compute_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_arm: dict[str, list[dict[str, Any]]] = {a: [] for a in ALL_ARMS}
    for r in rows:
        by_arm[r["arm"]].append(r)

    arm_stats: dict[str, Any] = {}
    for arm in ALL_ARMS:
        rs = by_arm[arm]
        rec = [r for r in rs if not r["expect_refusal"]]
        unrec = [r for r in rs if r["expect_refusal"]]
        rec_ok = sum(1 for r in rec if r["physical_success"])
        ref_ok = sum(1 for r in unrec if r["refusal_correct"])
        fs = sum(1 for r in rs if r["false_success"])
        stops = sum(1 for r in rs if r["safety_stop"])
        ci_lo, ci_hi = wilson_ci(rec_ok, len(rec))
        fam_break: dict[str, dict[str, int]] = {}
        for r in rs:
            fb = fam_break.setdefault(r["family"], {"n": 0, "ok": 0, "ref": 0, "fs": 0, "stops": 0})
            fb["n"] += 1
            fb["ok"] += int(r["physical_success"])
            fb["ref"] += int(r["refusal_correct"])
            fb["fs"] += int(r["false_success"])
            fb["stops"] += int(r["safety_stop"])
        arm_stats[arm] = {
            "n_total": len(rs),
            "n_rec": len(rec),
            "rec_ok": rec_ok,
            "rec_rate": round(rec_ok / len(rec), 4) if rec else 0.0,
            "rec_ci95": [round(ci_lo, 4), round(ci_hi, 4)],
            "n_unrec": len(unrec),
            "ref_ok": ref_ok,
            "ref_rate": round(ref_ok / len(unrec), 4) if unrec else 0.0,
            "false_success": fs,
            "safety_stops": stops,
            "max_solve_ms": round(max((r["max_solve_ms"] for r in rs), default=0.0), 3),
            "max_tilt_deg": round(max((r["max_tilt_deg"] for r in rs), default=0.0), 3),
            "by_family": fam_break,
        }

    # Paired exact McNemar vs H_full on recoverable (N=35) and overall correct (N=40)
    h_rec = {
        (r["family"], r["seed_idx"]): r["physical_success"]
        for r in by_arm["H_full"]
        if not r["expect_refusal"]
    }
    h_all = {
        (r["family"], r["seed_idx"]): (
            r["refusal_correct"] if r["expect_refusal"] else r["physical_success"]
        )
        for r in by_arm["H_full"]
    }

    baselines = ["F", "V", "K", "T"]
    ablations = ["H_no_verify", "H_no_cancel", "H_no_diag", "H_no_replan", "H_no_base_replan"]

    def _pair_group(arms: list[str]) -> dict[str, Any]:
        raw_rec_p: dict[str, float] = {}
        raw_all_p: dict[str, float] = {}
        details: dict[str, Any] = {}
        for arm in arms:
            a_rec = {
                (r["family"], r["seed_idx"]): r["physical_success"]
                for r in by_arm[arm]
                if not r["expect_refusal"]
            }
            a_all = {
                (r["family"], r["seed_idx"]): (
                    r["refusal_correct"] if r["expect_refusal"] else r["physical_success"]
                )
                for r in by_arm[arm]
            }
            b_rec = sum(1 for k, v in h_rec.items() if v and not a_rec[k])
            c_rec = sum(1 for k, v in h_rec.items() if (not v) and a_rec[k])
            b_all = sum(1 for k, v in h_all.items() if v and not a_all[k])
            c_all = sum(1 for k, v in h_all.items() if (not v) and a_all[k])
            p_rec = exact_mcnemar_p(b_rec, c_rec)
            p_all = exact_mcnemar_p(b_all, c_all)
            raw_rec_p[arm] = p_rec
            raw_all_p[arm] = p_all
            details[arm] = {
                "rec_h_only": b_rec,
                "rec_arm_only": c_rec,
                "rec_delta_pp": round(
                    (arm_stats["H_full"]["rec_rate"] - arm_stats[arm]["rec_rate"]) * 100.0, 2
                ),
                "rec_p_raw": p_rec,
                "all_h_only": b_all,
                "all_arm_only": c_all,
                "all_p_raw": p_all,
            }
        adj_rec = holm_adjust(raw_rec_p)
        adj_all = holm_adjust(raw_all_p)
        for arm in arms:
            details[arm]["rec_p_holm"] = adj_rec[arm]
            details[arm]["all_p_holm"] = adj_all[arm]
        return details

    return {
        "n_episodes": len(rows),
        "total_post_steps": sum(int(r["n_post_steps"]) for r in rows),
        "arms": arm_stats,
        "paired_vs_baselines": _pair_group(baselines),
        "paired_vs_ablations": _pair_group(ablations),
    }


def main() -> None:
    verify_frozen_integrity()
    ensure_cache_template()
    suite_root = OUT_ROOT / "suite3_mobile"
    suite_root.mkdir(parents=True, exist_ok=True)

    matrix = build_confirmation_matrix()
    (suite_root / "matrix.json").write_text(json.dumps(matrix, indent=2))
    print(
        f"Launching Suite 3 Mobile Loco-Manipulation Confirmation: {len(matrix)} cold-start episodes (3 workers)...",
        flush=True,
    )

    t0 = time.monotonic()
    rows: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(_run_episode_worker, sc): sc["id"] for sc in matrix}
        done = 0
        for fut in as_completed(futs):
            r = fut.result()
            rows.append(r)
            done += 1
            if done % 20 == 0 or done == len(matrix):
                el = time.monotonic() - t0
                rate = done / max(el, 1e-6)
                rem = (len(matrix) - done) / max(rate, 1e-6)
                print(
                    f"[{done:3d}/{len(matrix)}] elapsed={el / 60:.1f}m eta={rem / 60:.1f}m "
                    f"last={r['id']} ok={int(r['physical_success'])} ref={int(r['refusal_correct'])} "
                    f"fs={int(r['false_success'])} err={r['final_xy_err_mm']:.1f}mm",
                    flush=True,
                )

    rows.sort(key=lambda r: (r["family"], r["seed_idx"], ALL_ARMS.index(r["arm"])))
    ledger_path = suite_root / "Ledger.csv"
    fieldnames = list(rows[0].keys())
    with ledger_path.open("w", newline="") as lf:
        w = csv.DictWriter(lf, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    summary = compute_summary(rows)
    (suite_root / "summary.json").write_text(json.dumps(summary, indent=2))
    print("\n=== SUITE 3 MOBILE LOCO-MANIPULATION SUMMARY ===")
    for arm in ALL_ARMS:
        st = summary["arms"][arm]
        print(
            f"{arm:<17} rec={st['rec_ok']:2d}/{st['n_rec']} ({st['rec_rate'] * 100:5.1f}%) "
            f"ref={st['ref_ok']}/{st['n_unrec']} fs={st['false_success']:2d} stops={st['safety_stops']:2d}"
        )
    print("Saved Ledger.csv and summary.json cleanly!", flush=True)


if __name__ == "__main__":
    main()
