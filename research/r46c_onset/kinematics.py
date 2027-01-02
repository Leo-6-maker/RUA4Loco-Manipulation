"""Read-only kinematic closure of the frozen X5 chain using only public proprioception."""

from math import atan2, cos, dist, hypot, sin

from research.r46c.archives import require
from research.r46c.motion import rotation

# research/r34/scenes/scene_two_station.xml:100,211-251. Local joint transforms.
CHAIN = (
    ((0.05, 0, 0.1605), 2, 1),
    ((0.02, 0, 0.04), 1, 1),
    ((-0.264, 0, 0), 1, -1),
    ((0.245, 0, 0.056), 1, -1),
    ((0.06775, 0, 0.0845), 2, -1),
    ((0.02895, 0, -0.0845), 0, 1),
)
SITE = (0.1424, 0, 0.0001057)
IMU = (-0.02557, 0, 0.04232)


def mul(r, v):
    return tuple(sum(a * b for a, b in zip(row, v, strict=True)) for row in r)


def rotmat(axis, q):
    k = (axis + 1) % 3
    n = (axis + 2) % 3
    m = [[float(i == j) for j in range(3)] for i in range(3)]
    m[n][n] = m[k][k] = cos(q)
    m[k][n] = -sin(q)
    m[n][k] = sin(q)
    return m


def cached(ee, quat, angles):
    """Walk backwards from the measured site to the cached IMU pose."""
    rot = rotation((quat[3], *quat[:3]))
    pt = tuple(x - y for x, y in zip(ee, mul(rot, SITE), strict=True))
    for (offset, axis, sign), a in zip(reversed(CHAIN), reversed(angles), strict=True):
        # R_parent = R_child @ R_axis(q).T
        step = rotmat(axis, sign * a)
        rot = tuple(mul(step, row) for row in rot)
        pt = tuple(x - y for x, y in zip(pt, mul(rot, offset), strict=True))
    return tuple(x + y for x, y in zip(pt, mul(rot, IMU), strict=True)), atan2(rot[1][0], rot[0][0])


def forward(origin, heading, xy):
    return 1000 * ((xy[0] - origin[0]) * cos(heading) + (xy[1] - origin[1]) * sin(heading))


def invert(delta, heading, z):
    """Infer historical target error from the uncapped final G1 request; otherwise lower bound."""
    x, y, dz = delta
    ex = x * cos(heading) + y * sin(heading)
    ey = y * cos(heading) - x * sin(heading)
    length = hypot(*delta)
    require(length <= 0.14000001, "G1 gain")
    if length >= 0.14 - 1e-8:
        return 1000 * length / 2.8, "lower"
    err = (ex / (2.8 if ex >= 0 else 1.8), ey / 2.65, dz / 1.45)
    require(abs(err[2] + z - 0.625) < 1e-8, "G1 lift Z")
    return 1000 * hypot(*err), "exact"


def diagnostics(now, init, commands, pre, yaw):
    current = now[:3]
    frame, axis = cached(current, now[3:7], now[7:13])
    endpoint = tuple(init[j] + sum(p[j] for p in commands) for j in range(3))
    estimate = forward(frame, axis, endpoint)
    last = commands[-1]
    error, bound = invert(last, yaw, pre[2])
    return dict(
        fk_forward=estimate,
        ee_forward=forward(frame, axis, current),
        previous_err_mm=error,
        previous_bound=bound,
        prior_dz_mm=625 - 1000 * pre[2],
        last_actual_mm=1000 * dist(pre, current),
        cache_xyz=frame,
        cache_yaw=axis,
    )
