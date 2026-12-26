"""Dev calibration of all 8 Suite 3 Mobile Loco-Manipulation families on disjoint DEV seed (phase=3, shift=-10).

NEVER uses confirmation seeds! Tests H_full + critical ablations + F/K across all 8 families
to verify 100% nominal fairness and crisp single-factor ablation separation before locking PROTOCOL33.md.
"""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from typing import Any

from common33 import (
    OUT_ROOT,
    SCENE_TWO_STATION,
    ensure_cache_template,
    run_cold_episode,
    verify_frozen_integrity,
)
from evaluator33 import evaluate_mobile_episode
from harness_mobile33 import GRIP_OPEN, MobileHarnessController


def make_dev_scenarios() -> list[dict[str, Any]]:
    """8 mobile loco-manipulation families on disjoint DEV seed (phase=3, shift=-10)."""
    base = {"phase": 3, "shift": -10, "init_grip": GRIP_OPEN, "seed_idx": -1}
    fams: list[tuple[str, dict[str, Any], list[str]]] = [
        (
            "M_nominal",
            {
                "duration_ticks": 3000,
                "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
                "expect_refusal": False,
                "public_task": {"slot_b_xy": [0.425, 0.900], "nominal_grasp_xy": [0.435, 0.000]},
            },
            ["F", "K", "T", "H_full", "H_no_base_replan"],
        ),
        (
            "M_base_misalign_A",
            {
                "duration_ticks": 4200,
                "disturbances": ["CUBE_INIT 0.435 -0.270 0.522"],
                "expect_refusal": False,
                "public_task": {"slot_b_xy": [0.425, 0.900], "nominal_grasp_xy": [0.435, -0.270]},
            },
            ["F", "K", "H_full", "H_no_base_replan", "H_no_replan"],
        ),
        (
            "M_base_misalign_B",
            {
                "duration_ticks": 4200,
                "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 1.170],
                    "nominal_dock_b_xy": [0.015, 0.900],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
            ["F", "K", "H_full", "H_no_base_replan"],
        ),
        (
            "M_gait_settle_race",
            {
                "duration_ticks": 3400,
                "disturbances": [
                    "CUBE_INIT 0.435 0.000 0.522",
                    "ON_EVENT walk_stop_b 0 420 STALE",
                    "ON_EVENT walk_stop_b 20 80 WRENCH base_link 0.0 -35.0 0.0 0 0 0",
                ],
                "expect_refusal": False,
                "public_task": {"slot_b_xy": [0.425, 0.900], "nominal_grasp_xy": [0.435, 0.000]},
            },
            ["F", "K", "H_full", "H_no_diag", "H_no_base_replan"],
        ),
        (
            "M_carry_slip_table",
            {
                "duration_ticks": 4600,
                "disturbances": [
                    "CUBE_INIT 0.450 0.000 0.522",
                    "ON_EVENT carry_walk_start 0 260 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 220 45 WRENCH target_cube 0.0 0.55 0.0 0 0 0",
                ],
                "expect_refusal": False,
                "public_task": {"slot_b_xy": [0.425, 0.900], "nominal_grasp_xy": [0.450, 0.000]},
            },
            ["F", "K", "H_full", "H_no_verify", "H_no_cancel", "H_no_diag", "H_no_replan"],
        ),
        (
            "M_slot_switch_midwalk",
            {
                "duration_ticks": 3400,
                "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
                "expect_refusal": False,
                "public_task": {
                    "slot_b_xy": [0.425, 0.770],
                    "nominal_dock_b_xy": [0.015, 0.770],
                    "slot_shift_tick": 920,
                    "slot_shift_xy": [0.425, 1.150],
                    "nominal_grasp_xy": [0.435, 0.000],
                },
            },
            ["F", "H_full", "H_no_cancel", "H_no_replan", "H_no_base_replan"],
        ),
        (
            "M_post_release_nudge",
            {
                "duration_ticks": 4200,
                "disturbances": [
                    "CUBE_INIT 0.435 0.000 0.522",
                    "ON_EVENT release_b 60 65 WRENCH target_cube 0.0 0.72 0.0 0 0 0",
                ],
                "expect_refusal": False,
                "public_task": {"slot_b_xy": [0.425, 0.900], "nominal_grasp_xy": [0.435, 0.000]},
            },
            ["F", "V", "K", "T", "H_full", "H_no_verify", "H_no_diag", "H_no_replan"],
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
                "public_task": {"slot_b_xy": [0.425, 0.900], "nominal_grasp_xy": [0.435, 0.000]},
            },
            ["F", "V", "K", "H_full", "H_no_verify", "H_no_diag", "H_no_cancel"],
        ),
    ]
    out: list[dict[str, Any]] = []
    for fam, spec, arms in fams:
        for arm in arms:
            sc = dict(base, **spec, family=fam, arm=arm, id=f"dev_{fam}_{arm}")
            out.append(sc)
    return out


def _run_one(sc: dict[str, Any]) -> dict[str, Any]:
    run_dir = OUT_ROOT / "dev_calib" / sc["id"]
    run_cold_episode(run_dir, sc, SCENE_TWO_STATION, MobileHarnessController)
    return evaluate_mobile_episode(run_dir)


def main() -> None:
    verify_frozen_integrity()
    ensure_cache_template()
    scenarios = make_dev_scenarios()
    print(f"Running {len(scenarios)} dev calibration episodes with 3 workers...")
    with ProcessPoolExecutor(max_workers=3) as ex:
        rows = list(ex.map(_run_one, scenarios))

    out_path = OUT_ROOT / "dev_calib" / "dev_results.json"
    out_path.write_text(json.dumps(rows, indent=2))
    print(
        f"\n{'Family':<26} {'Arm':<17} {'OK':<4} {'REF':<4} {'FS':<4} {'SAFE':<5} {'ERRmm':>7} {'SUP':>3} {'PHASE':<18} {'STOP'}"
    )
    print("-" * 108)
    for r in rows:
        print(
            f"{r['family']:<26} {r['arm']:<17} {int(r['physical_success']):<4} "
            f"{int(r['refusal_correct']):<4} {int(r['false_success']):<4} {int(r['safety_ok']):<5} "
            f"{r['final_xy_err_mm']:7.1f} {r['final_obj_sup']:3d} {r['final_phase']:<18} {r['stop_reason']}"
        )


if __name__ == "__main__":
    main()
