"""Coupled Dual-Envelope Recovery Docking (CD) for Table B recovery.

When a Table B disturbance pushes the cube outside the static arm reach envelope
(|dy| > 165 mm), standard uncoupled docking places the base directly in front of
grasp_xy, pushing slot_b outside +-165 mm and forcing a second 3.24 s base walk.

Coupled docking places the base in the intersection of both reach envelopes
whenever both grasp_xy and place_xy fit with safety margin for base walk tolerance
(32 mm), cutting Table B BASE recovery from two walks (~17 s) to one (~12.8 s).
"""

from __future__ import annotations

from dataclasses import dataclass

# Frozen H1 arm borderline envelope is |dy| <= 165 mm, dx in [360, 460] mm.
# Base walk stopping tolerance is 32 mm, so we require >= 30 mm Y margin and
# >= 15-20 mm X margin for BOTH grasp_xy and place_xy.
BASE_DOCK_OFFSET = 0.415
MAX_DOCK_X = 0.010
SAFE_HALF_DY = 0.135
SAFE_DX_MIN = 0.380
SAFE_DX_MAX = 0.445

# Calibrated physical time-feasibility budget for single-dock coupled BASE recovery.
# Uncoupled H1 BASE needs 15.5 s (two walks = 7.14 s); removing the 2nd walk
# (~3.24 s) + shorter Y strafe reduces single-dock BASE requirement to ~12.8 s.
T_COUPLED_BASE_H1 = 12.8
T_COUPLED_BASE_REC = 12.0


@dataclass(frozen=True, slots=True)
class CoupledDock:
    dock_x: float
    dock_y: float
    dx_grasp_mm: float
    dy_grasp_mm: float
    dx_place_mm: float
    dy_place_mm: float
    single_walk_budget_s: float = T_COUPLED_BASE_H1
    rec_budget_s: float = T_COUPLED_BASE_REC


def coupled_table_b_dock(
    grasp_xy: tuple[float, float],
    place_xy: tuple[float, float],
    station_b_yaw: float,
) -> CoupledDock | None:
    """Return a single shared-envelope dock for parallel Table B recovery, or None."""
    if abs(station_b_yaw) >= 0.2:
        return None
    gx, gy = float(grasp_xy[0]), float(grasp_xy[1])
    px, py = float(place_xy[0]), float(place_xy[1])
    mid_x = 0.5 * (gx + px)
    mid_y = 0.5 * (gy + py)
    dock_x = min(MAX_DOCK_X, mid_x - BASE_DOCK_OFFSET)
    dock_y = mid_y

    dx_g = gx - dock_x
    dy_g = gy - dock_y
    dx_p = px - dock_x
    dy_p = py - dock_y

    if not (
        abs(dy_g) <= SAFE_HALF_DY
        and abs(dy_p) <= SAFE_HALF_DY
        and SAFE_DX_MIN <= dx_g <= SAFE_DX_MAX
        and SAFE_DX_MIN <= dx_p <= SAFE_DX_MAX
    ):
        return None

    return CoupledDock(
        dock_x=dock_x,
        dock_y=dock_y,
        dx_grasp_mm=1000.0 * dx_g,
        dy_grasp_mm=1000.0 * dy_g,
        dx_place_mm=1000.0 * dx_p,
        dy_place_mm=1000.0 * dy_p,
    )
