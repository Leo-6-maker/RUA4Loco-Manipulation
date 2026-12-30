"""Reference-windup-aware grasp safety guard (WG).

Purely deployable kinematics and closed-loop command-to-motion lag tracking.
No simulator access, no ground truth, no controller changes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Exact static table bounding boxes in millimetres from scene_two_station.xml:
#   table_a: pos=(0.570, -0.070, 0.250), size=(0.180, 0.290, 0.250)
#   table_b: pos=(0.570,  0.970, 0.250), size=(0.180, 0.290, 0.250)
TABLE_A_BOX = ((390.0, 750.0), (-360.0, 220.0), (0.0, 500.0))
TABLE_B_BOX = ((390.0, 750.0), (680.0, 1260.0), (0.0, 500.0))

# Physical first-principles thresholds frozen in research/r40/PROTOCOL.md
MIN_CONFIRMED_DOWN = 3
WINDUP_DEBT_TRIGGER_MM = 90.0
PROJECTED_DEBT_TRIGGER_MM = 100.0
STALL_PROGRESS_MM = 2.5
WRIST_HAZARD_MM = 28.0
GRASPABLE_Z_ABOVE_TARGET_MM = 12.0
GRASPABLE_XY_ERR_MM = 15.0


@dataclass(frozen=True, slots=True)
class WindupMetrics:
    n_confirmed_down: int
    cum_down_mm: float
    tcp_drop_mm: float
    windup_debt_mm: float
    projected_debt_mm: float
    last_progress_mm: float
    wrist_clear_mm: float | None
    xy_err_mm: float
    z_above_target_mm: float
    proposed_dz_mm: float


def wrist_lower_box(
    tcp: tuple[float, float, float] | list[float],
    xyzw: tuple[float, float, float, float] | list[float],
    box: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
) -> float | None:
    """Conservative x5_link6 capsule clearance to a table AABB (mm).

    Identical formulation to research.r37.choice.wrist_lower (30 mm capsule
    radius, 1.5 mm sampling margin), parameterized for Table A or Table B.
    """
    x, y, z, w = xyzw
    if not math.isclose(math.hypot(x, y, z, w), 1.0, abs_tol=1e-7):
        return None
    col_x = (1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y + w * z), 2.0 * (x * z - w * y))
    col_z = (2.0 * (x * z + w * y), 2.0 * (y * z - w * x), 1.0 - 2.0 * (x * x + y * y))
    start = [p * 1000.0 - 142.4 * u - 0.1057 * v for p, u, v in zip(tcp, col_x, col_z, strict=True)]

    def distance(i: int) -> float:
        return math.hypot(
            *(
                max(lo - r, 0.0, r - hi)
                for r, (lo, hi) in zip(
                    (a + 3.0 * i * d for a, d in zip(start, col_x, strict=True)),
                    box,
                    strict=True,
                )
            )
        )

    return min(map(distance, range(31))) - 30.0 - 1.5


def evaluate_grasp_windup(
    *,
    tcp: tuple[float, float, float],
    xyzw: tuple[float, float, float, float],
    grasp_xy: tuple[float, float],
    grasp_z: float,
    table_box: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
    start_z: float,
    prev_z: float,
    confirmed_down_dz: tuple[float, ...],
    proposed_dz: float,
) -> WindupMetrics:
    """Compute deployable closed-loop reference windup metrics for grasp descent."""
    cum_down_mm = -1000.0 * math.fsum(confirmed_down_dz)
    tcp_drop_mm = 1000.0 * (start_z - tcp[2])
    windup_debt_mm = cum_down_mm - tcp_drop_mm
    proposed_dz_mm = 1000.0 * proposed_dz
    projected_debt_mm = windup_debt_mm - proposed_dz_mm
    last_progress_mm = 1000.0 * (prev_z - tcp[2])
    wrist_clear_mm = wrist_lower_box(tcp, xyzw, table_box)
    xy_err_mm = 1000.0 * math.hypot(tcp[0] - grasp_xy[0], tcp[1] - grasp_xy[1])
    z_above_target_mm = 1000.0 * (tcp[2] - grasp_z)
    return WindupMetrics(
        n_confirmed_down=len(confirmed_down_dz),
        cum_down_mm=cum_down_mm,
        tcp_drop_mm=tcp_drop_mm,
        windup_debt_mm=windup_debt_mm,
        projected_debt_mm=projected_debt_mm,
        last_progress_mm=last_progress_mm,
        wrist_clear_mm=wrist_clear_mm,
        xy_err_mm=xy_err_mm,
        z_above_target_mm=z_above_target_mm,
        proposed_dz_mm=proposed_dz_mm,
    )


def decide_windup_action(metrics: WindupMetrics) -> str:
    """Pure deterministic windup guard decision.

    Returns:
      - "KEEP": normal descent may proceed.
      - "CLOSE_GRIP": descent is stalled under dangerous reference windup while
        the gripper is already aligned within the graspable cube envelope; stop
        winding up the reference and close the gripper immediately.
      - "SAFE_ABORT": descent is stalled under dangerous reference windup and
        approaching the table, but not safely aligned to grasp.
    """
    if metrics.proposed_dz_mm >= 0.0:
        return "KEEP"
    if metrics.n_confirmed_down < MIN_CONFIRMED_DOWN:
        return "KEEP"
    if metrics.last_progress_mm > STALL_PROGRESS_MM:
        return "KEEP"
    if (
        metrics.windup_debt_mm < WINDUP_DEBT_TRIGGER_MM
        or metrics.projected_debt_mm < PROJECTED_DEBT_TRIGGER_MM
    ):
        return "KEEP"
    if metrics.wrist_clear_mm is None or metrics.wrist_clear_mm > WRIST_HAZARD_MM:
        return "KEEP"
    if (
        metrics.z_above_target_mm <= GRASPABLE_Z_ABOVE_TARGET_MM
        and metrics.xy_err_mm <= GRASPABLE_XY_ERR_MM
    ):
        return "CLOSE_GRIP"
    return "SAFE_ABORT"
