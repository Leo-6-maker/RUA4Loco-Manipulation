"""Deterministic Generator for Frozen R35-A2 36-Candidate Pre-Registration Matrix & Lock Manifest.

Generates ONLY pre-registration specification files (ZERO physical simulations executed):
  - research/r35a/a2_candidates.json
  - research/r35a/a2_lock_manifest.json

Design:
  - 36 deterministic Parallel Two-Station Oracle candidates (6 round-robin rounds x 6 target cells):
      T1_in  [10.8, 12.0) s, in_domain
      T1_out [10.8, 12.0) s, out_of_domain
      T2_in  [12.0, 14.0) s, in_domain
      T2_out [12.0, 14.0) s, out_of_domain
      T3_in  [14.0, 15.5) s, in_domain
      T3_out [14.0, 15.5) s, out_of_domain
  - Uses ONLY native frozen testbed34 / plant35a disturbance primitives and frozen H1 D4 slot_shift.
  - All (phase, shift) seeds are fresh and strictly disjoint from DEV (3, -10) and G2's 15 states.
  - Every Table-B nudge is directed inward toward Table-B center (y in [0.66, 1.28]) to prevent
    spurious off-table falls while spanning in_domain (|dy| <= 165 mm) and out_of_domain (|dy| > 165 mm).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
SCENE_REL = "research/r34/scenes/scene_two_station.xml"
DEV_SEED = (3, -10)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _inward_sign(final_slot_y: float) -> float:
    """Push cube toward Table B interior (y in [0.66, 1.28], center ~0.97)."""
    return 1.0 if final_slot_y <= 0.96 else -1.0


def build_a2_candidates() -> dict[str, Any]:
    # 6 fresh seed sets (all valid: phase in 0..3, |shift| <= 24, strictly != DEV (3,-10))
    # Distinct per candidate across rounds 1..6 to diversify initial settle phase & timing jitter.
    fresh_seeds: list[tuple[int, int]] = [
        (0, -16),
        (1, 12),
        (2, -8),
        (3, 16),
        (0, 8),
        (1, -14),
        (2, 18),
        (3, -4),
        (0, -20),
        (1, 4),
        (2, -18),
        (3, 8),
        (0, 14),
        (1, -6),
        (2, 10),
        (3, -16),
        (0, -12),
        (1, 20),
        (2, -22),
        (3, 4),
        (0, 22),
        (1, -20),
        (2, 14),
        (3, -12),
        (0, -8),
        (1, 16),
        (2, -4),
        (3, 20),
        (0, 4),
        (1, -12),
        (2, 22),
        (3, -8),
        (0, -4),
        (1, 8),
        (2, -16),
        (3, 12),
    ]
    assert len(fresh_seeds) == 36
    assert DEV_SEED not in fresh_seeds

    # Six per-cell physical recipes (6 rounds per cell -> 36 candidates total), calibrated strictly
    # from existing R34 oracle timings (F3 ~16.0 s, F7 ~10.63 s) with ZERO new runs!
    cell_recipes: dict[str, list[dict[str, Any]]] = {
        "T1_in": [
            # R1-R3: Early carry slip + milder Table-A wrench + shorter Table-B slot (y=0.78..0.84) -> ~11.0-11.8s
            {
                "mechanism": "carry_slip_mild_short_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.780]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 230 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 230 40 WRENCH target_cube 0.0 -0.85 0.0 0 0 0",
                ],
                "b_nudge": (460, 60, 1.24),
            },
            {
                "mechanism": "carry_slip_mild_short_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.800]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 220 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 220 40 WRENCH target_cube 0.0 -0.95 0.0 0 0 0",
                ],
                "b_nudge": (460, 62, 1.26),
            },
            {
                "mechanism": "carry_slip_mild_short_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.820]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 210 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 210 38 WRENCH target_cube 0.0 -0.75 0.0 0 0 0",
                ],
                "b_nudge": (460, 60, 1.28),
            },
            # R4-R6: Far Table-A + late reversing D4 switch + arrival gust -> ~11.0-11.9s
            {
                "mechanism": "far_a_late_switch_gust",
                "cube_init": [0.435, -0.310, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.220],
                    "slot_shift_tick": 1760,
                    "slot_shift_xy": [0.425, 0.760],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 60, 1.24),
            },
            {
                "mechanism": "far_a_late_switch_gust",
                "cube_init": [0.435, -0.320, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.240],
                    "slot_shift_tick": 1820,
                    "slot_shift_xy": [0.425, 0.780],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 58, 1.26),
            },
            {
                "mechanism": "carry_slip_zero_wrench_far_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.960]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 210 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 210 35 WRENCH target_cube 0.0 -0.60 0.0 0 0 0",
                ],
                "b_nudge": (460, 60, 1.25),
            },
        ],
        "T1_out": [
            {
                "mechanism": "carry_slip_mild_short_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.780]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 230 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 230 40 WRENCH target_cube 0.0 -0.85 0.0 0 0 0",
                ],
                "b_nudge": (460, 72, 1.52),
            },
            {
                "mechanism": "carry_slip_mild_short_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.800]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 220 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 220 40 WRENCH target_cube 0.0 -0.95 0.0 0 0 0",
                ],
                "b_nudge": (460, 74, 1.54),
            },
            {
                "mechanism": "carry_slip_mild_short_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.820]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 210 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 210 38 WRENCH target_cube 0.0 -0.75 0.0 0 0 0",
                ],
                "b_nudge": (460, 72, 1.56),
            },
            {
                "mechanism": "far_a_late_switch_gust",
                "cube_init": [0.435, -0.310, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.220],
                    "slot_shift_tick": 1760,
                    "slot_shift_xy": [0.425, 0.760],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 72, 1.52),
            },
            {
                "mechanism": "far_a_late_switch_gust",
                "cube_init": [0.435, -0.320, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.240],
                    "slot_shift_tick": 1820,
                    "slot_shift_xy": [0.425, 0.780],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 74, 1.55),
            },
            {
                "mechanism": "carry_slip_zero_wrench_far_b",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.940]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 210 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 210 35 WRENCH target_cube 0.0 -0.60 0.0 0 0 0",
                ],
                "b_nudge": (460, 72, 1.54),
            },
        ],
        "T2_in": [
            # R1-R3: Far Table-A + mid-walk reversing D4 switch + gust -> ~12.4-13.8s
            {
                "mechanism": "far_a_mid_switch_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.180],
                    "slot_shift_tick": 1580,
                    "slot_shift_xy": [0.425, 0.860],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 60, 1.24),
            },
            {
                "mechanism": "far_a_mid_switch_gust",
                "cube_init": [0.435, -0.290, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.200],
                    "slot_shift_tick": 1640,
                    "slot_shift_xy": [0.425, 0.840],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 60, 1.26),
            },
            {
                "mechanism": "far_a_mid_switch_gust",
                "cube_init": [0.435, -0.280, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.200],
                    "slot_shift_tick": 1690,
                    "slot_shift_xy": [0.425, 0.820],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 58, 1.25),
            },
            # R4-R6: Clean vertical carry slip back into Table-A arm core (skips reposition_a -> saves ~2s over F7 -> ~12.2-13.5s)
            {
                "mechanism": "carry_slip_core_a_regrasp",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.860]},
                "pre_b_dists": ["ON_EVENT carry_walk_start 0 180 GRIP_SLIP 0.044"],
                "b_nudge": (460, 60, 1.24),
            },
            {
                "mechanism": "carry_slip_core_a_regrasp",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.820]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 175 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 175 25 WRENCH target_cube 0.0 -0.25 0.0 0 0 0",
                ],
                "b_nudge": (460, 60, 1.26),
            },
            {
                "mechanism": "carry_slip_core_a_regrasp",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.900]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 185 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 185 25 WRENCH target_cube 0.0 0.25 0.0 0 0 0",
                ],
                "b_nudge": (460, 60, 1.24),
            },
        ],
        "T2_out": [
            {
                "mechanism": "far_a_mid_switch_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.180],
                    "slot_shift_tick": 1580,
                    "slot_shift_xy": [0.425, 0.860],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 72, 1.52),
            },
            {
                "mechanism": "far_a_mid_switch_gust",
                "cube_init": [0.435, -0.290, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.200],
                    "slot_shift_tick": 1640,
                    "slot_shift_xy": [0.425, 0.840],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 74, 1.54),
            },
            {
                "mechanism": "far_a_mid_switch_gust",
                "cube_init": [0.435, -0.280, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.200],
                    "slot_shift_tick": 1690,
                    "slot_shift_xy": [0.425, 0.820],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 72, 1.55),
            },
            {
                "mechanism": "carry_slip_core_a_regrasp",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.860]},
                "pre_b_dists": ["ON_EVENT carry_walk_start 0 180 GRIP_SLIP 0.044"],
                "b_nudge": (460, 72, 1.52),
            },
            {
                "mechanism": "carry_slip_core_a_regrasp",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.820]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 175 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 175 25 WRENCH target_cube 0.0 -0.25 0.0 0 0 0",
                ],
                "b_nudge": (460, 74, 1.54),
            },
            {
                "mechanism": "carry_slip_core_a_regrasp",
                "cube_init": [0.435, 0.000, 0.522],
                "public_task": {"slot_b_xy": [0.425, 0.900]},
                "pre_b_dists": [
                    "ON_EVENT carry_walk_start 0 185 GRIP_SLIP 0.044",
                    "ON_EVENT carry_walk_start 185 25 WRENCH target_cube 0.0 0.25 0.0 0 0 0",
                ],
                "b_nudge": (460, 72, 1.52),
            },
        ],
        "T3_in": [
            # R1-R3: Far Table-A + extended Table-B slot (y=1.08..1.16) + gust -> ~14.4-15.3s
            {
                "mechanism": "far_a_extended_b_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {"slot_b_xy": [0.425, 1.100]},
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 60, 1.24),
            },
            {
                "mechanism": "far_a_extended_b_gust",
                "cube_init": [0.435, -0.310, 0.522],
                "public_task": {"slot_b_xy": [0.425, 1.120]},
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 60, 1.26),
            },
            {
                "mechanism": "far_a_extended_b_gust",
                "cube_init": [0.435, -0.330, 0.522],
                "public_task": {"slot_b_xy": [0.425, 1.140]},
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 58, 1.25),
            },
            # R4-R6: Far Table-A + modest mid-walk D4 switch back to y=0.90 + gust -> ~14.1-15.2s
            {
                "mechanism": "far_a_modest_switch_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.120],
                    "slot_shift_tick": 1460,
                    "slot_shift_xy": [0.425, 0.900],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 60, 1.24),
            },
            {
                "mechanism": "far_a_modest_switch_gust",
                "cube_init": [0.435, -0.285, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.140],
                    "slot_shift_tick": 1500,
                    "slot_shift_xy": [0.425, 0.900],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 60, 1.26),
            },
            {
                "mechanism": "far_a_modest_switch_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.160],
                    "slot_shift_tick": 1520,
                    "slot_shift_xy": [0.425, 0.920],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 58, 1.25),
            },
        ],
        "T3_out": [
            {
                "mechanism": "far_a_extended_b_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {"slot_b_xy": [0.425, 1.100]},
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 72, 1.52),
            },
            {
                "mechanism": "far_a_extended_b_gust",
                "cube_init": [0.435, -0.310, 0.522],
                "public_task": {"slot_b_xy": [0.425, 1.120]},
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 74, 1.54),
            },
            {
                "mechanism": "far_a_extended_b_gust",
                "cube_init": [0.435, -0.330, 0.522],
                "public_task": {"slot_b_xy": [0.425, 1.140]},
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 72, 1.55),
            },
            {
                "mechanism": "far_a_modest_switch_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.120],
                    "slot_shift_tick": 1460,
                    "slot_shift_xy": [0.425, 0.900],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 72, 1.52),
            },
            {
                "mechanism": "far_a_modest_switch_gust",
                "cube_init": [0.435, -0.285, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.140],
                    "slot_shift_tick": 1500,
                    "slot_shift_xy": [0.425, 0.900],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 74, 1.54),
            },
            {
                "mechanism": "far_a_modest_switch_gust",
                "cube_init": [0.435, -0.270, 0.522],
                "public_task": {
                    "slot_b_xy": [0.425, 1.160],
                    "slot_shift_tick": 1520,
                    "slot_shift_xy": [0.425, 0.920],
                },
                "pre_b_dists": ["ON_EVENT walk_stop_b 20 110 WRENCH base_link 0.0 -50.0 0.0 0 0 0"],
                "b_nudge": (460, 72, 1.55),
            },
        ],
    }

    cell_order = ["T1_in", "T1_out", "T2_in", "T2_out", "T3_in", "T3_out"]
    candidates: list[dict[str, Any]] = []
    idx = 0
    for round_idx in range(6):
        for cell_name in cell_order:
            rec = cell_recipes[cell_name][round_idx]
            phase, shift = fresh_seeds[idx]
            idx += 1
            pt = dict(rec["public_task"])
            final_slot_y = float(pt.get("slot_shift_xy", pt["slot_b_xy"])[1])
            sign = _inward_sign(final_slot_y)
            delay, dur, fy_mag = rec["b_nudge"]
            fy = round(sign * fy_mag, 2)
            cx, cy, cz = rec["cube_init"]
            dists = [
                f"CUBE_INIT {cx:.3f} {cy:.3f} {cz:.3f}",
                *rec["pre_b_dists"],
                f"ON_EVENT release_b {delay} {dur} WRENCH target_cube 0.0 {fy:.2f} 0.0 0 0 0",
            ]
            tbin, dom = cell_name.split("_")
            time_range = {"T1": [10.8, 12.0], "T2": [12.0, 14.0], "T3": [14.0, 15.5]}[tbin]
            candidates.append(
                {
                    "rank": idx,
                    "candidate_id": f"A2C_{idx:02d}",
                    "round": round_idx + 1,
                    "design_target_cell": cell_name,
                    "design_target_time_bin_s": time_range,
                    "design_target_domain": "in_domain" if dom == "in" else "out_of_domain",
                    "mechanism": rec["mechanism"],
                    "layout": "parallel_two_station",
                    "scene_rel": SCENE_REL,
                    "obs_mode": "oracle",
                    "duration_ticks": 4200,
                    "phase": phase,
                    "shift": shift,
                    "init_grip": 0.044,
                    "public_task": pt,
                    "disturbances": dists,
                    "note": (
                        "Classification & admission use ACTUAL pre-decision (t_rem_s, dx_b, dy_b, dyaw, "
                        "recovery_attempts, support) at fork_tick ONLY; design_target_cell is non-binding metadata."
                    ),
                }
            )

    doc = {
        "schema_version": "r35a_a2_candidates_v1",
        "status": "PROPOSAL_LOCKED_AWAITING_GPT_CHAT_APPROVAL",
        "physics_executed": False,
        "route": "R35-A2",
        "owner": "agy",
        "scene_rel": SCENE_REL,
        "scene_sha256": sha256_file(REPO_ROOT / SCENE_REL),
        "stratum_scope": {
            "layout": "parallel_two_station",
            "obs_mode": "oracle",
            "deadline_ticks": 4200,
            "deadline_s": 42.0,
            "frozen_skill": "G1",
            "frozen_policy": "H1",
            "tick_4200_freeze_rule": "block_active_task_commands_at_tick_ge_4200",
        },
        "target_strata": [
            {
                "cell_id": "T1_in",
                "t_rem_s_range": [10.8, 12.0],
                "domain": "in_domain",
                "quota": 2,
                "h1_natural_action": "permit_ARM",
                "branches": ["orig_H1", "HOLD", "ARM", "BASE"],
                "max_branches": 8,
                "parity_pair": ["orig_H1", "ARM"],
            },
            {
                "cell_id": "T1_out",
                "t_rem_s_range": [10.8, 12.0],
                "domain": "out_of_domain",
                "quota": 2,
                "h1_natural_action": "refuse_HOLD",
                "branches": ["orig_H1", "HOLD", "BASE"],
                "max_branches": 6,
                "parity_pair": ["orig_H1", "HOLD"],
            },
            {
                "cell_id": "T2_in",
                "t_rem_s_range": [12.0, 14.0],
                "domain": "in_domain",
                "quota": 2,
                "h1_natural_action": "permit_ARM",
                "branches": ["orig_H1", "HOLD", "ARM", "BASE"],
                "max_branches": 8,
                "parity_pair": ["orig_H1", "ARM"],
            },
            {
                "cell_id": "T2_out",
                "t_rem_s_range": [12.0, 14.0],
                "domain": "out_of_domain",
                "quota": 2,
                "h1_natural_action": "refuse_HOLD",
                "branches": ["orig_H1", "HOLD", "BASE"],
                "max_branches": 6,
                "parity_pair": ["orig_H1", "HOLD"],
            },
            {
                "cell_id": "T3_in",
                "t_rem_s_range": [14.0, 15.5],
                "domain": "in_domain",
                "quota": 2,
                "h1_natural_action": "permit_ARM",
                "branches": ["orig_H1", "HOLD", "ARM", "BASE"],
                "max_branches": 8,
                "parity_pair": ["orig_H1", "ARM"],
            },
            {
                "cell_id": "T3_out",
                "t_rem_s_range": [14.0, 15.5],
                "domain": "out_of_domain",
                "quota": 2,
                "h1_natural_action": "refuse_HOLD",
                "branches": ["orig_H1", "HOLD", "BASE"],
                "max_branches": 6,
                "parity_pair": ["orig_H1", "HOLD"],
            },
        ],
        "budgets": {
            "max_prefix_screen_candidates": 36,
            "prefix_screen_billed_separately": True,
            "max_admitted_states": 12,
            "max_in_domain_states": 6,
            "max_out_of_domain_states": 6,
            "max_counterfactual_branches": 42,
            "in_domain_branches_per_state": 4,
            "out_of_domain_branches_per_state": 3,
        },
        "admission_and_stopping_rules": {
            "screen_order": "strict_rank_1_to_36",
            "pre_decision_only": True,
            "outcome_peeking_forbidden": True,
            "admission_rule": "first_qualified_wins_per_cell_up_to_quota_2",
            "early_stop_rule": "stop_prefix_screen_if_all_6_cells_reach_quota_2",
            "hard_stop_rule": "stop_after_candidate_36_even_if_cells_underfilled",
            "underfilled_cell_policy": "keep_empty_or_partial_strata_and_stop_at_feasibility_report",
            "forbid_arm_on_out_of_domain": True,
            "eligibility_checks_at_fork": {
                "t_rem_s_min": 10.8,
                "t_rem_s_max_exclusive": 15.5,
                "recovery_attempts_max_before_fork": 1,
                "table_b_support_mask_bit": 4,
                "pad_contacts_required": 0,
                "feet_mask_required": 15,
                "arm_dx_b_range_m": [0.360, 0.460],
                "arm_abs_dy_b_max_m": 0.165,
                "arm_abs_dyaw_max_rad": 0.35,
            },
        },
        "candidates": candidates,
    }
    return doc


def main() -> None:
    doc = build_a2_candidates()
    cand_p = R35A_DIR / "a2_candidates.json"
    cand_bytes = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    assert b"\r" not in cand_bytes
    cand_p.write_bytes(cand_bytes)

    lock_files = [
        "research/r35a/PROTOCOL_A2.md",
        "research/r35a/a2_candidates.json",
        "research/r35a/build_a2_candidates.py",
        "research/r35a/scoring35a_v2.py",
        "research/r34/scenes/scene_two_station.xml",
        "research/r34/PROTOCOL34.md",
        "reports/r35a/a2_historical_audit.csv",
    ]
    lock_doc = {
        "schema_version": "r35a_a2_lock_manifest_v1",
        "status": "PROPOSAL_LOCKED_AWAITING_GPT_CHAT_APPROVAL",
        "physics_executed": False,
        "locked_files_sha256": {rel: sha256_file(REPO_ROOT / rel) for rel in sorted(lock_files)},
    }
    lock_p = R35A_DIR / "a2_lock_manifest.json"
    lock_bytes = (json.dumps(lock_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    assert b"\r" not in lock_bytes
    lock_p.write_bytes(lock_bytes)
    print(f"Wrote {cand_p} (36 candidates) and {lock_p} ({len(lock_files)} locked files).")


if __name__ == "__main__":
    main()
