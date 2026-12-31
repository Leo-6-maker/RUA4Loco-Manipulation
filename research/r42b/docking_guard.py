"""Shared symmetric Table A + Table B nose-clearance & reachability docking guard (`R42B_SAFE_DOCK_V2`).

Identical for BOTH Control `B` and Candidate `V` (and Stage D/L candidate `L`).
Uses ONLY legal deployable `FEED` fields (`base_pos`, `base_yaw`, `base_spd_xy`, `tick`)
plus known static Table A & Table B geometry from `scene_two_station.xml`:

  - Go2 `base_link` front nose sphere (`geom 8`): local `(0.293, 0, -0.060)` m, `r = 0.047` m.
  - Attitude-independent sphere offset norm: `hypot(0.293, 0.060) = 0.2990802568` m.
  - Table A front face (`geom 73`): `x = 0.390` m, `y in [-0.360, +0.220]` m, `z in [0.000, 0.500]` m.
  - Table B front face (`geom 74`): `x = 0.390` m, `y in [+0.680, +1.260]` m, `z in [0.000, 0.500]` m.
  - Native contact safety margin: `0.001` m (1.0 mm).
  - Exact SO(3)-conservative front-edge clearance lower bound for BOTH Table A and Table B:
        margin_cons_mm(x_base) = 390.0 - 1000*x_base - 299.080 - 47.0 - 1.0
                               = 42.92 - 1000*x_base (mm).

Proven R42-A Table B record (`R42A_SAFE_DOCK_V1`):
  - 0 / 93 Table B nose collisions, min 3D nose clearance = 40.105 mm (vs 0.977 mm R41-B C51 B),
    max base_x <= 11.65 mm, dx_b in [413.3, 419.1] mm inside B_SAFE_DX [375, 445] mm,
    approach duration 4.53 s (vs 4.57 s R41-B, ZERO speed penalty!).

R42-B Symmetric Upgrade (`R42B_SAFE_DOCK_V2`) fixing R42-A STOP #80 (`R42A_C40 V`, Table A 0.872 mm):
  1. Extends identical dock X ceiling, predictive braking, velocity taper, and post-settle
     nose-margin backoff symmetrically to BOTH Table A (`y in [-0.40, +0.35]` m) and Table B
     (`y > 0.55` m).
  2. Tightens `APPROACH_SHORT_DUR_X_M` from `-0.035` m to `-0.045` m so even under a 260-427 ms
     async wall-clock jitter stall (like C40 V tick 931->957 at x=-39.6 mm), the tapered short
     `0.20 s` walk finishes safely behind `dock_x` rather than lunging into the table.
"""

from __future__ import annotations

import math

import numpy as np

NOSE_LOCAL_XYZ = (0.293, 0.0, -0.060)
NOSE_LOCAL_NORM_M = math.hypot(NOSE_LOCAL_XYZ[0], NOSE_LOCAL_XYZ[2])
NOSE_RADIUS_M = 0.047

TABLE_FRONT_X_M = 0.390
TABLE_A_BOX_MIN = np.array([0.390, -0.360, 0.000], dtype=np.float64)
TABLE_A_BOX_MAX = np.array([0.750, 0.220, 0.500], dtype=np.float64)
TABLE_B_BOX_MIN = np.array([0.390, 0.680, 0.000], dtype=np.float64)
TABLE_B_BOX_MAX = np.array([0.750, 1.260, 0.500], dtype=np.float64)
CONTACT_MARGIN_M = 0.001

# Attitude-independent conservative front-edge offset (mm): 390 - 299.080 - 47 - 1 = 42.920
CONSERVATIVE_X_LIMIT_MM = (
    TABLE_FRONT_X_M - NOSE_LOCAL_NORM_M - NOSE_RADIUS_M - CONTACT_MARGIN_M
) * 1000.0

# Shared Station-A & Station-B dock X ceiling and approach guard parameters
BASE_DOCK_OFFSET_M = 0.415
SAFE_DOCK_X_NOMINAL_M = -0.006  # -6.0 mm (Table B dx=431 mm, Table A dx=441 mm <= 445 mm!)
SAFE_DOCK_X_HARD_MAX_M = 0.002  # +2.0 mm absolute ceiling even for far-+x cubes
REACH_DX_TARGET_MAX_M = 0.439  # keeps B_SAFE_DX <= 0.445 m with 6 mm margin

TABLE_A_Y_BAND = (-0.42, 0.35)
TABLE_B_Y_MIN_M = 0.55

APPROACH_TAPER_X_M = -0.048
APPROACH_SHORT_DUR_X_M = -0.045  # jitter-hardened: shorten dur to 0.20 s across full taper band!
PREDICT_BRAKE_HORIZON_S = 0.25
EARLY_STOP_X_LEAD_M = 0.010
EARLY_STOP_PRED_OVER_M = 0.004
WALK_END_PRED_OVER_M = 0.014

