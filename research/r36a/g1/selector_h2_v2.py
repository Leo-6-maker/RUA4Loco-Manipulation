"""Pure Deterministic H2 v2 Local Selector (Zero External Dependencies, Pure Stdlib).

Single shared decision module powering:
  - `select(view)` / `select_h2_full(view)`   -> full H2 (D2 + D3)
  - `select_h2_d2_only(view)`                 -> D2-only ablation
  - `select_h2_d3_only(view)`                 -> D3-only ablation

All four exported selector functions are pure top-level module functions with NO closures,
NO default arguments, NO keyword-default arguments, and NO mutable state — compatible
with `research/r36b/policy.py:H2Plugin.validate()` and `docs/plans/R36_JOINT.md#joint-v2`.

Read-only diagnostics (`diagnose_h2_full`, `diagnose_h2_d2_only`, `diagnose_h2_d3_only`)
expose detailed contact classification, wait accounting, per-action physical budgets,
diagnostic-only claim budgets, margins, and rejection reasons.
"""

from __future__ import annotations

import math
from typing import Any

from .contract_v2 import (
    ALLOWED_ACTIONS,
    COMMON_MAX_RECOVERIES,
    DEADLINE_TICK,
    MAX_EXTRA_WAIT_TICKS,
    MAX_STALE_WAIT_TICKS,
    NOMINAL_VISION_LAG_TICKS,
    PROPRIO_STALE_GATE_S,
    STABLE_DISTINCT_CONSECUTIVE_SOURCES,
    STABLE_OBJ_SPEED_MAX_MS,
    ActionBudgetDiagV2,
    AppliedDescentRecordV2,
    ChoiceViewV2,
    D2SampleV2,
    SelectorDiagnosticsV2,
    reject_legacy_v1_object,
    validate_choice_view_v2,
)

# ---------------------------------------------------------------------------
# Pre-registered, frozen v2 decision constants (ZERO tuning on PILOT32!)
# ---------------------------------------------------------------------------
PARAMS_V2: dict[str, Any] = {
    "schema_version": "r36a_g1_params_v2",
    "contract_version": 2,
    "nominal_vision_lag_ticks": NOMINAL_VISION_LAG_TICKS,
    "d2": {
        "place_z_m": 0.530,
        "h1_release_xy_err_max_mm": 9.0,
        "h1_release_ee_z_err_max_mm": 6.5,
        "h1_max_sub_iters": 8,
        "stable_distinct_consecutive_sources": STABLE_DISTINCT_CONSECUTIVE_SOURCES,
        "stable_obj_speed_max_ms": STABLE_OBJ_SPEED_MAX_MS,
        "max_total_wait_ticks": MAX_EXTRA_WAIT_TICKS,
        "max_stale_wait_ticks": MAX_STALE_WAIT_TICKS,
        "move_arm_multi_drop_wait_min_repeat_age": 2,
        "stall_min_sub_iters": 2,
        "stall_ee_z_max_m": 0.548,
        "stall_dz_progress_max_m": 0.0020,
        "stall_cmd_min_downward_dz_m": -0.0020,
        "stall_xy_err_max_mm": 9.0,
    },
    "d3": {
        "common_max_recoveries": COMMON_MAX_RECOVERIES,
        "arm_border_dy_m": 0.165,
        "arm_border_dx_m": [0.360, 0.460],
        "heading_max_rad": 0.35,
        "base_dock_offset_m": 0.415,
        "parallel_dock_x_bounds_m": [-0.250, 0.015],
        "parallel_dock_y_bounds_m": [0.250, 1.350],
        "lstation_dock_x_bounds_m": [-0.650, 0.350],
        "lstation_dock_y_bounds_m": [-0.250, 0.265],
        "table_b_parallel_bounds_m": [0.37, 0.77, 0.66, 1.28],
        "table_b_lstation_bounds_m": [-0.46, 0.16, 0.62, 1.02],
        "table_b_z_bounds_m": [0.49, 0.56],
        "table_b_contact_z_max_m": 0.545,
        "extra_age_reach_shrink_m_per_tick": 0.004,
        "extra_age_reach_shrink_cap_m": 0.020,
        "extra_age_time_margin_s_per_tick": 0.10,
        "extra_age_time_margin_cap_s": 0.60,
        "t_arm_phys_s": 10.20,
        "t_base_1wp_phys_s": 11.20,
        "t_base_3wp_phys_s": 15.00,
        "t_base_second_walk_add_s": 2.50,
        "t_retract_verify_diag_s": 2.15,
        "claim_budget_role": "diagnostic_only",
    },
}

