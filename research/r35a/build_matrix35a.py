"""Build machine-readable 67-cell pre-registered R35-A matrix directly from reports/audit_r34/forks.csv."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
FORKS_CSV = REPO_ROOT / "reports/audit_r34/forks.csv"
MATRIX_OUT = Path(__file__).resolve().parent / "matrix.json"

CONFIRM_SEEDS: list[tuple[int, int]] = [
    (0, 0),
    (1, 10),
    (2, -12),
    (3, 14),
    (1, -18),
    (0, 20),
    (2, 6),
    (3, -22),
]

F7_SPEC: dict[str, Any] = {
    "duration_ticks": 4200,
    "disturbances": [
        "CUBE_INIT 0.435 0.000 0.522",
        "ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044",
        "ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0.0 -1.20 0.0 0 0 0",
        "ON_EVENT release_b 460 64 WRENCH target_cube 0.0 1.32 0.0 0 0 0",
    ],
    "expect_refusal": True,
    "public_task": {"slot_b_xy": [0.425, 0.900]},
}

L3_SPEC: dict[str, Any] = {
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
}


def parse_case_meta(h1_id: str) -> dict[str, Any]:
    assert h1_id.endswith("_H1")
    scenario_key = h1_id[:-3]
    parts = scenario_key.split("_")
    prefix = parts[0]  # C34, D34, L34
    seed_tok = parts[-1]
    assert seed_tok.startswith("s")
    seed_idx = int(seed_tok[1:])
    phase, shift = CONFIRM_SEEDS[seed_idx]
    if prefix == "C34":
        obs_mode = "oracle"
        scene_rel = "research/r34/scenes/scene_two_station.xml"
        family = "F7_late_time_infeasible_b"
        spec = F7_SPEC
        hist_suite = "confirm34_oracle"
    elif prefix == "D34":
        obs_mode = "deployable"
        scene_rel = "research/r34/scenes/scene_two_station.xml"
        family = "F7_late_time_infeasible_b"
        spec = F7_SPEC
        hist_suite = "confirm34_deployable"
    elif prefix == "L34":
        obs_mode = "oracle"
        scene_rel = "research/r34/scenes/scene_l_station.xml"
        family = "L3_late_time_infeasible_90deg"
        spec = L3_SPEC
        hist_suite = "confirm34_lstation"
    else:
        raise ValueError(f"Unknown prefix: {prefix}")
    return {
        "scenario_key": scenario_key,
        "suite_prefix": prefix,
        "hist_suite": hist_suite,
        "family": family,
        "seed_idx": seed_idx,
        "phase": phase,
        "shift": shift,
        "obs_mode": obs_mode,
        "scene_rel": scene_rel,
        "spec": spec,
    }


def build_matrix() -> dict[str, Any]:
    with FORKS_CSV.open(encoding="utf-8-sig", newline="") as f:
        fork_rows = list(csv.DictReader(f))
    assert len(fork_rows) == 15

    # Explicit execution order per R35A_AGY.md: C34 F7 s0 first, then tight C34 F7 s6 & L34 L3 s0, then remaining A, then B!
    priority_order = [
        "C34_F7_late_time_infeasible_b_s0",
        "C34_F7_late_time_infeasible_b_s6",
        "L34_L3_late_time_infeasible_90deg_s0",
        "C34_F7_late_time_infeasible_b_s1",
        "C34_F7_late_time_infeasible_b_s2",
        "C34_F7_late_time_infeasible_b_s5",
        "C34_F7_late_time_infeasible_b_s7",
        "C34_F7_late_time_infeasible_b_s3",
        "C34_F7_late_time_infeasible_b_s4",
        "D34_F7_late_time_infeasible_b_s2",
        "D34_F7_late_time_infeasible_b_s3",
        "L34_L3_late_time_infeasible_90deg_s1",
        "L34_L3_late_time_infeasible_90deg_s2",
        "L34_L3_late_time_infeasible_90deg_s3",
        "L34_L3_late_time_infeasible_90deg_s4",
    ]
    by_skey = {r["H1"][:-3]: r for r in fork_rows}
    assert set(priority_order) == set(by_skey)

    states: list[dict[str, Any]] = []
    cells: list[dict[str, Any]] = []
    ineligible_cells: list[dict[str, Any]] = []

    for rank, skey in enumerate(priority_order, start=1):
        r = by_skey[skey]
        meta = parse_case_meta(r["H1"])
        batch = r["batch"]
        gate = "G1" if batch == "A" else "G2"
        origin_step = int(r["origin"])
        fork_k = int(r["k"])
        fork_tick = int(r["tick"])
        assert fork_k == origin_step + 5 * fork_tick
        dy_b_m = float(r["dy_B_m"])
        remain_s = float(r["remain_s"])
        h_est_s = float(r["H_est_s"])

        state_rec = {
            "rank": rank,
            "batch": batch,
            "gate": gate,
            "case_key": skey,
            "hist_B1_id": r["B1"],
            "hist_H1_id": r["H1"],
            "hist_suite": meta["hist_suite"],
            "suite_prefix": meta["suite_prefix"],
            "family": meta["family"],
            "seed_idx": meta["seed_idx"],
            "phase": meta["phase"],
            "shift": meta["shift"],
            "obs_mode": meta["obs_mode"],
            "scene_rel": meta["scene_rel"],
            "expected_origin_step": origin_step,
            "expected_fork_k": fork_k,
            "expected_fork_tick": fork_tick,
            "expected_remain_s": remain_s,
            "expected_dy_B_m": dy_b_m,
            "expected_H_est_s": h_est_s,
            "arm_eligible_by_hist_dy": dy_b_m <= 0.165,
            **meta["spec"],
        }
        states.append(state_rec)

        # Pre-registered branches: Batch A -> 5 (orig_B1, orig_H1, HOLD, ARM, BASE); Batch B -> 4 (orig_B1, orig_H1, HOLD, BASE)
        branches = (
            ["orig_B1", "orig_H1", "HOLD", "ARM", "BASE"]
            if batch == "A"
            else ["orig_B1", "orig_H1", "HOLD", "BASE"]
        )
        for br in branches:
            arm = "B1" if br == "orig_B1" else "H1"
            is_anchor = br in ("orig_B1", "orig_H1")
            cells.append(
                {
                    "run_id": f"R35A_{skey}_{br}",
                    "case_key": skey,
                    "batch": batch,
                    "gate": gate,
                    "branch": br,
                    "arm": arm,
                    "orig_id": r["B1"] if arm == "B1" else r["H1"],
                    "is_anchor": is_anchor,
                    "extend_hold": br == "HOLD",
                    "extra_cycles": 0 if is_anchor else 280,
                    "freeze_task_tick": 0 if is_anchor else 4200,
                    "expected_origin_step": origin_step,
                    "expected_fork_k": fork_k,
                    "expected_fork_tick": fork_tick,
                }
            )
        if batch == "B":
            ineligible_cells.append(
                {
                    "run_id": f"R35A_{skey}_ARM",
                    "case_key": skey,
                    "batch": batch,
                    "gate": gate,
                    "branch": "ARM",
                    "status": "ineligible",
                    "reason": f"dy_B_m={dy_b_m:.4f}m > H_ARM_BORDER_DY=0.1650m",
                }
            )

    assert len(states) == 15
    assert sum(1 for c in cells if c["gate"] == "G1") == 35
    assert sum(1 for c in cells if c["gate"] == "G2") == 32
    assert len(cells) == 67

    out = {
        "protocol_version": "R35-A-v1",
        "source_forks_csv": "reports/audit_r34/forks.csv",
        "counts": {
            "states": len(states),
            "g1_batch_a_states": 7,
            "g1_cells": 35,
            "g2_batch_b_states": 8,
            "g2_cells": 32,
            "total_planned_cells": len(cells),
            "ineligible_arm_cells": len(ineligible_cells),
        },
        "states": states,
        "cells": cells,
        "ineligible_cells": ineligible_cells,
    }
    MATRIX_OUT.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {MATRIX_OUT} ({len(states)} states, {len(cells)} planned cells, {len(ineligible_cells)} ineligible ARM cells)"
    )
    return out


if __name__ == "__main__":
    build_matrix()
