"""Pure placement decisions. SI observations enter through the adapter.

This file has no schedule, identity, score, command channel, simulator or file
access. Geometric calculations are instantaneous diagnostics in millimetres.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Now:
    # Only the currently visible residuals, last applied response, common gates.
    xy: float
    z: float
    progress: float | None
    usable: bool
    dual_proxy: bool
    support_proxy: bool
    consecutive: int
    wait_age: int


@dataclass(frozen=True, slots=True)
class Estimate:
    wrist: float
    bottom: float
    old_increment: float
    accumulated: float
    accumulated_loss: float
    retreat: float
    projected: float
    lower: float
    upper: float


def wrist_lower(tcp, xyzw):
    """Conservative capsule clearance to table B. Sampling radius 1.5 mm."""
    x, y, z, w = xyzw
    if not math.isclose(math.hypot(*xyzw), 1.0, abs_tol=1e-7):
        return None
    col_x = (1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y))
    col_z = (2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y))
    start = [p * 1000 - 142.4 * u - 0.1057 * v for p, u, v in zip(tcp, col_x, col_z, strict=True)]
    box = ((390, 750), (680, 1260), (0, 500))

    def distance(i):
        return math.hypot(
            *(
                max(lo - r, 0, r - hi)
                for r, (lo, hi) in zip(
                    (a + 3 * i * d for a, d in zip(start, col_x, strict=True)), box, strict=True
                )
            )
        )

    return min(map(distance, range(31))) - 30 - 1.5


def parcel_bottom(z, wxyz):
    """Lowest z of a noisy cuboid minus the top plane. Not a contact reading."""
    if not math.isclose(math.hypot(*wxyz), 1.0, abs_tol=1e-7):
        return None
    w, x, y, q = wxyz
    return (
        z * 1000
        - 500
        - 18 * (abs(2 * (x * q - w * y)) + abs(2 * (y * q + w * x)))
        - 22 * abs(1 - 2 * (x * x + y * y))
    )


def retreat_z(tcp, goal, yaw):
    """Static stress test only: dz of frozen G1 if the current pose persisted."""
    dx = goal[0] - 0.045 - tcp[0]
    dy = goal[1] - tcp[1]
    c, s = math.cos(yaw), math.sin(yaw)
    u = c * dx + s * dy
    v = -s * dx + c * dy
    z = 1.45 * (0.625 - tcp[2])
    return (
        1000 * z * min(1, 0.14 / max(1e-12, math.hypot((2.8 if u >= 0 else 1.8) * u, 2.65 * v, z)))
    )


def estimate(tcp, xyzw, goal, yaw, z_obj, wxyz, start_z, confirmed_dz, proposed_dz):
    if not confirmed_dz:
        return None
    wrist = wrist_lower(tcp, xyzw)
    bottom = parcel_bottom(z_obj, wxyz)
    if wrist is None or bottom is None:
        return None
    cumulative = -1000 * math.fsum(confirmed_dz)
    lost = cumulative - 1000 * (start_z - tcp[2])
    up = retreat_z(tcp, goal, yaw)
    projected = up + 1000 * proposed_dz - lost
    return Estimate(
        wrist,
        bottom,
        -1000 * confirmed_dz[-1],
        cumulative,
        lost,
        up,
        projected,
        projected - 20,
        projected + 5,
    )


def stalled(x: Now):
    return x.progress is not None and x.progress <= 2


def budget(x: Now, info: Estimate | None):
    return bool(
        info
        and x.progress is not None
        and info.bottom <= 5
        and info.lower < 0
        and info.wrist + info.lower <= 20
    )


def attenuated(x: Now, info: Estimate | None):
    return bool(
        info
        and x.progress is not None
        and info.bottom <= 5
        and info.old_increment > 0
        and 3 * x.progress <= info.old_increment
        and info.accumulated_loss >= 60
        and info.wrist <= 35
    )


def common(x: Now, risk: bool):
    """Additional transition, never suppress a native refusal or release."""
    if not (
        risk
        and x.usable
        and x.dual_proxy
        and x.support_proxy
        and abs(x.z) <= 15
        and x.xy <= 15
        and x.progress is not None
    ):
        return "KEEP"
    if x.consecutive >= 6 and x.xy <= 9:
        return "RELEASE"
    return "WAIT" if x.wait_age < 18 else "KEEP"


def select(rule, x, info, iters, ready):
    if rule == "original":
        return "KEEP"
    if rule == "limit":
        return "RELEASE" if ready and iters >= 5 else "KEEP"
    if rule == "stall":
        return common(x, stalled(x))
    if rule == "budget":
        return common(x, budget(x, info))
    if rule == "attenuation":
        return common(x, attenuated(x, info))
    raise ValueError("unknown placement rule")