CHECK_ALIGN_MIN_CONS_MM = 20.0  # bx > +22.92 mm -> back off
PRE_ARM_MIN_CONS_MM = 12.0  # bx > +30.92 mm before PRE_PLACE or PRE_GRASP arm move -> back off
HARD_ABORT_CONS_MM = 10.0  # if still < 10 mm after back-off -> hold safely


def conservative_nose_margin_mm(base_x_m: float) -> float:
    """Exact SO(3)-independent lower bound on net nose-to-table front-edge clearance (mm)."""
    return CONSERVATIVE_X_LIMIT_MM - 1000.0 * float(base_x_m)


def station_for_y(y_m: float) -> str | None:
    y = float(y_m)
    if y > TABLE_B_Y_MIN_M:
        return "B"
    if TABLE_A_Y_BAND[0] <= y <= TABLE_A_Y_BAND[1]:
        return "A"
    return None


def station_for_target(xy: tuple[float, float] | np.ndarray, yaw: float) -> str | None:
    if abs(float(yaw)) >= 0.2:
        return None
    return station_for_y(float(xy[1]))


def safe_station_dock_x(target_x_m: float) -> float:
    """Compute safe & reachable dock X (m) shared symmetrically by Table A, Table B, B, V, L, CD."""
    raw = float(target_x_m) - BASE_DOCK_OFFSET_M
    adaptive_cap = min(
        SAFE_DOCK_X_HARD_MAX_M,
        max(SAFE_DOCK_X_NOMINAL_M, float(target_x_m) - REACH_DX_TARGET_MAX_M),
    )
    return min(raw, adaptive_cap)


def clamp_station_waypoints(
    walk_wps: list[tuple[np.ndarray, float]],
    target_x_m: float,
) -> tuple[list[tuple[np.ndarray, float]], dict[str, object] | None]:
    """Clamp final parallel Table-A or Table-B waypoint X to safe_station_dock_x."""
    if not walk_wps:
        return walk_wps, None
    tgt_xy, tgt_yaw = walk_wps[-1]
    station = station_for_target(tgt_xy, tgt_yaw)
    if station is None:
        return walk_wps, None
    cap_x = safe_station_dock_x(target_x_m)
    orig_x = float(tgt_xy[0])
    if orig_x <= cap_x + 1e-9:
        return walk_wps, None
    new_wps = list(walk_wps)
    new_xy = np.array([cap_x, float(tgt_xy[1])], dtype=np.float64)
    new_wps[-1] = (new_xy, float(tgt_yaw))
    return new_wps, dict(
        station=station,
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
    """Symmetric Table A & Table B predictive approach braking and velocity taper."""
    station = station_for_target(tgt_xy, tgt_yaw)
    if not is_last or station is None or station_for_y(base_y_m) != station:
        return dict(action="keep")
    if proposed_vx_body <= 0.0:
        return dict(action="keep")

    dock_x = min(float(tgt_xy[0]), SAFE_DOCK_X_HARD_MAX_M)
    ey = float(tgt_xy[1]) - float(base_y_m)
    eyaw = float((float(tgt_yaw) - float(base_yaw) + math.pi) % (2.0 * math.pi) - math.pi)
    x_pred = float(base_x_m) + max(0.0, float(vx_world)) * PREDICT_BRAKE_HORIZON_S
    margin_now = conservative_nose_margin_mm(base_x_m)
    margin_pred = conservative_nose_margin_mm(x_pred)

    # Case 1: Already near dock or forward momentum carries past dock_x + 4 mm
    if (base_x_m >= dock_x - EARLY_STOP_X_LEAD_M and x_pred >= dock_x + EARLY_STOP_PRED_OVER_M) or (
        base_x_m >= dock_x + 0.004
    ):
        if abs(ey) <= 0.032 and abs(eyaw) <= 0.09:
            return dict(
                action="early_stop",
                station=station,
                dock_x_mm=round(dock_x * 1000.0, 2),
                base_x_mm=round(base_x_m * 1000.0, 2),
                vx_world=round(vx_world, 4),
                x_pred_mm=round(x_pred * 1000.0, 2),
                margin_now_mm=round(margin_now, 2),
                margin_pred_mm=round(margin_pred, 2),
            )
        return dict(
            action="clamp_walk",
            station=station,
            vx_body=0.0,
            vy_body=float(proposed_vy_body),
            wyaw=float(proposed_wyaw),
            dur=min(float(proposed_dur), 0.20),
            reason=f"zero_forward_vx_near_table_{station.lower()}",
            dock_x_mm=round(dock_x * 1000.0, 2),
            base_x_mm=round(base_x_m * 1000.0, 2),
            vx_world=round(vx_world, 4),
            x_pred_mm=round(x_pred * 1000.0, 2),
            margin_now_mm=round(margin_now, 2),
            margin_pred_mm=round(margin_pred, 2),
        )

    # Case 2: Taper forward velocity & shorten duration across full 48 mm approach band
    if base_x_m > APPROACH_TAPER_X_M:
        new_dur = 0.20 if base_x_m > APPROACH_SHORT_DUR_X_M else float(proposed_dur)
        rem_x = max(0.0, dock_x - base_x_m)
        taper_vx = max(0.06, min(0.14, 1.4 * rem_x + 0.05))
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
                    station=station,
                    dock_x_mm=round(dock_x * 1000.0, 2),
                    base_x_mm=round(base_x_m * 1000.0, 2),
                    vx_world=round(vx_world, 4),
                    x_pred_mm=round(x_pred * 1000.0, 2),
                    margin_now_mm=round(margin_now, 2),
                    margin_pred_mm=round(margin_pred, 2),
                )
            return dict(
                action="clamp_walk",
                station=station,
                vx_body=round(new_vx, 6),
                vy_body=float(proposed_vy_body),
                wyaw=float(proposed_wyaw),
                dur=new_dur,
                reason=f"taper_forward_vx_near_table_{station.lower()}",
                dock_x_mm=round(dock_x * 1000.0, 2),
                base_x_mm=round(base_x_m * 1000.0, 2),
                vx_world=round(vx_world, 4),
                x_pred_mm=round(x_pred * 1000.0, 2),
                margin_now_mm=round(margin_now, 2),
                margin_pred_mm=round(margin_pred, 2),
            )
    return dict(action="keep")


