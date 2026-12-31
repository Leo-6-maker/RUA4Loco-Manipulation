"""Stage Q single-variable mechanism (EO-RC): Intermediate ARM-Recovery Clearance Gate.

Discovered directly from sealed R41-B Stage F (64) + Stage C (51 V) telemetry:
Legacy `overlap.clearance()` copied terminal-exit thresholds (`rise >= 40 mm` and
`min(dist(tcp, obj)) >= 80 mm` across 6 noisy vision frames) into intermediate
`RETRACT -> REGRASP_B_OPEN/PRE` handoffs. Across 55 trend-confirmed ready ARM
recovery opportunities in F+C, 24 (43.6%)—including 9/9 `SL` RETRACT timeouts
(C05, C13, C20, C22, C27, C34, C51, F01, F13)—were vetoed solely by `clear=False`,
wasting ~1.05 s on a redundant 2nd RETRACT move + serial VERIFY_TERMINAL wait
before rising to the same PREGRASP_Z = 610 mm anyway.

EO-RC changes ONE variable ONLY for intermediate ARM recoveries (`not needs_base`):
  - Requires 6 uninterrupted 100 Hz frames after 1st RETRACT is active and idle,
    with 0 pad contact on all 6 frames (`free=True`).
  - Raises minimum wrist clearance strictly above legacy (`>= 25.0 mm` vs 20.0 mm).
  - Enforces physical clearance above the 44 mm cube top (`z_top = 544 mm`):
    `min_tcp_z_mm >= 575.0` (>= 31 mm above cube top, >= 16 mm pad clearance)
    AND `min_rise_mm >= 30.0` actual upward rise.
  - Uses noise-resilient 3D TCP-object distance over >= 2 fresh unique vision
    sources: `median_distance_mm >= 60.0` AND `min_distance_mm >= 50.0`.
BASE-reposition recoveries keep legacy `overlap.clearance()` (`>= 40/80 mm`) unchanged.
Terminal exit (`RETRACT -> VERIFY_TERMINAL -> DONE`) is 100% unchanged.
"""

from __future__ import annotations

import math
from statistics import median

from research.r37.choice import wrist_lower

ARM_REC_MIN_TCP_Z_MM = 575.0
ARM_REC_MIN_RISE_MM = 30.0
ARM_REC_MIN_WRIST_MM = 25.0
ARM_REC_MEDIAN_DIST_MM = 60.0
ARM_REC_MIN_DIST_MM = 50.0


def clearance_arm_recovery(history, active, t: int) -> dict[str, object]:
    """Six uninterrupted 100 Hz deployable frames verifying safe ARM regrasp clearance."""
    h = history[-6:]
    if (
        active is None
        or len(h) != 6
        or h[0][0] < active[0]
        or [v[0] for v in h] != list(range(t - 5, t + 1))
    ):
        return dict(clear=False, continuous=False)
    z0 = active[1]
    min_tcp_z = min(1000.0 * r[10] for _, _, r in h)
    rise = min(1000.0 * (r[10] - z0) for _, _, r in h)
    gaps = [wrist_lower(r[8:11], r[11:15]) for _, _, r in h]
    wrist = min(gaps) if None not in gaps else None
    free = all(not r[36] for _, _, r in h)
    ranges = {s: 1000.0 * math.dist(r[8:11], r[30:33]) for _, s, r in h if s is not None}
    nearest = min(ranges.values(), default=None)
    med_dist = median(ranges.values()) if ranges else None
    ok = bool(
        min_tcp_z >= ARM_REC_MIN_TCP_Z_MM
        and rise >= ARM_REC_MIN_RISE_MM
        and wrist is not None
        and wrist >= ARM_REC_MIN_WRIST_MM
        and free
        and len(ranges) >= 2
        and med_dist is not None
        and med_dist >= ARM_REC_MEDIAN_DIST_MM
        and nearest is not None
        and nearest >= ARM_REC_MIN_DIST_MM
    )
    return dict(
        clear=ok,
        continuous=True,
        min_tcp_z_mm=min_tcp_z,
        min_rise_mm=rise,
        wrist_mm=wrist,
        free=free,
        sources=sorted(ranges),
        median_distance_mm=med_dist,
        min_distance_mm=nearest,
    )
