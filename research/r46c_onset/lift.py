"""Deployment-side approximation. Input is a clipped visible prefix and command acknowledgements.
No contacts, labels, actual goals, script flags, phase, worker assets or future frames."""

from math import cos, dist, sin
from statistics import median

from research.r46c.archives import require


def direction(x, y, base_x, base_y, yaw):
    # nominal IMU translation, level base. Full attitude not in published FEED.
    return 1000 * ((x - base_x) * cos(yaw) + (y - base_y) * sin(yaw) + 0.02557)


def view(raw):
    return tuple(raw[i] for i in (0, 4, 5, 6, 7, 8, 9, 10, 15, 16, 17, 24, 25, 29, 42))


def visible(rows, sends):
    """Rows: task tick through the decision only. Sends: strictly earlier by decision."""
    now = rows[-1]
    require(
        len(rows) == int(now[0]) + 1 and all(r[0] == i for i, r in enumerate(rows)), "FEED clock"
    )
    out = dict(
        reach=1000 * median(r[5] - r[8] for r in rows[-6:]),
        tcp_z=1000 * now[7],
        prior_walk=sum(p[0] == 5 for t, phase, p in sends),
        prior_cancel=sum(p[0] == 2 for t, phase, p in sends),
    )
    active = [(t, phase, p) for t, phase, p in sends if p[2] == now[2]]
    moves = [(t, phase, p) for t, phase, p in active if p[0] == 1]
    out.update(
        progress="no_moves",
        arm_moves=len(moves),
        lift_moves=sum(phase == "LIFT" for _, phase, _ in moves),
    )
    if not moves or any(p[0] not in (1, 3) for _, phase, p in active):
        return out
    start = rows[moves[0][0]]
    endpoint = list(start[5:8])
    last = None
    for idx, (t, phase, p) in enumerate(moves):
        frame = rows[t]
        if frame[2] != p[2] or frame[4] or frame[13]:
            return out | dict(progress="stale")
        end = moves[idx + 1][0] if idx + 1 < len(moves) else len(rows) - 1
        ack = [
            r
            for r in rows[t + 1 : end + 1]
            if r[2] == p[2] and r[3] == p[1] and r[1] == 2 and not r[13]
        ]
        busy = next((r for r in ack if r[4]), None)
        if busy is None or not any(a[0] > busy[0] and not a[4] for a in ack):
            return out | dict(progress="unconfirmed")
        if phase == "LIFT":
            last = (t, frame, p, endpoint[:])
        for j in range(3):
            endpoint[j] += p[3 + j]
    if last is None or moves[-1][1] != "LIFT":
        return out | dict(progress="no_final_lift")
    t, f, p, before = last
    x, y, z = endpoint

    def local_x(x, y):
        return direction(x, y, now[8], now[9], now[14])

    reach_x = local_x(x, y)
    prior_x = local_x(*before[:2])

    def clipped(x):
        return x - max(180, min(560, x))

    return out | dict(
        progress="confirmed",
        first_cid=int(moves[0][2][1]),
        last_cid=int(p[1]),
        last_t=t,
        last_duration_ms=1000 * p[6],
        last_dx=1000 * p[3],
        last_dy=1000 * p[4],
        last_dz=1000 * p[5],
        last_prior_z=1000 * f[7],
        last_z_error=625 - 1000 * f[7],
        tcp_progress=1000 * dist(f[5:8], now[5:8]),
        z_progress=1000 * (now[7] - f[7]),
        pose_width=1000 * (f[11] + f[12]),
        pre_x=1000 * f[5],
        tcp_x=1000 * now[5],
        base_x=1000 * now[8],
        proxy_x=1000 * x,
        proxy_y=1000 * y,
        proxy_z=1000 * z,
        proxy_forward=reach_x,
        proxy_clip=clipped(reach_x),
        prior_projected_clip=clipped(prior_x),
        proxy_clip_increment=clipped(reach_x) - clipped(prior_x),
        proxy_forward_increment=reach_x - prior_x,
    )