def _nose_world_from_states(sub: np.ndarray) -> np.ndarray:
    pos = sub[:, 8:11]
    q = sub[:, 11:15]
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    nx_l, ny_l, nz_l = NOSE_LOCAL_XYZ
    rx = (1 - 2 * (y * y + z * z)) * nx_l + 2 * (x * y - z * w) * ny_l + 2 * (x * z + y * w) * nz_l
    ry = 2 * (x * y + z * w) * nx_l + (1 - 2 * (x * x + z * z)) * ny_l + 2 * (y * z - x * w) * nz_l
    rz = 2 * (x * z - y * w) * nx_l + 2 * (y * z + x * w) * ny_l + (1 - 2 * (x * x + y * y)) * nz_l
    return np.column_stack([pos[:, 0] + rx, pos[:, 1] + ry, pos[:, 2] + rz])


def compute_both_station_nose_clearances(
    states: np.ndarray, origin_step: int
) -> dict[str, float | int | None]:
    """Offline exact 3D nose-sphere distances to BOTH Table A and Table B boxes."""
    out: dict[str, float | int | None] = {}
    for tag, mask, bmin, bmax in (
        (
            "a",
            (states[:, 0] >= origin_step) & (states[:, 9] <= TABLE_A_Y_BAND[1]),
            TABLE_A_BOX_MIN,
            TABLE_A_BOX_MAX,
        ),
        (
            "b",
            (states[:, 0] >= origin_step) & (states[:, 9] > TABLE_B_Y_MIN_M),
            TABLE_B_BOX_MIN,
            TABLE_B_BOX_MAX,
        ),
    ):
        if not mask.any():
            out[f"entered_station_{tag}"] = 0
            out[f"min_nose_{tag}_raw_mm"] = None
            out[f"min_nose_{tag}_net_mm"] = None
            out[f"max_base_x_{tag}_mm"] = None
            out[f"min_cons_margin_{tag}_mm"] = None
            continue
        sub = states[mask]
        nose = _nose_world_from_states(sub)
        clamped = np.clip(nose, bmin, bmax)
        dist_raw_mm = (np.linalg.norm(nose - clamped, axis=1) - NOSE_RADIUS_M) * 1000.0
        min_raw = float(np.min(dist_raw_mm))
        max_x_mm = float(np.max(sub[:, 8]) * 1000.0)
        out[f"entered_station_{tag}"] = 1
        out[f"min_nose_{tag}_raw_mm"] = round(min_raw, 3)
        out[f"min_nose_{tag}_net_mm"] = round(min_raw - CONTACT_MARGIN_M * 1000.0, 3)
        out[f"max_base_x_{tag}_mm"] = round(max_x_mm, 3)
        out[f"min_cons_margin_{tag}_mm"] = round(CONSERVATIVE_X_LIMIT_MM - max_x_mm, 3)
    return out
