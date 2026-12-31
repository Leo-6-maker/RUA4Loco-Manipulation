"""Shared Station-B Nose-Clearance & Reachability Docking Guard (R42-A G.1).

Applied identically to BOTH Control B and Candidate V across every Station-B walk
path (normal carry, D4 mid-walk target switch, 2nd walk, reposition, and CD).
Uses ONLY legal online FEED fields (`base_pos`, `base_yaw`, `base_spd_xy`, `tick`)
plus known static Table B geometry from `scene_two_station.xml`.

Static geometry (parallel two-station scene):
  - Go2 `base_link` front nose sphere (`geom 8`): local `(0.293, 0, -0.060)` m, `r = 0.047` m.
  - Attitude-independent sphere offset norm: `hypot(0.293, 0.060) = 0.2990802568` m.
  - Table B front face: `x = 0.390` m, `y in [0.680, 1.260]` m, `z in [0.000, 0.500]` m.
  - Native contact safety margin: `0.001` m (1.0 mm).
  - Exact SO(3)-conservative front-edge clearance lower bound:
        margin_cons_mm(x_base) = 390.0 - 1000*x_base - 299.080 - 47.0 - 1.0
                               = 42.92 - 1000*x_base (mm).

Empirical R41-B Station-B envelope (189 trajectories, documented as empirical):
  - Post-stand forward creep (x_max - x_settled): median ~13 mm, p95 = +18.3 mm, max = +23.6 mm.
  - Braking overshoot from 0.14 m/s under 40 ms XR lag: ~18-23 mm.
  - Control B reach window (`B_SAFE_DX`): `dx_b = target_x - x_base in [375, 445]` mm.
    For `slot_b_x = 0.425` m, `x_base >= -20.0` mm preserves `B_SAFE_DX`.
    Targeting `dock_x = -6.0` mm leaves +14 mm rear reach margin for B and >+25 mm
    net nose margin even under worst-case historical post-stand creep (+23.6 mm).
"""

from __future__ import annotations

import math

import numpy as np

NOSE_LOCAL_XYZ = (0.293, 0.0, -0.060)
NOSE_LOCAL_NORM_M = math.hypot(NOSE_LOCAL_XYZ[0], NOSE_LOCAL_XYZ[2])
NOSE_RADIUS_M = 0.047
TABLE_B_X_FRONT_M = 0.390
TABLE_B_Y_MIN_M = 0.680
TABLE_B_Y_MAX_M = 1.260
TABLE_B_Z_MAX_M = 0.500
CONTACT_MARGIN_M = 0.001

# Attitude-independent conservative front-edge offset (mm): 390 - 299.080 - 47 - 1 = 42.920
CONSERVATIVE_X_LIMIT_MM = (
    TABLE_B_X_FRONT_M - NOSE_LOCAL_NORM_M - NOSE_RADIUS_M - CONTACT_MARGIN_M
) * 1000.0

# Shared Station-B dock X ceiling and approach guard parameters
BASE_DOCK_OFFSET_M = 0.415
SAFE_DOCK_X_NOMINAL_M = -0.006  # -6.0 mm for slot_b_x = 0.425 m -> dx_b = 431 mm <= 445 mm
SAFE_DOCK_X_HARD_MAX_M = 0.002  # +2.0 mm absolute ceiling even for far-+x nudged cubes
REACH_DX_TARGET_MAX_M = 0.439  # keeps B_SAFE_DX <= 0.445 m with 6 mm margin

APPROACH_Y_MIN_M = 0.55
APPROACH_TAPER_X_M = -0.045
APPROACH_SHORT_DUR_X_M = -0.035
PREDICT_BRAKE_HORIZON_S = 0.25
EARLY_STOP_X_LEAD_M = 0.010  # allow early cutoff once within 10 mm behind dock_x
EARLY_STOP_PRED_OVER_M = 0.004  # cut forward vx if x_pred >= dock_x + 4 mm
WALK_END_PRED_OVER_M = 0.014  # taper forward vx so bx + brake + vx*dur <= dock_x + 14 mm

CHECK_ALIGN_MIN_CONS_MM = 20.0  # bx > +22.92 mm at CHECK_ALIGN_B -> back off
PRE_PLACE_MIN_CONS_MM = 12.0  # bx > +30.92 mm at PRE_PLACE -> block arm & back off
HARD_ABORT_CONS_MM = 10.0  # if still < 10 mm after back-off -> refuse safely


def conservative_nose_margin_mm(base_x_m: float) -> float:
    """Exact SO(3)-independent lower bound on net nose-to-Table-B clearance (mm)."""
    return CONSERVATIVE_X_LIMIT_MM - 1000.0 * float(base_x_m)


