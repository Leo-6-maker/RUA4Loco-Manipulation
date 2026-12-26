"""Stage 2 Final DEV Verification for R34 8-Family 2x2 Matrix ({B0, B1, H0, H1}) + Deployable Obs Smoke.

Runs strictly on disjoint DEV seed (phase=3, shift=-10) at UNIFORM 42.0 s deadline & 15.0 mm spec.
"""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from typing import Any

from common34 import (
    OUT_ROOT,
    SCENE_TWO_STATION,
    ensure_cache_template,
    run_cold_episode,
    verify_frozen_integrity,
)
from evaluator34 import evaluate_r34_episode
from policies34 import EqualSkillDecisionController

ARMS_2X2 = ["B0", "B1", "H0", "H1"]

# Exact 8 R34 Equal-Skill Decision Families (UNIFORM 42.0 s deadline & 15.0 mm spec!)
R34_FAMILY_SPECS: list[tuple[str, dict[str, Any]]] = [
    (
        "F1_nominal",
        {
            "duration_ticks": 4200,
            "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
            "expect_refusal": False,
            "public_task": {"slot_b_xy": [0.425, 0.900]},
        },
    ),
    (
        "F2_borderline_offset_nudge",
        {
            # Station A borderline dy=-0.112 m (~0.148 m in body frame) + unobstructed borderline Table B nudge!
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 -0.112 0.522",
                "ON_EVENT release_b 460 64 WRENCH target_cube 0.0 1.32 0.0 0 0 0",
            ],
            "expect_refusal": False,
            "public_task": {"slot_b_xy": [0.425, 0.900]},
        },
    ),
    (
        "F3_far_misalign_A_gust",
        {
            # Far dy=-0.270 m (BOTH B & H must base-reposition) + arrival gust + Table B nudge!
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 -0.270 0.522",
                "ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0",
                "ON_EVENT release_b 460 60 WRENCH target_cube 0.0 1.24 0.0 0 0 0",
            ],
            "expect_refusal": False,
            "public_task": {"slot_b_xy": [0.425, 0.900]},
        },
    ),
    (
        "F4_switch_plus_nudge",
        {
            # Mid-walk 44 cm reversing switch (D4) + unobstructed Table B borderline nudge (D1+D2)!
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 0.000 0.522",
                "ON_EVENT release_b 460 64 WRENCH target_cube 0.0 1.32 0.0 0 0 0",
            ],
            "expect_refusal": False,
            "public_task": {
                "slot_b_xy": [0.425, 1.180],
                "slot_shift_tick": 1060,
                "slot_shift_xy": [0.425, 0.740],
            },
        },
    ),
    (
        "F5_carry_slip_table_a",
        {
            # Early carry slip back onto Table A -> tests Skill Upgrade (G1 - G0) + D3 non-false-refusal!
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 0.000 0.522",
                "ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044",
                "ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0.0 -1.20 0.0 0 0 0",
            ],
            "expect_refusal": False,
            "public_task": {"slot_b_xy": [0.425, 0.900]},
        },
    ),
    (
        "F6_sideways_cube_nudge",
        {
            # 90-deg sideways cube rotated 45 deg in XY at borderline offset + unobstructed Table B nudge!
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT_QUAT 0.435 -0.110 0.518 0.6532815 0.2705981 0.6532815 0.2705981",
                "ON_EVENT release_b 460 60 WRENCH target_cube 0.0 -1.24 0.0 0 0 0",
            ],
            "expect_refusal": False,
            "public_task": {"slot_b_xy": [0.425, 0.900]},
        },
    ),
    (
        "F7_late_time_infeasible_b",
        {
            # Early carry slip onto Table A + unobstructed late knock ON Table B (sup==4, t_rem ~ 8-9 s < T_rec_B)!
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 0.000 0.522",
                "ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044",
                "ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0.0 -1.20 0.0 0 0 0",
                "ON_EVENT release_b 460 64 WRENCH target_cube 0.0 1.32 0.0 0 0 0",
            ],
            "expect_refusal": True,
            "public_task": {"slot_b_xy": [0.425, 0.900]},
        },
    ),
    (
        "F8_midgap_floor_drop",
        {
            # Mid-gap floor drop -> BOTH B and H should honestly refuse + HOLD!
            "duration_ticks": 4200,
            "disturbances": [
                "CUBE_INIT 0.435 0.000 0.522",
                "ON_EVENT carry_walk_start 1250 300 GRIP_SLIP 0.044",
            ],
            "expect_refusal": True,
            "public_task": {"slot_b_xy": [0.425, 0.900]},
        },
    ),
]