_PLACE_Z_M: float = 0.530
_H1_RELEASE_XY_ERR_MAX_MM: float = 9.0
_H1_RELEASE_EE_Z_ERR_MAX_MM: float = 6.5
_H1_MAX_SUB_ITERS: int = 8
_D2_STALL_MIN_SUB_ITERS: int = 2
_D2_STALL_EE_Z_MAX_M: float = 0.548
_D2_STALL_DZ_MAX_M: float = 0.0020
_D2_STALL_CMD_MIN_DOWNWARD_DZ_M: float = -0.0020
_D2_STALL_XY_ERR_MAX_MM: float = 9.0
_D2_MOVE_ARM_MULTI_DROP_WAIT_MIN_REPEAT_AGE: int = 2

_H_ARM_BORDER_DY: float = 0.165
_H_ARM_BORDER_DX_MIN: float = 0.360
_H_ARM_BORDER_DX_MAX: float = 0.460
_HEADING_MAX_RAD: float = 0.35
_BASE_DOCK_OFFSET: float = 0.415
_EXTRA_REACH_SHRINK_PER_TICK: float = 0.004
_EXTRA_REACH_SHRINK_CAP: float = 0.020
_EXTRA_TIME_MARGIN_PER_TICK: float = 0.10
_EXTRA_TIME_MARGIN_CAP: float = 0.60
_T_ARM_PHYS_S: float = 10.20
_T_BASE_1WP_PHYS_S: float = 11.20
_T_BASE_3WP_PHYS_S: float = 15.00
_T_BASE_SECOND_WALK_ADD_S: float = 2.50
_T_RETRACT_VERIFY_DIAG_S: float = 2.15


def _wrap_angle(a: float) -> float:
    return float((a + math.pi) % (2.0 * math.pi) - math.pi)


def _body_rel_xy(
    base_xy: tuple[float, float], base_yaw: float, target_xy: tuple[float, float]
) -> tuple[float, float]:
    dx = float(target_xy[0] - base_xy[0])
    dy = float(target_xy[1] - base_xy[1])
    c, s = math.cos(base_yaw), math.sin(base_yaw)
    return (c * dx + s * dy, -s * dx + c * dy)


def _dock_for_target(target_xy: tuple[float, float], station_yaw: float) -> tuple[float, float]:
    nx, ny = math.cos(station_yaw), math.sin(station_yaw)
    dx = float(target_xy[0]) - _BASE_DOCK_OFFSET * nx
    dy = float(target_xy[1]) - _BASE_DOCK_OFFSET * ny
    if abs(station_yaw) < 0.2:
        dx = min(dx, 0.010)
    elif abs(_wrap_angle(station_yaw - math.pi / 2.0)) < 0.2:
        dy = min(dy, 0.260)
    return (dx, dy)


def _table_b_bounds(station_yaw: float) -> tuple[float, float, float, float]:
    if abs(_wrap_angle(station_yaw - math.pi / 2.0)) < 0.2:
        return (-0.46, 0.16, 0.62, 1.02)
    return (0.37, 0.77, 0.66, 1.28)


def _on_table_b(
    obj_xyz: tuple[float, float, float],
    obj_support: int,
    station_yaw: float,
    *,
    z_max: float = 0.56,
) -> bool:
    x0, x1, y0, y1 = _table_b_bounds(station_yaw)
    return bool(
        (obj_support & 4) != 0
        and x0 <= obj_xyz[0] <= x1
        and y0 <= obj_xyz[1] <= y1
        and 0.49 <= obj_xyz[2] <= z_max
    )


def _dock_is_feasible(dock_xy: tuple[float, float], station_yaw: float) -> bool:
    dx, dy = dock_xy
    if abs(station_yaw) < 0.2:
        return (-0.250 <= dx <= 0.015) and (0.250 <= dy <= 1.350)
    if abs(_wrap_angle(station_yaw - math.pi / 2.0)) < 0.2:
        return (-0.650 <= dx <= 0.350) and (-0.250 <= dy <= 0.265)
    return False


