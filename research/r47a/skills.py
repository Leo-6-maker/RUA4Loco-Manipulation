"""First-principles geometry, kinematics, and eligibility rules for R47-A (Nodes A and B).

All parameters are locked ONCE from frozen System0 limits (`plant34.cpp`), frozen G1/H1
workspace bounds (`policies34.py`), frozen coupled docking (`r40/docking.py`), and frozen
safety envelopes (`r40/windup.py`, `r42b/docking_guard.py`) -- ZERO outcome tuning.

Node A (Carry Posture Preparation: `Route.CARRY` vs `Route.PREPARE`):
  - Native `plant34.cpp:796` clamps `carry_body_offset[0]` to `[0.18, 0.56]` m and
    `carry_body_offset[1]` to `[-0.22, +0.22]` m, `carry_world_z` to `[0.45, 0.74]` m.
  - Frozen H1 arm workspace X lower bound is `H_ARM_BORDER_DX[0] = 0.360` m.
  - Go2 front nose sphere ends at `x_body = 0.293 + 0.047 = 0.340` m (at `z ~ 0.27` m),
    while Table A front face sits at `x_world = 0.390` m.
  - Minimal common-reach carry-preparation waypoint:
        target_x_body = 0.360 m  (exact lower edge of H_ARM_BORDER_DX; clears Table A edge
                                  when base_x <= 0.02 m and stays >= 20 mm ahead of nose X
                                  and ~350 mm above nose Z)
        target_y_body = clamp(tcp_y_body, -0.165, +0.165)  (preserves nominal lateral pose)
        target_z_world = clamp(tcp_z_world, 0.605, 0.640)  (preserves nominal LIFT_Z=0.625 m)
  - Offer gate: `tcp_x_body - target_x_body in [0.025, 0.150]` m (strictly larger than
    14 mm LIFT tol + ~10 mm visual uncertainty, achievable within <= 2 bounded G1 steps),
    `remaining_s >= 18.0` s, wrist clearance to Table A >= 25.0 mm, settled standing at A,
    and confirmed hold evidence (`pad_proxy == 3 and cube_z >= 0.575` OR `R40_PD` multimodal).
  - Execution cap: max 2 bounded G1 `OP_MOVE_ARM` steps (`max_ref_norm = 0.14` m), hard
    time cap 180 ticks (1.80 s), completion tolerance `PREP_TOL_M = 0.015` m and actual
    verified body-X retraction >= `0.015` m after confirmed arm busy->idle. Exhausting
    iterations or time cap is NEVER labeled as reached; post-move hold is ALWAYS rechecked
    on the fresh new state before starting `carry_a_to_b`.

Node B (Table B Recovery Route Choice: `Route.ARM` vs `Route.DOCK`):
  - Only offered on the first B-table disturbance recovery where V has ALREADY admitted
    either pure `ARM` (`REGRASP_B_OPEN`) or coupled `DOCK` (`coupled_reposition_b` ->
    `REGRASP_B_OPEN`). Serial uncoupled dock (`reposition_nudge_b`), refusals, and floor
    drops are NEVER labeled `DOCK` and return `Menu = None`.
  - Alternative `DOCK` (when V chose `ARM`): requires parallel layout (`|station_b_yaw| < 0.2`),
    non-None `coupled_table_b_dock(obj_xy, place_xy, station_b_yaw)`, conservative nose
    margin >= `CHECK_ALIGN_MIN_CONS_MM` (20 mm), native V coupled-dock time budget
    (`>= 11.8` s ordinary, or `>= 11.0` s in REC band with timely dual fresh views), AND
    non-trivial base motion (`hypot(dock_xy - base_xy) > 0.035` m or `|yaw_err| > 0.09` rad,
    strictly above `WALK_EXEC` terminal `pos_tol = 0.032` m / `yaw_tol = 0.09` rad so `DOCK`
    genuinely emits `OP_WALK` rather than 0-step no-op!).
  - Alternative `ARM` (when V chose `DOCK`): requires cube strictly inside frozen
    `H_ARM_BORDER_DY = 0.165` m and `H_ARM_BORDER_DX = (0.360, 0.460)` m, heading
    `|yaw_err| <= 0.35` rad, safe nose clearance `>= PRE_ARM_MIN_CONS_MM` (12 mm), and
    native ARM remaining-time budget (`>= 10.8` s ordinary, or `>= 9.0` s in EO / `>= 8.2` s
    with timely dual views).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from research.r40 import docking, grasp_verify, windup
from research.r42b import docking_guard
from research.r47_contract import Route, View

# ---- Frozen A1 Carry Posture Preparation Constants (locked from geometry, never searched) ----
PREP_TARGET_X_BODY_M = 0.360
PREP_Y_BODY_CLAMP_M = 0.165
PREP_Z_MIN_M = 0.605
PREP_Z_MAX_M = 0.640
PREP_MIN_RETRACT_M = 0.025
PREP_MAX_RETRACT_M = 0.150
PREP_TOL_M = 0.015
PREP_MIN_VERIFIED_SHIFT_M = 0.015
PREP_MIN_REMAINING_S = 18.0
PREP_MIN_WRIST_A_OFFER_MM = 25.0
PREP_MIN_WRIST_A_EXEC_MM = 20.0
PREP_MAX_CMDS = 2
PREP_TIMEOUT_TICKS = 180
PREP_MAX_REF_NORM_M = 0.14

# ---- Frozen A2 Table B Recovery Constants (exact match to frozen R34/R40/R41A/R44 V) ----
H_ARM_BORDER_DY = 0.165
H_ARM_BORDER_DX = (0.360, 0.460)
MAX_HEADING_ERR_ARM_RAD = 0.35
COUPLED_MAX_STATION_YAW_RAD = 0.20
DOCK_NONTRIVIAL_DIST_M = 0.035  # strictly > WALK_EXEC final pos_tol (0.032 m)
DOCK_NONTRIVIAL_YAW_RAD = 0.09  # matches WALK_EXEC final yaw_tol (0.09 rad)
T_COUPLED_ORDINARY_S = 11.8  # exact V (`use_t=True`) coupled-dock admission
T_COUPLED_REC_S = 11.0  # exact V REC-band coupled-dock admission
T_ARM_ORDINARY_VERIFY_S = 10.8
T_ARM_ORDINARY_EO_S = 9.0
T_ARM_REC_S = 8.2

FEED_BASE_YAW_IDX = 42


def wrap_angle(rad: float) -> float:
    return (float(rad) + math.pi) % (2.0 * math.pi) - math.pi


def world_to_body_xy(
    base_xy: tuple[float, float], base_yaw: float, target_xy: tuple[float, float]
) -> tuple[float, float]:
    """Rotate world XY offset into current yaw-aligned body frame (m)."""
    dx = float(target_xy[0]) - float(base_xy[0])
    dy = float(target_xy[1]) - float(base_xy[1])
    c = math.cos(float(base_yaw))
    s = math.sin(float(base_yaw))
    return (c * dx + s * dy, -s * dx + c * dy)


def body_to_world_xy(
    base_xy: tuple[float, float], base_yaw: float, body_xy: tuple[float, float]
) -> tuple[float, float]:
    """Rotate yaw-aligned body-frame XY offset back to world frame (m)."""
    c = math.cos(float(base_yaw))
    s = math.sin(float(base_yaw))
    bx, by = float(body_xy[0]), float(body_xy[1])
    return (float(base_xy[0]) + c * bx - s * by, float(base_xy[1]) + s * bx + c * by)


def build_view(
    row: tuple[float, ...],
    *,
    vision_tick: int,
    goal_xy: tuple[float, float],
    goal_version: int,
    retries_left: int,
    station_yaw: float,
) -> View | None:
    """Build a strict SI body-frame View from allowed deployable feed + VisionStream tick.

    Returns None if any required numeric field is non-finite or out of legal integer range.
    Note: `pad_proxy` and `support_proxy` are VisionStream estimates, NEVER ground truth.
    """
    if len(row) < 49:
        return None
    check_vals = (
        row[0],
        row[8],
        row[9],
        row[10],
        row[15],
        row[16],
        row[30],
        row[31],
        row[32],
        row[36],
        row[37],
        row[42],
        row[44],
        goal_xy[0],
        goal_xy[1],
        station_yaw,
    )
    if not all(math.isfinite(float(v)) for v in check_vals):
        return None
    tick = int(round(row[0]))
    if (
        type(vision_tick) is not int
        or vision_tick < 0
        or vision_tick > tick
        or type(goal_version) is not int
        or goal_version not in (1, 2)
        or type(retries_left) is not int
        or retries_left < 0
    ):
        return None
    base_xy = (float(row[15]), float(row[16]))
    byaw = float(row[FEED_BASE_YAW_IDX])
    tcp_xy_b = world_to_body_xy(base_xy, byaw, (float(row[8]), float(row[9])))
    cube_xy_b = world_to_body_xy(base_xy, byaw, (float(row[30]), float(row[31])))
    goal_xy_b = world_to_body_xy(base_xy, byaw, (float(goal_xy[0]), float(goal_xy[1])))
    pad_proxy = int(round(row[36]))
    support_proxy = int(round(row[37]))
    if support_proxy not in (0, 1, 2, 4):
        return None
    return View(
        tick=tick,
        vision_tick=vision_tick,
        goal_version=goal_version,
        retries_left=retries_left,
        tcp_xy_m=(float(tcp_xy_b[0]), float(tcp_xy_b[1])),
        tcp_z_m=float(row[10]),
        cube_xy_m=(float(cube_xy_b[0]), float(cube_xy_b[1])),
        cube_z_m=float(row[32]),
        goal_xy_m=(float(goal_xy_b[0]), float(goal_xy_b[1])),
        pad_proxy=pad_proxy,
        support_proxy=support_proxy,
        grip_force_n=float(row[44]),
        yaw_error_rad=wrap_angle(float(station_yaw) - byaw),
    )


def has_hold_evidence(row: tuple[float, ...]) -> tuple[bool, str]:
    """Check deployable grasp-hold evidence (pad proxy OR R40_PD multimodal cross-check)."""
    pad = int(round(row[36]))
    obj_z = float(row[32])
    if pad == 3 and obj_z >= 0.575:
        return True, "pad3_elevated"
    held_pd, _ = grasp_verify.verify_multimodal_grasp_hold(row)
    if held_pd:
        return True, "multimodal_pd"
    return False, "no_hold_evidence"


@dataclass(frozen=True, slots=True)
class PrepareSpec:
    """Frozen carry-preparation target projected onto the common reach envelope."""

    target_body_xy: tuple[float, float]
    target_world_xyz: tuple[float, float, float]
    retract_dx_m: float
    wrist_a_clear_mm: float


def check_prepare_eligibility(
    row: tuple[float, ...],
    view: View,
) -> tuple[PrepareSpec | None, str]:
    """Pure first-principles feasibility check for offering `Route.PREPARE` at Node A."""
    if view.remaining_s < PREP_MIN_REMAINING_S:
        return None, "insufficient_remaining_time"
    if float(row[45]) < 55.0:
        return None, "loco_not_settled"
    if docking_guard.station_for_y(float(row[16])) != "A":
        return None, "not_at_station_a"
    margin_a = docking_guard.conservative_nose_margin_mm(float(row[15]))
    if margin_a < docking_guard.HARD_ABORT_CONS_MM:
        return None, "nose_margin_low"
    held, hold_tag = has_hold_evidence(row)
    if not held:
        return None, hold_tag

    wrist_a = windup.wrist_lower_box(row[8:11], row[11:15], windup.TABLE_A_BOX)
    if wrist_a is None or wrist_a < PREP_MIN_WRIST_A_OFFER_MM:
        return None, "wrist_a_clearance_low"

    tx_b, ty_b = view.tcp_xy_m
    retract_dx = tx_b - PREP_TARGET_X_BODY_M
    if retract_dx < PREP_MIN_RETRACT_M:
        return None, "already_within_carry_x"
    if retract_dx > PREP_MAX_RETRACT_M:
        return None, "retract_exceeds_bound"

    tgt_y_b = max(-PREP_Y_BODY_CLAMP_M, min(PREP_Y_BODY_CLAMP_M, ty_b))
    tgt_z_w = max(PREP_Z_MIN_M, min(PREP_Z_MAX_M, view.tcp_z_m))
    base_xy = (float(row[15]), float(row[16]))
    byaw = float(row[FEED_BASE_YAW_IDX])
    wx, wy = body_to_world_xy(base_xy, byaw, (PREP_TARGET_X_BODY_M, tgt_y_b))
    return (
        PrepareSpec(
            target_body_xy=(PREP_TARGET_X_BODY_M, tgt_y_b),
            target_world_xyz=(wx, wy, tgt_z_w),
            retract_dx_m=retract_dx,
            wrist_a_clear_mm=float(wrist_a),
        ),
        "ok",
    )


@dataclass(frozen=True, slots=True)
class BAltCheck:
    """Result of checking independent eligibility of the alternative Table-B recovery route."""

    alternative: Route | None
    reason: str
    coupled_dock: docking.CoupledDock | None = None
    time_budget_s: float | None = None


def check_b_alternative_eligibility(
    *,
    baseline: Route,
    row: tuple[float, ...],
    view: View,
    goal_xy: tuple[float, float],
    station_b_yaw: float,
    source_branch: str,
    allow_rec_band: bool,
    timely_dual_fresh: bool,
) -> BAltCheck:
    """Check independent native eligibility for the opposite Table-B route (`ARM` <-> `DOCK`)."""
    left_ticks = 4200 - view.tick
    base_xy = (float(row[15]), float(row[16]))
    byaw = float(row[FEED_BASE_YAW_IDX])
    obj_xy = (float(row[30]), float(row[31]))

    if baseline is Route.ARM:
        # Check independent DOCK eligibility
        if abs(float(station_b_yaw)) >= COUPLED_MAX_STATION_YAW_RAD:
            return BAltCheck(None, "unsupported_nonparallel_yaw")
        coupled = docking.coupled_table_b_dock(obj_xy, goal_xy, float(station_b_yaw))
        if coupled is None:
            return BAltCheck(None, "coupled_dock_infeasible_geometry")
        # Respect R42B/R44 conservative nose margin on target dock_x
        if docking_guard.conservative_nose_margin_mm(coupled.dock_x) < (
            docking_guard.CHECK_ALIGN_MIN_CONS_MM
        ):
            return BAltCheck(None, "coupled_dock_nose_margin_low")
        # Require non-trivial base motion so DOCK genuinely executes OP_WALK (no 0-step fake diff!)
        dock_dist = math.hypot(coupled.dock_x - base_xy[0], coupled.dock_y - base_xy[1])
        yaw_err = abs(wrap_angle(float(station_b_yaw) - byaw))
        if dock_dist <= DOCK_NONTRIVIAL_DIST_M and yaw_err <= DOCK_NONTRIVIAL_YAW_RAD:
            return BAltCheck(None, "already_at_coupled_dock")
        # Native V coupled-dock remaining time budget (never relax below V!)
        if left_ticks >= round(T_COUPLED_ORDINARY_S * 100):
            return BAltCheck(Route.DOCK, "ok_ordinary", coupled, T_COUPLED_ORDINARY_S)
        if allow_rec_band and timely_dual_fresh and left_ticks >= round(T_COUPLED_REC_S * 100):
            return BAltCheck(Route.DOCK, "ok_rec_band", coupled, T_COUPLED_REC_S)
        return BAltCheck(None, "coupled_dock_time_infeasible")

    if baseline is Route.DOCK:
        # Check independent pure-ARM eligibility
        dx_b, dy_b = view.cube_xy_m
        yaw_err = abs(wrap_angle(float(station_b_yaw) - byaw))
        if yaw_err > MAX_HEADING_ERR_ARM_RAD:
            return BAltCheck(None, "arm_heading_mismatch")
        if abs(dy_b) > H_ARM_BORDER_DY or not (H_ARM_BORDER_DX[0] <= dx_b <= H_ARM_BORDER_DX[1]):
            return BAltCheck(None, "arm_outside_border_envelope")
        if docking_guard.conservative_nose_margin_mm(base_xy[0]) < (
            docking_guard.PRE_ARM_MIN_CONS_MM
        ):
            return BAltCheck(None, "arm_nose_margin_low")
        ord_s = T_ARM_ORDINARY_EO_S if source_branch == "eo" else T_ARM_ORDINARY_VERIFY_S
        if left_ticks >= round(ord_s * 100):
            return BAltCheck(Route.ARM, "ok_ordinary", None, ord_s)
        if allow_rec_band and timely_dual_fresh and left_ticks >= round(T_ARM_REC_S * 100):
            return BAltCheck(Route.ARM, "ok_rec_band", None, T_ARM_REC_S)
        return BAltCheck(None, "arm_time_infeasible")

    return BAltCheck(None, "unsupported_baseline")