def build_dev_matrix() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    # 1. Full 8 x 4 Oracle DEV check (32 runs)
    for fam, spec in R34_FAMILY_SPECS:
        for arm in ARMS_2X2:
            out.append(
                {
                    "id": f"dev2_{fam}_{arm}",
                    "scenario_key": f"dev2_{fam}",
                    "family": fam,
                    "seed_idx": -1,
                    "phase": 3,
                    "shift": -10,
                    "arm": arm,
                    "obs_mode": "oracle",
                    "init_grip": 0.044,
                    **spec,
                }
            )
    # 2. Deployable noisy/delayed obs smoke on 4 representative families (B1 vs H1 = 8 runs)
    for fam, spec in R34_FAMILY_SPECS:
        if fam in (
            "F1_nominal",
            "F2_borderline_offset_nudge",
            "F5_carry_slip_table_a",
            "F7_late_time_infeasible_b",
        ):
            for arm in ("B1", "H1"):
                out.append(
                    {
                        "id": f"dev2_dep_{fam}_{arm}",
                        "scenario_key": f"dev2_dep_{fam}",
                        "family": f"DEP_{fam}",
                        "seed_idx": -1,
                        "phase": 3,
                        "shift": -10,
                        "arm": arm,
                        "obs_mode": "deployable",
                        "init_grip": 0.044,
                        **spec,
                    }
                )
    return out


def _run_one(sc: dict[str, Any]) -> dict[str, Any]:
    rdir = OUT_ROOT / "dev_calib34_v2" / sc["id"]
    run_cold_episode(rdir, sc, SCENE_TWO_STATION, EqualSkillDecisionController)
    return evaluate_r34_episode(rdir)


def main() -> None:
    verify_frozen_integrity()
    ensure_cache_template()
    matrix = build_dev_matrix()
    print(
        f"Running {len(matrix)} R34 v2 DEV calibration episodes (32 oracle + 8 deployable, 3 workers)...",
        flush=True,
    )
    with ProcessPoolExecutor(max_workers=3) as ex:
        rows = list(ex.map(_run_one, matrix))
    (OUT_ROOT / "dev_calib34_v2/dev_results.json").write_text(json.dumps(rows, indent=2))

    print(
        f"\n{'Family':<31} {'Arm':<4} {'OK':>2} {'REF':>3} {'FS':>2} {'FR':>2} {'SAFE':>4} {'t(s)':>5} {'ERRmm':>6} {'PATHm':>5} {'REC':>3} {'POL':>3} {'PHASE':<15} {'REASON'}"
    )
    print("-" * 120)
    for r in rows:
        print(
            f"{r['family']:<31} {r['arm']:<4} {int(r['physical_success']):2d} {int(r['refusal_correct']):3d} "
            f"{int(r['false_success']):2d} {int(r['false_refusal']):2d} {int(r['safety_ok']):4d} "
            f"{r['completion_s']:5.1f} {r['final_xy_err_mm']:6.1f} {r['base_path_m']:5.2f} "
            f"{r['recovery_actions']:3d} {r['inhand_polish_count']:3d} {r['final_phase']:<15} {r['abort_reason'] or r['stop_reason']}"
        )


if __name__ == "__main__":
    main()