def _coerce_view_or_none(view: Any) -> ChoiceViewV2 | None:
    """Validate ChoiceViewV2 strictly; reject v1 objects; allow duck-typed v2 supervisor views."""
    reject_legacy_v1_object(view)
    if isinstance(view, ChoiceViewV2):
        validate_choice_view_v2(view)
        return view
    # Support duck-typed v2 views from Codex common supervisor when required v2 fields exist
    required = (
        "phase",
        "row",
        "goal_xy",
        "goal_version",
        "remaining_ticks",
        "sub_iters",
        "attempts",
        "available",
    )
    if not all(hasattr(view, k) for k in required):
        return None
    vision_src = getattr(view, "vision_source_tick", getattr(view, "vision_tick", None))
    vision_upd = getattr(view, "vision_last_update_tick", None)
    if vision_upd is None:
        # Incomplete v2 vision clock contract -> safely fall back to frozen H1
        return None
    raw_hist = getattr(view, "d2_history", ())
    coerced_hist: list[D2SampleV2] = []
    for item in raw_hist:
        if isinstance(item, D2SampleV2):
            coerced_hist.append(item)
        else:
            # Incomplete sample schema cannot satisfy v2 distinct-source velocity/support history
            return None
    lad = getattr(view, "last_applied_descent", None)
    if lad is not None and not isinstance(lad, AppliedDescentRecordV2):
        return None
    coerced = ChoiceViewV2(
        phase=str(view.phase),
        row=tuple(float(v) for v in view.row),
        goal_xy=(float(view.goal_xy[0]), float(view.goal_xy[1])),
        goal_version=int(view.goal_version),
        vision_source_tick=None if vision_src is None else int(vision_src),
        vision_last_update_tick=None if vision_upd is None else int(vision_upd),
        previous=getattr(view, "previous", None),
        last_observed_active=getattr(view, "last_observed_active", None),
        remaining_ticks=int(view.remaining_ticks),
        sub_iters=int(view.sub_iters),
        attempts=int(view.attempts),
        wait_count=int(getattr(view, "wait_count", 0)),
        stale_wait_count=int(getattr(view, "stale_wait_count", 0)),
        first_wait_tick=getattr(view, "first_wait_tick", None),
        wait_elapsed_ticks=int(getattr(view, "wait_elapsed_ticks", 0)),
        available=tuple(str(a) for a in view.available),
        d2_history=tuple(coerced_hist),
        last_applied_descent=lad,
        last_cmd_tick=int(getattr(view, "last_cmd_tick", -100)),
        phase_enter_tick=int(getattr(view, "phase_enter_tick", 0)),
        h1_default_action=getattr(view, "h1_default_action", None),
        station_b_yaw_rad=float(getattr(view, "station_b_yaw_rad", 0.0)),
    )
    validate_choice_view_v2(coerced)
    return coerced


def _count_consecutive_distinct_stable_b(
    view: ChoiceViewV2,
    *,
    cur_tick: int,
    cur_obj_xyz: tuple[float, float, float],
    cur_obj_vel: tuple[float, float, float],
    cur_sup: int,
    cur_pad: int,
    cur_ee_z: float,
) -> int:
    """Count consecutive distinct usable B-support sources ending at cur_tick with ||v|| < 25 mm/s.

    STRICT anti-padding rules (R36A_G1 §A1.3):
      - Missing vision source -> breaks run (count = 0).
      - Repeated/dropped frame (vision_last_update_tick != sample.tick or duplicate source) -> breaks run.
      - Skipped tick gap (tick difference > 1) -> breaks run.
      - Any frame without Table B support or with speed >= 25 mm/s -> breaks run.
    """
    cur_usable = (
        view.vision_source_tick is not None
        and view.vision_last_update_tick is not None
        and view.vision_last_update_tick == cur_tick
    )
    cur_sample = D2SampleV2(
        tick=cur_tick,
        vision_source_tick=view.vision_source_tick,
        vision_last_update_tick=view.vision_last_update_tick,
        vision_usable=cur_usable,
        ee_z_m=cur_ee_z,
        obj_xyz_m=cur_obj_xyz,
        obj_vel_ms=cur_obj_vel,
        obj_support_est=cur_sup,
        pad_contacts_est=cur_pad,
        last_cmd_tick=view.last_cmd_tick,
    )
    # Filter causal history strictly to this placement round and earlier ticks
    prior = [s for s in view.d2_history if view.phase_enter_tick <= s.tick < cur_tick]
    # Deduplicate by tick keeping the last entry if ever repeated, sorted ascending
    by_tick: dict[int, D2SampleV2] = {s.tick: s for s in prior}
    by_tick[cur_tick] = cur_sample
    ordered = [by_tick[k] for k in sorted(by_tick)]

    seen_sources: set[int] = set()
    count = 0
    expected_tick = cur_tick
    for sample in reversed(ordered):
        if sample.tick != expected_tick:
            # Missing tick gap breaks consecutive streak
            break
        if (
            not sample.vision_usable
            or sample.vision_source_tick is None
            or sample.vision_last_update_tick is None
            or sample.vision_last_update_tick != sample.tick
        ):
            # Dropped or repeated frame breaks consecutive streak
            break
        if sample.vision_source_tick in seen_sources:
            # Same visual source tick cannot be counted twice
            break
        spd = math.sqrt(
            sample.obj_vel_ms[0] ** 2 + sample.obj_vel_ms[1] ** 2 + sample.obj_vel_ms[2] ** 2
        )
        if not _on_table_b(
            sample.obj_xyz_m,
            sample.obj_support_est,
            view.station_b_yaw_rad,
            z_max=0.545,
        ):
            break
        if spd >= STABLE_OBJ_SPEED_MAX_MS:
            break
        seen_sources.add(sample.vision_source_tick)
        count += 1
        expected_tick -= 1
    return count


