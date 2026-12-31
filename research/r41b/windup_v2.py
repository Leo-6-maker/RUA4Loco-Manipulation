"""WG v2: Reference-windup guard with active safe-retract-before-OP_RELEASE.

Fixes two empirical failure/near-miss boundaries from R40 (130 cells) + R41-A (5 cells):
  1. R41A_A03 post-OP_RELEASE gravity-sag collision: NEVER emit bare OP_RELEASE at
     low table clearance; SAFE_RETRACT_ABORT first lifts +85 mm in active mode=2
     until wrist clearance >= 70 mm before issuing OP_RELEASE.
  2. R40A1_06 (0.311 mm) & R40H2_18 (2.30 mm) near-misses: adds critical low-wrist /
     high-projected-windup trigger (debt >= 84 mm, projected >= 98 mm, and either
     stalled progress <= 2.5 mm or wrist <= 19 mm) while leaving all safe >= 5.3 mm
     descents (projected <= 94.7 mm) untouched.
"""

from __future__ import annotations

from research.r40 import windup

# Calibrated from 434 real windup evaluations across R40 (130) + R41-A (5) cells
WINDUP_DEBT_V2_MM = 84.0
PROJECTED_DEBT_V2_MM = 98.0
STALL_PROGRESS_V2_MM = 2.5
CRITICAL_WRIST_V2_MM = 19.0
MAX_WRIST_TRIGGER_V2_MM = 28.0

# Active mode=2 safe-retract parameters before OP_RELEASE (beats 27.4 mm HOLD sag)
SAFE_RETRACT_MIN_WRIST_MM = 70.0
SAFE_RETRACT_DZ_M = 0.085
SAFE_RETRACT_DUR_S = 0.78
SAFE_RETRACT_MAX_STEPS = 2


def decide_windup_v2(m: windup.WindupMetrics) -> str:
    """Return 'KEEP', 'CLOSE_GRIP', or 'SAFE_RETRACT_ABORT' from deployable metrics."""
    if m.n_confirmed_down < windup.MIN_CONFIRMED_DOWN:
        return "KEEP"
    if m.proposed_dz_mm >= -2.0:
        return "KEEP"
    wrist_ok_range = m.wrist_clear_mm is None or m.wrist_clear_mm <= MAX_WRIST_TRIGGER_V2_MM
    high_windup = (
        m.windup_debt_mm >= WINDUP_DEBT_V2_MM
        and m.projected_debt_mm >= PROJECTED_DEBT_V2_MM
        and wrist_ok_range
    )
    stalled = m.last_progress_mm <= STALL_PROGRESS_V2_MM
    low_wrist = m.wrist_clear_mm is not None and m.wrist_clear_mm <= CRITICAL_WRIST_V2_MM
    if not (high_windup and (stalled or low_wrist)):
        return "KEEP"
    if (
        m.xy_err_mm <= windup.GRASPABLE_XY_ERR_MM
        and m.z_above_target_mm <= windup.GRASPABLE_Z_ABOVE_TARGET_MM
    ):
        return "CLOSE_GRIP"
    return "SAFE_RETRACT_ABORT"