def safe_station_b_dock_x(target_x_m: float) -> float:
    """Compute safe & reachable Station-B dock X (m) shared by B, V, D4, and CD."""
    raw = float(target_x_m) - BASE_DOCK_OFFSET_M
    adaptive_cap = min(
        SAFE_DOCK_X_HARD_MAX_M,
        max(SAFE_DOCK_X_NOMINAL_M, float(target_x_m) - REACH_DX_TARGET_MAX_M),
    )
    return min(raw, adaptive_cap)


def is_parallel_station_b_target(xy: tuple[float, float] | np.ndarray, yaw: float) -> bool:
    return bool(float(xy[1]) > APPROACH_Y_MIN_M and abs(float(yaw)) < 0.2)


def clamp_station_b_waypoints(
    walk_wps: list[tuple[np.ndarray, float]],
    target_x_m: float,
) -> tuple[list[tuple[np.ndarray, float]], dict[str, object] | None]:
    """Clamp final parallel Station-B waypoint X to safe_station_b_dock_x."""
    if not walk_wps:
        return walk_wps, None
    tgt_xy, tgt_yaw = walk_wps[-1]
    if not is_parallel_station_b_target(tgt_xy, tgt_yaw):
        return walk_wps, None
    cap_x = safe_station_b_dock_x(target_x_m)
    orig_x = float(tgt_xy[0])
    if orig_x <= cap_x + 1e-9:
        return walk_wps, None
    new_wps = list(walk_wps)
    new_xy = np.array([cap_x, float(tgt_xy[1])], dtype=np.float64)
    new_wps[-1] = (new_xy, float(tgt_yaw))
    return new_wps, dict(
        orig_dock_x_mm=round(orig_x * 1000.0, 2),
        safe_dock_x_mm=round(cap_x * 1000.0, 2),
        target_x_mm=round(float(target_x_m) * 1000.0, 2),
        dx_reach_mm=round((float(target_x_m) - cap_x) * 1000.0, 2),
    )


def estimate_world_vx(
    base_history: list[tuple[int, float]],
    cur_tick: int,
    cur_x_m: float,
    base_spd_xy: float,
) -> float:
    """Legal finite-difference world +x base velocity (m/s) bounded by FEED base_spd_xy."""
    for prev_t, prev_x in reversed(base_history):
        dt_ticks = cur_tick - prev_t
        if 4 <= dt_ticks <= 12:
            raw = (cur_x_m - prev_x) / (0.01 * dt_ticks)
            cap = max(0.0, float(base_spd_xy)) + 0.02
            return float(max(-cap, min(cap, raw)))
    return 0.0


def evaluate_walk_approach_guard(
    *,
    base_x_m: float,
    base_y_m: float,
    base_yaw: float,
    vx_world: float,
    tgt_xy: tuple[float, float] | np.ndarray,
    tgt_yaw: float,
    is_last: bool,
    proposed_vx_body: float,
    proposed_vy_body: float,
    proposed_wyaw: float,
    proposed_dur: float,
) -> dict[str, object]:
    """Check and taper/cut forward +x walk proposals when approaching Table B."""
    if not (is_last and is_parallel_station_b_target(tgt_xy, tgt_yaw)):
        return dict(action="keep")
    if base_y_m <= APPROACH_Y_MIN_M:
        return dict(action="keep")

    dock_x = float(tgt_xy[0])
    ey = float(tgt_xy[1]) - float(base_y_m)
    eyaw = math.atan2(math.sin(float(tgt_yaw) - base_yaw), math.cos(float(tgt_yaw) - base_yaw))
    # Convert proposed body velocity to world +x velocity
    vx_cmd_w = math.cos(base_yaw) * proposed_vx_body - math.sin(base_yaw) * proposed_vy_body
    if vx_cmd_w <= 1e-6:
        return dict(action="keep")

    x_pred = base_x_m + max(0.0, vx_world) * PREDICT_BRAKE_HORIZON_S
    margin_now = conservative_nose_margin_mm(base_x_m)
    margin_pred = conservative_nose_margin_mm(x_pred)

    # Case 1: Predictive stop/cutoff — already close enough or momentum carries past dock_x + 4 mm
    if (base_x_m >= dock_x - EARLY_STOP_X_LEAD_M and x_pred >= dock_x + EARLY_STOP_PRED_OVER_M) or (
        base_x_m >= dock_x + 0.004
    ):
        if abs(ey) <= 0.032 and abs(eyaw) <= 0.09:
            return dict(
                action="early_stop",
                dock_x_mm=round(dock_x * 1000.0, 2),
                base_x_mm=round(base_x_m * 1000.0, 2),
                vx_world=round(vx_world, 4),
                x_pred_mm=round(x_pred * 1000.0, 2),
                margin_now_mm=round(margin_now, 2),
                margin_pred_mm=round(margin_pred, 2),
            )
        # Need lateral/yaw adjustment only: zero out forward body vx!
        return dict(
            action="clamp_walk",
            vx_body=0.0,
            vy_body=float(proposed_vy_body),
            wyaw=float(proposed_wyaw),
            dur=min(float(proposed_dur), 0.22),
            reason="zero_forward_vx_near_table_b",
            dock_x_mm=round(dock_x * 1000.0, 2),
            base_x_mm=round(base_x_m * 1000.0, 2),
            vx_world=round(vx_world, 4),
            x_pred_mm=round(x_pred * 1000.0, 2),
            margin_now_mm=round(margin_now, 2),
            margin_pred_mm=round(margin_pred, 2),
        )

    # Case 2: Taper forward velocity & duration as robot enters final 45 mm approach band
    if base_x_m > APPROACH_TAPER_X_M:
        new_dur = 0.20 if base_x_m > APPROACH_SHORT_DUR_X_M else float(proposed_dur)
        rem_x = max(0.0, dock_x - base_x_m)
        taper_vx = max(0.06, min(0.14, 1.4 * rem_x + 0.05))
        # Also ensure predicted position after brake + command stays <= dock_x + 14 mm
        budget_x = max(
            0.0, (dock_x + WALK_END_PRED_OVER_M) - (base_x_m + max(0.0, vx_world) * 0.20)
        )
        max_vx_budget = budget_x / max(new_dur, 0.10)
        cap_vx = min(taper_vx, max_vx_budget)
        if proposed_vx_body > cap_vx + 1e-4 or new_dur < float(proposed_dur) - 1e-4:
            new_vx = max(0.0, min(float(proposed_vx_body), cap_vx))
            if new_vx < 0.05 and abs(ey) <= 0.032 and abs(eyaw) <= 0.09:
                return dict(
                    action="early_stop",
                    dock_x_mm=round(dock_x * 1000.0, 2),
                    base_x_mm=round(base_x_m * 1000.0, 2),
                    vx_world=round(vx_world, 4),
                    x_pred_mm=round(x_pred * 1000.0, 2),
                    margin_now_mm=round(margin_now, 2),
                    margin_pred_mm=round(margin_pred, 2),
                )
            return dict(
                action="clamp_walk",
                vx_body=round(new_vx, 6),
                vy_body=float(proposed_vy_body),
                wyaw=float(proposed_wyaw),
                dur=new_dur,
                reason="taper_forward_vx_near_table_b",
                dock_x_mm=round(dock_x * 1000.0, 2),
                base_x_mm=round(base_x_m * 1000.0, 2),
                vx_world=round(vx_world, 4),
                x_pred_mm=round(x_pred * 1000.0, 2),
                margin_now_mm=round(margin_now, 2),
                margin_pred_mm=round(margin_pred, 2),
            )
    return dict(action="keep")