def _evaluate_descent_progress(
    view: ChoiceViewV2, *, cur_tick: int, cur_epoch: int, cur_ee_z: float
) -> tuple[bool, float | None]:
    """Verify whether the last DESCEND_PLACE command has valid applied origin evidence."""
    lad = view.last_applied_descent
    if lad is None:
        return False, None
    if lad.status not in ("applied", "accepted"):
        return False, None
    if lad.epoch != cur_epoch or lad.goal_version != view.goal_version:
        return False, None
    if lad.sent_tick < view.phase_enter_tick or lad.sent_tick >= cur_tick:
        return False, None
    if lad.target_ref_dz_m > _D2_STALL_CMD_MIN_DOWNWARD_DZ_M:
        return False, None
    return True, (lad.start_ee_z_m - cur_ee_z) * 1000.0


def _make_fallback_diag(
    *,
    mode: str,
    phase: str,
    tick: int,
    reason: str,
    release_class: str = "none",
    d2_state: str = "NA",
    st6: int = 0,
    total_age: int | None = None,
    rep_age: int | None = None,
    wait_elapsed: int = 0,
    wait_count: int = 0,
    stale_wait_count: int = 0,
    prog_known: bool = False,
    dz_mm: float | None = None,
    d3_diags: tuple[ActionBudgetDiagV2, ...] = (),
) -> SelectorDiagnosticsV2:
    return SelectorDiagnosticsV2(
        action="H1",
        mode=mode,
        phase=phase,
        tick=tick,
        reason=reason,
        release_class=release_class,
        d2_contact_state=d2_state,
        distinct_stable_b_sources=st6,
        vision_total_age_ticks=total_age,
        vision_repeat_age_ticks=rep_age,
        wait_elapsed_ticks=wait_elapsed,
        wait_count=wait_count,
        stale_wait_count=stale_wait_count,
        descent_progress_known=prog_known,
        descent_dz_mm=dz_mm,
        d3_action_diags=d3_diags,
    )


