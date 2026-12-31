"""Multi-modal grasp-hold cross-verification (PD) and waypoint skill handoff (WH).

Pure deployable Execution Harness mechanisms discovered directly from R40 40H1
sealed physical failures (R40H1_07, R40H1_12 phantom drops; R40H1_10 air-waypoint lag):
  - PD: Cross-verifies frozen VisionStream's single binary pad_contacts_proxy against
    three independent deployable channels (jaw force >= 5 N, jaw opening in [8, 36] mm
    covering sideways 44 mm cube grips, and elevated camera cube pose moving with TCP).
    Never modifies frozen VisionStream or uses ground truth.
  - WH: Transitions free-space clearance waypoints (PRE_PLACE, REGRASP_B_PRE) directly
    to descent once TCP is safely high above the table (z >= 595 mm) and horizontally
    aligned within descent capture radius (<= 22 mm for PRE_PLACE, <= 18 mm for
    REGRASP_B_PRE), eliminating 1.5-2.5 s of wasted mid-air micro-polishing.
"""

from __future__ import annotations

import math

# PD thresholds (pure deployable FEED proprioception + noisy vision)
PD_MIN_GRIP_FORCE_N = 5.0
PD_MIN_JAW_M = 0.008
PD_MAX_JAW_M = 0.036
PD_MIN_OBJ_Z_M = 0.575
PD_MAX_TCP_OBJ_DIST_M = 0.055

# WH thresholds (safe high-clearance waypoint handoff to descent)
WH_MIN_TCP_Z_M = 0.595
WH_PRE_PLACE_XY_M = 0.022
WH_REGRASP_PRE_XY_M = 0.018


def verify_multimodal_grasp_hold(row: tuple[float, ...]) -> tuple[bool, dict[str, float]]:
    """Cross-check whether the cube is firmly held in mid-air despite pad_proxy == 0."""
    jaw_mean = 0.5 * (float(row[24]) + float(row[25]))
    grip_force = float(row[44])
    obj_z = float(row[32])
    tcp_obj_dist = math.dist(row[8:11], row[30:33])
    held = bool(
        grip_force >= PD_MIN_GRIP_FORCE_N
        and PD_MIN_JAW_M <= jaw_mean <= PD_MAX_JAW_M
        and obj_z >= PD_MIN_OBJ_Z_M
        and tcp_obj_dist <= PD_MAX_TCP_OBJ_DIST_M
    )
    return held, dict(
        jaw_mean_mm=round(jaw_mean * 1000.0, 3),
        grip_force_n=round(grip_force, 3),
        obj_z_mm=round(obj_z * 1000.0, 2),
        tcp_obj_dist_mm=round(tcp_obj_dist * 1000.0, 2),
    )


def should_handoff_waypoint(
    phase: str,
    tcp: tuple[float, float, float],
    target_xy: tuple[float, float],
) -> tuple[bool, dict[str, float]]:
    """Check whether free-space clearance phase can hand off directly to descent."""
    tcp_z = float(tcp[2])
    xy_err = math.hypot(float(tcp[0]) - float(target_xy[0]), float(tcp[1]) - float(target_xy[1]))
    limit = WH_PRE_PLACE_XY_M if phase == "PRE_PLACE" else WH_REGRASP_PRE_XY_M
    ok = bool(
        phase in ("PRE_PLACE", "REGRASP_B_PRE") and tcp_z >= WH_MIN_TCP_Z_M and xy_err <= limit
    )
    return ok, dict(tcp_z_mm=round(tcp_z * 1000.0, 2), xy_err_mm=round(xy_err * 1000.0, 2))
