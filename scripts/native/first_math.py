"""World-frame IK for the private simulator. NumPy only, no ROS or scoring."""

import numpy as np

KP = np.array([40, 70, 70, 25, 25, 25])
LO = np.array([-2.094, 0.0, 0.0, -1.671, -1.671, -2.094])
HI = np.array([3.14159, 3.665, 3.24, 1.671, 1.671, 2.094])
TORQUE = np.array([27, 27, 27, 7, 7, 7])
VELOCITY = np.array([5.5, 5.5, 5.5, 20, 20, 20])


def require(ok, message):
    if not ok:
        raise ValueError(message)


def angular(r):
    v = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]]) * 0.5
    t = np.arccos(np.clip((np.trace(r) - 1) * 0.5, -1, 1))
    require(t < np.pi - 1e-6, "ambiguous axis")
    return v if t < 1e-7 else v * t / np.sin(t)


def local(p, r, seat, rot):
    return rot.T @ (p - seat), rot.T @ r


def correction(row, goal, rotation):
    """Single observation, simultaneous twist and Jacobian in measured seat axes."""
    seat = row[20:23]
    axes = row[23:32].reshape(3, 3)
    target, desired = local(goal, rotation, seat, axes)
    actual, attitude = local(row[8:11], row[11:20].reshape(3, 3), seat, axes)
    x = target - actual
    theta = angular(desired @ attitude.T)
    j = np.vstack((axes.T @ row[35:53].reshape(3, 6), 0.15 * axes.T @ row[53:71].reshape(3, 6)))
    condition = np.linalg.cond(j)
    require(condition <= 150, "singular")
    dq = j.T @ np.linalg.solve(j @ j.T + 0.003**2 * np.eye(6), np.r_[x, 0.15 * theta])
    return dq, np.linalg.norm(x), np.linalg.norm(theta), condition


def smooth(t):
    t = np.clip(t, 0.0, 1.0)
    return t**3 * (10 - 15 * t + 6 * t * t)


def profile(t):
    u = np.clip(t / 0.05, 0.0, 50.0)
    i = min(int(u), 49)
    return 0.01 * ((1 - u + i) * smooth(i / 50) + (u - i) * smooth((i + 1) / 50))


def fresh(t, sim, row):
    require(
        np.isfinite(row).all() and 0 <= t - row[0] <= 0.1 and 0 <= sim - row[1] <= 0.1,
        "stale/future",
    )
    require(not row[101] and not row[103], "owner fault")
    require(np.max(np.abs(row[83:89]) / VELOCITY) < 1, "velocity")
    require(
        np.max(np.abs(row[89:95]) / TORQUE) < 1 and np.max(abs(row[104:110]) / TORQUE) < 1,
        "saturation",
    )
    require(0.15 < row[34] < 0.5, "height")


class Servo:
    """Position-only output, with restoring load estimated from measured bias."""

    def __init__(self):
        self.target = np.zeros(6)
        self.rate = np.zeros(6)
        self.distance = 0.0

    def step(self, row, pos, rot, dt, ramp):
        require(0 < dt <= 0.02000001, "clock")
        dq, error, angle, cond = correction(row, pos, rot)
        require(angle <= 0.034906585 and error <= 0.02, "pose guard")
        # No added torque term. Ramp from the effective support already selected.
        proposed = row[77:83] + dq + row[71:77] / KP
        desired = np.clip(ramp * proposed, LO, HI)
        delta = desired - self.target
        limit = np.minimum(1.0, np.sqrt(2 * 3 * np.abs(delta)))
        velocity = np.clip(8 * delta, -limit, limit)
        rate = self.rate + np.clip(velocity - self.rate, -3 * dt, 3 * dt)
        q = self.target + dt * rate
        require(np.all(q >= LO) and np.all(q <= HI), "joint limit")
        self.distance += np.linalg.norm(dt * rate)
        self.rate = rate
        self.target = q
        return q, (error, angle, cond)


def admit(ready, feet, qw, qx, qy):
    """An FSM label or in-range IMU height alone cannot certify a stand."""
    require(0.12 <= ready <= 0.15, "missed passive get-up interval")
    require(
        feet == 15 and abs(qw) > 0.9 and 1 - 2 * (qx * qx + qy * qy) > 0.95, "unsupported transfer"
    )