def _select_core(
    raw_view: Any, *, enable_d2: bool, enable_d3: bool, mode_name: str
) -> SelectorDiagnosticsV2:
    """Single unified deterministic decision engine for H2_full, H2_D2_only, H2_D3_only."""
    view = _coerce_view_or_none(raw_view)
    if view is None:
        return _make_fallback_diag(
            mode=mode_name,
            phase=str(getattr(raw_view, "phase", "UNKNOWN")),
            tick=int(round(float(getattr(raw_view, "row", (0.0,))[0]))),
            reason="incomplete_v2_observation_fallback_h1",
        )

    row = view.row
    t = int(round(row[0]))
    sim_t = float(row[1])
    proprio_t = float(row[2])
    mode = int(round(row[4]))
    epoch = int(round(row[5]))
    safety_stopped = row[29] > 0.5
    arm_busy = row[7] > 0.5
    walk_busy = row[38] > 0.5

    total_age = None if view.vision_source_tick is None else (t - view.vision_source_tick)
    rep_age = None if view.vision_last_update_tick is None else (t - view.vision_last_update_tick)
    wait_elapsed = 0 if view.first_wait_tick is None else (t - view.first_wait_tick)

    # Hard common safety, deadline, mode, and 25 ms proprioception gates
    if (
        t >= DEADLINE_TICK
        or safety_stopped
        or mode != 2
        or (sim_t - proprio_t) > PROPRIO_STALE_GATE_S
    ):
        return _make_fallback_diag(
            mode=mode_name,
            phase=view.phase,
            tick=t,
            reason="common_gate_inactive_fallback_h1",
            total_age=total_age,
            rep_age=rep_age,
            wait_elapsed=wait_elapsed,
            wait_count=view.wait_count,
            stale_wait_count=view.stale_wait_count,
        )

    ee_xyz = (float(row[8]), float(row[9]), float(row[10]))
    base_xy = (float(row[15]), float(row[16]))
    base_yaw = float(row[42])
    obj_xyz = (float(row[30]), float(row[31]), float(row[32]))
    obj_vel = (float(row[33]), float(row[34]), float(row[35]))
    obj_spd = math.sqrt(obj_vel[0] ** 2 + obj_vel[1] ** 2 + obj_vel[2] ** 2)
    pad_contacts = int(round(row[36]))
    obj_support = int(round(row[37]))
    t_rem_s = view.remaining_ticks * 0.01

    # ------------------------------------------------------------------
    # D2: Pre-Release Contact Stability & Unified 18-Tick Wait Budget
    # ------------------------------------------------------------------
    if view.phase == "DESCEND_PLACE":
        if not enable_d2:
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d2_disabled_passthrough_h1",
                total_age=total_age,
                rep_age=rep_age,
                wait_elapsed=wait_elapsed,
                wait_count=view.wait_count,
                stale_wait_count=view.stale_wait_count,
            )
        if arm_busy or walk_busy:
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="robot_busy_passthrough_h1",
                total_age=total_age,
                rep_age=rep_age,
                wait_elapsed=wait_elapsed,
                wait_count=view.wait_count,
                stale_wait_count=view.stale_wait_count,
            )

        xy_err_mm = math.hypot(obj_xyz[0] - view.goal_xy[0], obj_xyz[1] - view.goal_xy[1]) * 1000.0
        ee_z_err_mm = abs(ee_xyz[2] - _PLACE_Z_M) * 1000.0
        if view.h1_default_action is not None:
            h1_would_release = view.h1_default_action == "RELEASE"
        else:
            h1_would_release = (
                xy_err_mm <= _H1_RELEASE_XY_ERR_MAX_MM
                and ee_z_err_mm <= _H1_RELEASE_EE_Z_ERR_MAX_MM
            ) or (view.sub_iters >= _H1_MAX_SUB_ITERS)

        st6 = _count_consecutive_distinct_stable_b(
            view,
            cur_tick=t,
            cur_obj_xyz=obj_xyz,
            cur_obj_vel=obj_vel,
            cur_sup=obj_support,
            cur_pad=pad_contacts,
            cur_ee_z=ee_xyz[2],
        )
        prog_known, dz_mm = _evaluate_descent_progress(
            view, cur_tick=t, cur_epoch=epoch, cur_ee_z=ee_xyz[2]
        )

        # Classify explicit 4-state contact status
        on_b_now = _on_table_b(obj_xyz, obj_support, view.station_b_yaw_rad, z_max=0.545)
        if not on_b_now:
            contact_state = "AIRBORNE"
        elif st6 < STABLE_DISTINCT_CONSECUTIVE_SOURCES or obj_spd >= STABLE_OBJ_SPEED_MAX_MS:
            contact_state = "FIRST_TOUCH_OR_UNSETTLED"
        elif (
            prog_known
            and dz_mm is not None
            and dz_mm < (_D2_STALL_DZ_MAX_M * 1000.0)
            and ee_xyz[2] <= _D2_STALL_EE_Z_MAX_M
        ):
            contact_state = "VERTICAL_STALL_ON_TABLE"
        else:
            contact_state = "SUSTAINED_SUPPORT_MOVING"

        can_wait_total = (
            "WAIT" in view.available
            and wait_elapsed < MAX_EXTRA_WAIT_TICKS
            and view.wait_count < MAX_EXTRA_WAIT_TICKS
        )
        can_wait_stale = can_wait_total and view.stale_wait_count < MAX_STALE_WAIT_TICKS

        # Check stale/missing vision first (separate 8-tick cap inside 18-tick total window)
        vision_missing = view.vision_source_tick is None or rep_age is None
        vision_stale_for_release = vision_missing or (rep_age is not None and rep_age >= 1)
        vision_multi_drop = vision_missing or (
            rep_age is not None and rep_age >= _D2_MOVE_ARM_MULTI_DROP_WAIT_MIN_REPEAT_AGE
        )

        if (h1_would_release and vision_stale_for_release) or (
            not h1_would_release and vision_multi_drop
        ):
            if can_wait_stale:
                return SelectorDiagnosticsV2(
                    action="WAIT",
                    mode=mode_name,
                    phase=view.phase,
                    tick=t,
                    reason=(
                        "d2_wait_stale_vision_missing"
                        if vision_missing
                        else f"d2_wait_stale_vision_rep_age_{rep_age}"
                    ),
                    release_class="none",
                    d2_contact_state=contact_state,
                    distinct_stable_b_sources=st6,
                    vision_total_age_ticks=total_age,
                    vision_repeat_age_ticks=rep_age,
                    wait_elapsed_ticks=wait_elapsed,
                    wait_count=view.wait_count,
                    stale_wait_count=view.stale_wait_count,
                    descent_progress_known=prog_known,
                    descent_dz_mm=dz_mm,
                )
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d2_stale_wait_budget_exhausted_fallback_h1",
                release_class="inherited_h1_release" if h1_would_release else "none",
                d2_state=contact_state,
                st6=st6,
                total_age=total_age,
                rep_age=rep_age,
                wait_elapsed=wait_elapsed,
                wait_count=view.wait_count,
                stale_wait_count=view.stale_wait_count,
                prog_known=prog_known,
                dz_mm=dz_mm,
            )

        # Branch 1: Frozen H1 wants to RELEASE -> verify contact stability; wait if unsettled/airborne
        if h1_would_release:
            if contact_state in ("AIRBORNE", "FIRST_TOUCH_OR_UNSETTLED"):
                if can_wait_total:
                    return SelectorDiagnosticsV2(
                        action="WAIT",
                        mode=mode_name,
                        phase=view.phase,
                        tick=t,
                        reason=(
                            "d2_wait_airborne_block_h1_release"
                            if contact_state == "AIRBORNE"
                            else f"d2_wait_contact_settle_st6_{st6}_of_6"
                        ),
                        release_class="none",
                        d2_contact_state=contact_state,
                        distinct_stable_b_sources=st6,
                        vision_total_age_ticks=total_age,
                        vision_repeat_age_ticks=rep_age,
                        wait_elapsed_ticks=wait_elapsed,
                        wait_count=view.wait_count,
                        stale_wait_count=view.stale_wait_count,
                        descent_progress_known=prog_known,
                        descent_dz_mm=dz_mm,
                    )
                return _make_fallback_diag(
                    mode=mode_name,
                    phase=view.phase,
                    tick=t,
                    reason=(
                        "d2_wait_budget_exhausted_airborne_fallback_h1"
                        if contact_state == "AIRBORNE"
                        else "d2_wait_budget_exhausted_unsettled_fallback_h1"
                    ),
                    release_class="inherited_h1_release",
                    d2_state=contact_state,
                    st6=st6,
                    total_age=total_age,
                    rep_age=rep_age,
                    wait_elapsed=wait_elapsed,
                    wait_count=view.wait_count,
                    stale_wait_count=view.stale_wait_count,
                    prog_known=prog_known,
                    dz_mm=dz_mm,
                )
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d2_confirmed_stable_inherit_h1_release",
                release_class="inherited_h1_release",
                d2_state=contact_state,
                st6=st6,
                total_age=total_age,
                rep_age=rep_age,
                wait_elapsed=wait_elapsed,
                wait_count=view.wait_count,
                stale_wait_count=view.stale_wait_count,
                prog_known=prog_known,
                dz_mm=dz_mm,
            )

        # Branch 2: Frozen H1 would MOVE_ARM -> check H2 early stall release (NEVER if AIRBORNE!)
        if (
            contact_state == "VERTICAL_STALL_ON_TABLE"
            and view.sub_iters >= _D2_STALL_MIN_SUB_ITERS
            and xy_err_mm <= _D2_STALL_XY_ERR_MAX_MM
            and rep_age == 0
            and "RELEASE" in view.available
        ):
            return SelectorDiagnosticsV2(
                action="RELEASE",
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason=f"d2_early_release_vertical_stall_dz_{dz_mm:.2f}mm_st6_{st6}",
                release_class="h2_early_stall_release",
                d2_contact_state=contact_state,
                distinct_stable_b_sources=st6,
                vision_total_age_ticks=total_age,
                vision_repeat_age_ticks=rep_age,
                wait_elapsed_ticks=wait_elapsed,
                wait_count=view.wait_count,
                stale_wait_count=view.stale_wait_count,
                descent_progress_known=prog_known,
                descent_dz_mm=dz_mm,
            )

        return _make_fallback_diag(
            mode=mode_name,
            phase=view.phase,
            tick=t,
            reason="d2_continue_frozen_h1_descent",
            release_class="none",
            d2_state=contact_state,
            st6=st6,
            total_age=total_age,
            rep_age=rep_age,
            wait_elapsed=wait_elapsed,
            wait_count=view.wait_count,
            stale_wait_count=view.stale_wait_count,
            prog_known=prog_known,
            dz_mm=dz_mm,
        )

    # ------------------------------------------------------------------
    # D3: Post-Release Recovery Eligibility, Reach Envelope & Budgets
    # ------------------------------------------------------------------
    if view.phase == "VERIFY_TERMINAL":
        if not enable_d3:
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d3_disabled_passthrough_h1",
                total_age=total_age,
                rep_age=rep_age,
            )
        # Strict common D3 eligibility: ungrasped, supported on Table B, not airborne/floor, retries left
        if view.attempts >= COMMON_MAX_RECOVERIES:
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d3_attempts_exhausted_fallback_h1",
                total_age=total_age,
                rep_age=rep_age,
            )
        if pad_contacts != 0:
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d3_pad_contact_nonzero_fallback_h1",
                total_age=total_age,
                rep_age=rep_age,
            )
        if (obj_support & 2) != 0 or obj_xyz[2] < 0.45:
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d3_floor_drop_fallback_h1",
                total_age=total_age,
                rep_age=rep_age,
            )
        if not _on_table_b(obj_xyz, obj_support, view.station_b_yaw_rad, z_max=0.56):
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d3_not_supported_on_table_b_fallback_h1",
                total_age=total_age,
                rep_age=rep_age,
            )
        if view.vision_source_tick is None or rep_age is None:
            return _make_fallback_diag(
                mode=mode_name,
                phase=view.phase,
                tick=t,
                reason="d3_missing_vision_fallback_h1",
                total_age=total_age,
                rep_age=rep_age,
            )

        # Uncertainty adjustment driven ONLY by extra drop/repeat age (nominal 3+0 -> 0 extra penalty!)
        extra_age = max(0, rep_age)
        shrink_m = min(_EXTRA_REACH_SHRINK_CAP, _EXTRA_REACH_SHRINK_PER_TICK * extra_age)
        extra_t_s = min(_EXTRA_TIME_MARGIN_CAP, _EXTRA_TIME_MARGIN_PER_TICK * extra_age)

        dx_b, dy_b = _body_rel_xy(base_xy, base_yaw, (obj_xyz[0], obj_xyz[1]))
        dyaw = abs(_wrap_angle(view.station_b_yaw_rad - base_yaw))
        heading_ok = dyaw <= _HEADING_MAX_RAD

        eff_dy_max = _H_ARM_BORDER_DY - shrink_m
        eff_dx_min = _H_ARM_BORDER_DX_MIN + 0.5 * shrink_m
        eff_dx_max = _H_ARM_BORDER_DX_MAX - 0.5 * shrink_m
        arm_geom_ok = (
            heading_ok and (abs(dy_b) <= eff_dy_max) and (eff_dx_min <= dx_b <= eff_dx_max)
        )

        t_arm_phys = round(_T_ARM_PHYS_S + extra_t_s, 4)
        t_arm_claim = round(t_arm_phys + _T_RETRACT_VERIFY_DIAG_S, 4)
        arm_phys_margin = round(t_rem_s - t_arm_phys, 4)
        arm_claim_margin = round(t_rem_s - t_arm_claim, 4)
        if "ARM" not in view.available:
            arm_ok, arm_rej = False, "action_unavailable"
        elif not heading_ok:
            arm_ok, arm_rej = False, f"heading_mismatch_{dyaw:.3f}rad"
        elif not arm_geom_ok:
            arm_ok, arm_rej = (
                False,
                f"outside_arm_envelope_dx_{dx_b:.4f}_dy_{dy_b:+.4f}_eff_dy_{eff_dy_max:.4f}",
            )
        elif t_rem_s < t_arm_phys:
            arm_ok, arm_rej = (
                False,
                f"insufficient_phys_budget_trem_{t_rem_s:.2f}_lt_{t_arm_phys:.2f}",
            )
        else:
            arm_ok, arm_rej = True, "ok"

        dock_xy = _dock_for_target((obj_xyz[0], obj_xyz[1]), view.station_b_yaw_rad)
        dock_ok = _dock_is_feasible(dock_xy, view.station_b_yaw_rad)
        dist_y = abs(dock_xy[1] - base_xy[1])
        is_3wp = abs(view.station_b_yaw_rad) >= 0.2 or dist_y > 0.08 or base_xy[0] > 0.03
        slot_dx_b, slot_dy_b = _body_rel_xy(dock_xy, view.station_b_yaw_rad, view.goal_xy)
        needs_2nd_walk = (
            abs(slot_dy_b) > _H_ARM_BORDER_DY
            or slot_dx_b < _H_ARM_BORDER_DX_MIN
            or slot_dx_b > _H_ARM_BORDER_DX_MAX
        )
        base_core_s = _T_BASE_3WP_PHYS_S if is_3wp else _T_BASE_1WP_PHYS_S
        t_base_phys = round(
            base_core_s + (_T_BASE_SECOND_WALK_ADD_S if needs_2nd_walk else 0.0) + extra_t_s, 4
        )
        t_base_claim = round(t_base_phys + _T_RETRACT_VERIFY_DIAG_S, 4)
        base_phys_margin = round(t_rem_s - t_base_phys, 4)
        base_claim_margin = round(t_rem_s - t_base_claim, 4)
        if "BASE" not in view.available:
            base_ok, base_rej = False, "action_unavailable"
        elif not dock_ok:
            base_ok, base_rej = False, f"dock_infeasible_{dock_xy[0]:.3f}_{dock_xy[1]:.3f}"
        elif t_rem_s < t_base_phys:
            base_ok, base_rej = (
                False,
                f"insufficient_phys_budget_trem_{t_rem_s:.2f}_lt_{t_base_phys:.2f}",
            )
        else:
            base_ok, base_rej = True, "ok"

        hold_ok = "HOLD" in view.available
        d3_diags = (
            ActionBudgetDiagV2(
                action="ARM",
                eligible=arm_ok,
                phys_budget_s=t_arm_phys,
                phys_margin_s=arm_phys_margin,
                claim_budget_s=t_arm_claim,
                claim_margin_s=arm_claim_margin,
                claim_budget_role="diagnostic_only",
                rejection_reason=arm_rej,
            ),
            ActionBudgetDiagV2(
                action="BASE",
                eligible=base_ok,
                phys_budget_s=t_base_phys,
                phys_margin_s=base_phys_margin,
                claim_budget_s=t_base_claim,
                claim_margin_s=base_claim_margin,
                claim_budget_role="diagnostic_only",
                rejection_reason=base_rej,
            ),
            ActionBudgetDiagV2(
                action="HOLD",
                eligible=hold_ok,
                phys_budget_s=0.0,
                phys_margin_s=round(t_rem_s, 4),
                claim_budget_s=None,
                claim_margin_s=None,
                claim_budget_role="diagnostic_only",
                rejection_reason="ok" if hold_ok else "action_unavailable",
            ),
        )

        if arm_ok:
            chosen = "ARM"
            reason = (
                f"d3_arm_phys_ok_margin_{arm_phys_margin:+.2f}s_claimdiag_{arm_claim_margin:+.2f}s"
            )
        elif base_ok:
            chosen = "BASE"
            reason = f"d3_base_phys_ok_margin_{base_phys_margin:+.2f}s_claimdiag_{base_claim_margin:+.2f}s"
        elif hold_ok:
            chosen = "HOLD"
            reason = f"d3_safe_hold_arm({arm_rej})_base({base_rej})"
        else:
            chosen = "H1"
            reason = "d3_no_override_available_fallback_h1"

        return SelectorDiagnosticsV2(
            action=chosen,
            mode=mode_name,
            phase=view.phase,
            tick=t,
            reason=reason,
            release_class="none",
            d2_contact_state="NA",
            distinct_stable_b_sources=0,
            vision_total_age_ticks=total_age,
            vision_repeat_age_ticks=rep_age,
            wait_elapsed_ticks=0,
            wait_count=0,
            stale_wait_count=0,
            descent_progress_known=False,
            descent_dz_mm=None,
            d3_action_diags=d3_diags,
        )

    # All other phases strictly delegate to frozen H1
    return _make_fallback_diag(
        mode=mode_name,
        phase=view.phase,
        tick=t,
        reason="non_d2_d3_phase_passthrough_h1",
        total_age=total_age,
        rep_age=rep_age,
    )