def compute_nose_clearances_from_states(
    states: np.ndarray, origin_step: int
) -> dict[str, float | None]:
    """Offline exact 3D nose-sphere distance to Table B box across all Station-B steps."""
    mask = (states[:, 0] >= origin_step) & (states[:, 9] > APPROACH_Y_MIN_M)
    if not mask.any():
        return dict(
            entered_station_b=0,
            min_nose_b_raw_mm=None,
            min_nose_b_net_mm=None,
            max_base_x_b_mm=None,
            min_cons_margin_b_mm=None,
        )
    sub = states[mask]
    pos = sub[:, 8:11]
    q = sub[:, 11:15]
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    nx_l, ny_l, nz_l = NOSE_LOCAL_XYZ
    # R @ NOSE_LOCAL_XYZ
    rx = (1 - 2 * (y * y + z * z)) * nx_l + 2 * (x * y - z * w) * ny_l + 2 * (x * z + y * w) * nz_l
    ry = 2 * (x * y + z * w) * nx_l + (1 - 2 * (x * x + z * z)) * ny_l + 2 * (y * z - x * w) * nz_l
    rz = 2 * (x * z - y * w) * nx_l + 2 * (y * z + x * w) * ny_l + (1 - 2 * (x * x + y * y)) * nz_l
    nose = np.column_stack([pos[:, 0] + rx, pos[:, 1] + ry, pos[:, 2] + rz])
    box_min = np.array([TABLE_B_X_FRONT_M, TABLE_B_Y_MIN_M, 0.0], dtype=np.float64)
    box_max = np.array([0.750, TABLE_B_Y_MAX_M, TABLE_B_Z_MAX_M], dtype=np.float64)
    clamped = np.clip(nose, box_min, box_max)
    dist_raw_mm = (np.linalg.norm(nose - clamped, axis=1) - NOSE_RADIUS_M) * 1000.0
    min_raw = float(np.min(dist_raw_mm))
    max_x_mm = float(np.max(pos[:, 0]) * 1000.0)
    return dict(
        entered_station_b=1,
        min_nose_b_raw_mm=round(min_raw, 3),
        min_nose_b_net_mm=round(min_raw - CONTACT_MARGIN_M * 1000.0, 3),
        max_base_x_b_mm=round(max_x_mm, 3),
        min_cons_margin_b_mm=round(CONSERVATIVE_X_LIMIT_MM - max_x_mm, 3),
    )
