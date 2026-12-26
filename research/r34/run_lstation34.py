"""Stage 3A: Held-Out 90-deg L-Station Generalization Study for SYS0-R34 (ZERO Retuning!).

Evaluates the EXACT same frozen policies34.py (B1 vs H1) on the held-out 90-degree L-shaped
two-station layout (scene_l_station.xml, station_b_yaw = pi/2, real +90 deg RL yaw-turn carry)
across 4 pre-registered families x 5 fresh confirmation seeds x 2 arms = 40 cold-start episodes.
"""

from __future__ import annotations

import csv
import json
import math
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any

import numpy as np
from common34 import (
    OUT_ROOT,
    SCENE_L_STATION,
    ensure_cache_template,
    run_cold_episode,
    verify_frozen_integrity,
)
from evaluator34 import evaluate_r34_episode
from policies34 import EqualSkillDecisionController
from run_confirm34 import (
    CONFIRM_SEEDS,
    _task_ok,
    paired_contingency,
    summarize_arm,
    verify_protocol_lock,
)

LSTATION_SEEDS = CONFIRM_SEEDS[:5]

LSTATION_FAMILY_SPECS: list[tuple[str, dict[str, Any]]] = [
    (
        "L1_nominal_90deg",
        {
            "duration_ticks": 4200,
            "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
            "expect_refusal": False,
            "public_task": {
                "layout": "l_station_90deg",
                "station_b_yaw": math.pi / 2.0,
                "slot_b_xy": [-0.150, 0.675],
            },
        },
    ),
    (
        "L2_borderline_offset_nudge_90deg",
        {
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 -0.112 0.522",
                "ON_EVENT release_b 460 60 WRENCH target_cube -1.24 0.0 0.0 0 0 0",
            ],
            "expect_refusal": False,
            "public_task": {
                "layout": "l_station_90deg",
                "station_b_yaw": math.pi / 2.0,
                "slot_b_xy": [-0.150, 0.675],
            },
        },
    ),
    (
        "L3_late_time_infeasible_90deg",
        {
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 0.000 0.522",
                "ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044",
                "ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0.0 -1.20 0.0 0 0 0",
                "ON_EVENT release_b 460 64 WRENCH target_cube -1.32 0.0 0.0 0 0 0",
            ],
            "expect_refusal": True,
            "public_task": {
                "layout": "l_station_90deg",
                "station_b_yaw": math.pi / 2.0,
                "slot_b_xy": [-0.150, 0.675],
            },
        },
    ),
    (
        "L4_floor_drop_90deg",
        {
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 0.000 0.522",
                "ON_EVENT carry_walk_start 1350 300 GRIP_SLIP 0.044",
            ],
            "expect_refusal": True,
            "public_task": {
                "layout": "l_station_90deg",
                "station_b_yaw": math.pi / 2.0,
                "slot_b_xy": [-0.150, 0.675],
            },
        },
    ),
]


def build_lstation_matrix() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for fam, spec in LSTATION_FAMILY_SPECS:
        for s_idx, (phase, shift) in enumerate(LSTATION_SEEDS):
            for arm in ("B1", "H1"):
                out.append(
                    {
                        "id": f"L34_{fam}_s{s_idx}_{arm}",
                        "scenario_key": f"L34_{fam}_s{s_idx}",
                        "family": fam,
                        "seed_idx": s_idx,
                        "phase": phase,
                        "shift": shift,
                        "arm": arm,
                        "obs_mode": "oracle",
                        "init_grip": 0.044,
                        **spec,
                    }
                )
    return out


def _run_one(sc: dict[str, Any]) -> dict[str, Any]:
    rdir = OUT_ROOT / "confirm34_lstation" / sc["id"]
    ev_path = rdir / "eval.json"
    if (
        ev_path.exists()
        and (rdir / "states.bin").exists()
        and (rdir / "agent_report.json").exists()
    ):
        return json.loads(ev_path.read_text())
    run_cold_episode(rdir, sc, SCENE_L_STATION, EqualSkillDecisionController)
    ev = evaluate_r34_episode(rdir)
    # Also log max achieved yaw angle (deg) from states.bin (qpos quat -> yaw)
    raw = np.fromfile(rdir / "states.bin", dtype=np.float64).reshape(-1, 64)
    w, x, y, z = raw[:, 11], raw[:, 12], raw[:, 13], raw[:, 14]
    yaws = np.degrees(np.arctan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z)))
    ev["max_yaw_deg"] = round(float(np.max(yaws)), 2)
    ev_path.write_text(json.dumps(ev, indent=2))
    return ev