# ---------------------------------------------------------------------------
# Exported Pure Top-Level Module Functions (NO closures, NO defaults!)
# ---------------------------------------------------------------------------


def select(view: ChoiceViewV2) -> str:
    """Default pure H2_full selector (compatible with H2Plugin.validate)."""
    out = _select_core(view, enable_d2=True, enable_d3=True, mode_name="H2_full").action
    assert out in ALLOWED_ACTIONS
    return out


def select_h2_full(view: ChoiceViewV2) -> str:
    """Pure H2_full (D2 + D3) selector (compatible with H2Plugin.validate)."""
    out = _select_core(view, enable_d2=True, enable_d3=True, mode_name="H2_full").action
    assert out in ALLOWED_ACTIONS
    return out


def select_h2_d2_only(view: ChoiceViewV2) -> str:
    """Pure H2_D2_only ablation selector (compatible with H2Plugin.validate)."""
    out = _select_core(view, enable_d2=True, enable_d3=False, mode_name="H2_D2_only").action
    assert out in ALLOWED_ACTIONS
    return out


def select_h2_d3_only(view: ChoiceViewV2) -> str:
    """Pure H2_D3_only ablation selector (compatible with H2Plugin.validate)."""
    out = _select_core(view, enable_d2=False, enable_d3=True, mode_name="H2_D3_only").action
    assert out in ALLOWED_ACTIONS
    return out


def diagnose_h2_full(view: ChoiceViewV2) -> SelectorDiagnosticsV2:
    """Read-only diagnostics for H2_full."""
    return _select_core(view, enable_d2=True, enable_d3=True, mode_name="H2_full")


def diagnose_h2_d2_only(view: ChoiceViewV2) -> SelectorDiagnosticsV2:
    """Read-only diagnostics for H2_D2_only."""
    return _select_core(view, enable_d2=True, enable_d3=False, mode_name="H2_D2_only")


def diagnose_h2_d3_only(view: ChoiceViewV2) -> SelectorDiagnosticsV2:
    """Read-only diagnostics for H2_D3_only."""
    return _select_core(view, enable_d2=False, enable_d3=True, mode_name="H2_D3_only")