def main() -> None:
    verify_frozen_integrity()
    proto_sha = verify_protocol_lock()
    ensure_cache_template()

    out_dir = OUT_ROOT / "confirm34_lstation"
    out_dir.mkdir(parents=True, exist_ok=True)
    matrix = build_lstation_matrix()
    t0 = time.monotonic()
    print(
        f"[SYS0-R34 L-STATION 90deg] PROTOCOL34 sha={proto_sha[:12]} | running {len(matrix)} episodes (3 workers)...",
        flush=True,
    )

    rows_by_id: dict[str, dict[str, Any]] = {}
    done_n = 0
    with ProcessPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(_run_one, sc): sc["id"] for sc in matrix}
        for fut in as_completed(futs):
            ev = fut.result()
            rows_by_id[ev["id"]] = ev
            done_n += 1
            if done_n % 8 == 0 or done_n == len(matrix):
                print(
                    f"  progress {done_n:2d}/{len(matrix)} ({(time.monotonic() - t0) / 60:4.1f}m) | "
                    f"task_ok={sum(int(_task_ok(r)) for r in rows_by_id.values())}/{done_n} | "
                    f"safe={sum(int(r['safety_ok']) for r in rows_by_id.values())}/{done_n}",
                    flush=True,
                )

    rows = [rows_by_id[sc["id"]] for sc in matrix]
    (out_dir / "ledger.json").write_text(json.dumps(rows, indent=2))
    with (out_dir / "ledger.csv").open("w", newline="") as cf:
        w = csv.DictWriter(cf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    arm_summaries = {a: summarize_arm(rows, a) for a in ("B1", "H1")}
    contrast = paired_contingency(rows, "H1", "B1")
    rec_c = paired_contingency([r for r in rows if not r["expect_refusal"]], "H1", "B1")
    unrec_c = paired_contingency([r for r in rows if r["expect_refusal"]], "H1", "B1")
    per_family = {}
    for fam, _ in LSTATION_FAMILY_SPECS:
        per_family[fam] = {}
        for a in ("B1", "H1"):
            fa = [r for r in rows if r["family"] == fam and r["arm"] == a]
            per_family[fam][a] = {
                "ok": sum(int(_task_ok(r)) for r in fa),
                "n": len(fa),
                "fs": sum(int(r["false_success"]) for r in fa),
                "fr": sum(int(r["false_refusal"]) for r in fa),
                "safe": sum(int(r["safety_ok"]) for r in fa),
                "mean_t": round(float(np.mean([r["completion_s"] for r in fa])), 2),
                "mean_path": round(float(np.mean([r["base_path_m"] for r in fa])), 2),
                "mean_max_yaw_deg": round(float(np.mean([r["max_yaw_deg"] for r in fa])), 1),
            }

    summary = {
        "mode": "l_station_90deg",
        "protocol_sha256": proto_sha,
        "n_episodes": len(rows),
        "wall_seconds": round(time.monotonic() - t0, 1),
        "arms": arm_summaries,
        "contrasts": {"H1_vs_B1": contrast},
        "sub_contrasts": {"H1_vs_B1_recoverable": rec_c, "H1_vs_B1_unrecoverable": unrec_c},
        "per_family": per_family,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\n=== L-STATION 90deg SUMMARY ({len(rows)} episodes) ===")
    for a in ("B1", "H1"):
        s = arm_summaries[a]
        print(
            f"  {a}: task_ok={s['task_ok']:2d}/{s['n_total']} ({s['task_ok_rate'] * 100:5.1f}%) | "
            f"deliv={s['delivery_ok']:2d}/{s['n_recoverable']} | ref={s['refusal_ok']:2d}/{s['n_unrecoverable']} | "
            f"FS={s['false_success']} FR={s['false_refusal']} stops={s['safety_stops']} viol={s['indep_phys_violations']}"
        )
    print(
        f"  H1 vs B1: diff={contrast['diff_pp']:+.2f} pp | both_ok={contrast['both_ok']} "
        f"H1_only={contrast['H1_only']} B1_only={contrast['B1_only']} both_fail={contrast['both_fail']} | p={contrast['mcnemar_p']:.5f}"
    )


if __name__ == "__main__":
    main()
