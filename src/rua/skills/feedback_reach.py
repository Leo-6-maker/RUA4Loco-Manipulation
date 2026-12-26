"""Unregistered, world-frame proposal only. A planner preview is never an acknowledgement."""

from dataclasses import dataclass
from math import acos, dist, isfinite, sin

from rua.evaluation.rr import delta, ordered, pose, require


def mul(a, b):
    x, y, z, w = a
    i, j, k, s = b
    return (
        w * i + x * s + y * k - z * j,
        w * j + y * s + z * i - x * k,
        w * k + z * s + x * j - y * i,
        w * s - x * i - y * j - z * k,
    )


def blend(a, b, f):
    require(0 <= f <= 1, "extrapolation")
    a, b = pose(a), pose(b)
    dot = sum(i * j for i, j in zip(a[3:], b[3:], strict=True))
    angle = acos(min(abs(dot), 1.0))
    h, k = (
        (1 - f, f)
        if angle < 1e-7
        else (sin(angle * (1 - f)) / sin(angle), sin(angle * f) / sin(angle))
    )
    return tuple(
        pose(
            [
                *(x + (y - x) * f for x, y in zip(a[:3], b[:3], strict=True)),
                *(
                    x * h + y * k * (-1 if dot < 0 else 1)
                    for x, y in zip(a[3:], b[3:], strict=True)
                ),
            ]
        )
    )


def transfer(m, r, d):
    """Transport the measured-to-desired local rotation to the current reference."""
    m, r, d = map(pose, (m, r, d))
    inv = (*(-v for v in m[3:6]), m[6])
    return (
        *[a + b - c for a, b, c in zip(r[:3], d[:3], m[:3], strict=True)],
        *mul(r[3:], mul(inv, d[3:])),
    )


def at(window, t):
    times, values = window
    ordered(times)
    require(len(values) == len(times) >= 2 and times[0] <= t <= times[-1], "reference coverage")
    i = next(i for i in range(1, len(times)) if times[i] >= t)
    return blend(values[i - 1], values[i], (t - times[i - 1]) / (times[i] - times[i - 1]))


@dataclass(frozen=True)
class Feedback:
    t: float
    measured: tuple
    window: tuple
    valid_until: float
    observation_age: float
    policy_age: float
    owner: str
    generation: int
    frame: str
    ready: bool
    contact: bool
    cancelled: bool
    # Last actually consumed command and controller time, never a sent preview.
    applied: int
    consumed: float


@dataclass(frozen=True)
class Preview:
    times: tuple
    desired: tuple
    reference: tuple
    candidate: tuple
    command: int
    step: float


def preview(m, r, goal, t, step, seq):
    gap = dist(m[:3], goal[:3])
    ratio = min(1.0, step / gap) if gap else 1.0
    times = tuple(t + i * 0.05 for i in range(41))
    desired = tuple(
        blend(m, goal, ratio * u**3 * (10 - 15 * u + 6 * u * u))
        for u in (i / 40 for i in range(41))
    )
    return Preview(times, desired, r, tuple(transfer(m, r, d) for d in desired), seq, step)


def inspect_path(points, origin, times, angle, speed, acceleration, safe, prior=(0.0, 0.0, 0.0)):
    ordered(times)
    require(len(points) == len(times) >= 2, "shape")
    require(all(isfinite(v) and v > 0 for v in (angle, speed, acceleration)), "unknown limits")
    for i, p in enumerate(points):
        diff = delta(origin, p)
        require(diff["m"] <= 0.010 + 1e-14, f"envelope[{i}]")
        require(diff["rad"] <= angle, f"orientation[{i}]")
        require(safe(points[max(0, i - 1)], p), "clearance")
        if i:
            dt = times[i] - times[i - 1]
            require(0 < dt <= 0.05 + 1e-10, "grid")
            require(delta(p, points[i - 1])["rad"] <= angle * dt, "angular rate")
            v = tuple((p[j] - points[i - 1][j]) / dt for j in range(3))
            require(
                dist(v, (0.0,) * 3) <= speed and dist(v, prior) <= dt * acceleration, "derivatives"
            )
            prior = v


class FeedbackReach:
    """Single-use state machine. Public samples only. Terminal states are latched."""

    def __init__(self, goal, *, angle, speed, acceleration, safe, deadline, actions):
        self.goal = tuple(pose(goal))
        self.limits = (angle, speed, acceleration, safe)
        self.filtered = None
        self.deadline = deadline
        self.remaining = actions
        self.previous = None
        self.owner = None
        self.error = None
        self.distance = 0.0
        self.stop = None
        self.settling = None

    def cancel(self, reason="cancelled"):
        self.stop = self.stop or reason

    def decide(self, o, planner):
        if self.stop:
            return None
        try:
            return self._decide(o, planner)
        except ValueError as e:
            self.cancel(str(e))
        except Exception:
            self.cancel("adapter failure")
            raise

    def _decide(self, o, planner):
        require(not o.cancelled, "cancelled")
        require(o.ready and not o.contact, "protection")
        require(
            o.owner and o.generation >= 0 and o.frame == "world/gripper_center/xyzw", "authority"
        )
        identity = (o.owner, o.generation)
        require(self.owner in (None, identity), "changed owner")
        self.owner = identity
        require(
            all(isfinite(v) for v in (o.t, o.valid_until, o.consumed, self.deadline))
            and 0 <= o.observation_age <= 0.1
            and 0 <= o.policy_age <= 0.25
            and o.t <= min(o.valid_until, self.deadline),
            "expired",
        )
        m = pose(o.measured)
        r = at(o.window, o.t)
        error = dist(m[:3], self.goal[:3])
        require(o.applied >= 0 and 0 <= o.consumed <= o.t, "consumption")
        require(delta(m, r)["m"] <= 0.010 + 1e-14, "reference gap")
        require(self.limits[0] is not None, "unknown orientation bound")
        require(delta(m, r)["rad"] <= self.limits[0], "reference gap")
        require(delta(m, self.goal)["rad"] <= self.limits[0], "goal rotation")
        last = self.previous
        prior = (0.0,) * 3
        if last:
            require(
                o.applied == last.command
                and last.times[0] < o.consumed <= o.t
                and o.t - o.consumed <= 0.1
                and o.consumed <= last.times[-1],
                "consumption",
            )
            require(o.t > self.last_t and o.consumed > self.last_used, "duplicate")
            expected = at((last.times, last.candidate), o.t)
            require(
                delta(expected, r)["m"] <= 1e-7 and delta(expected, r)["rad"] <= 1e-6, "handoff"
            )
            used = at((last.times, last.candidate), o.consumed)
            self.distance += dist(used[:3], last.reference[:3])
            require(dist(used[:3], r[:3]) < 1e-7, "unconsumed tail")
            prior = tuple(
                (x - y) / 0.05
                for x, y in zip(
                    r[:3],
                    at((last.times, last.candidate), max(last.times[0], o.t - 0.05))[:3],
                    strict=True,
                )
            )
            require(error < self.error - 1e-6, "diverging" if error > self.error else "stalled")
        elif self.settling is None:
            require(o.applied == 0 and error > 0.004, "initial state")
        if error <= 0.004:
            if self.settling is None:
                self.settling = o.t
                self.hold_cmd = o.applied
                self.previous = None
            else:
                require(
                    self.hold_cmd == o.applied and self.last_t < o.t <= self.last_t + 0.020000001,
                    "settle gap",
                )
            self.last_t = o.t
            if o.t - self.settling >= 1.0:
                self.cancel("settled")
            return None
        require(self.settling is None, "lost tolerance")
        require(self.remaining > 0 and o.t + 2 <= self.deadline, "budget")
        step = min(0.005, error, 0.010 - self.distance)
        require(step > 1e-6, "distance budget")
        # Low-pass segment magnitude using only the fraction already consumed.
        if last:
            f = (o.consumed - last.times[0]) / 2
            step = min(0.010 - self.distance, error, (1 - f) * self.filtered + f * step)
        self.filtered = step
        p = preview(m, r, self.goal, o.t, step, o.applied + 1)
        inspect_path(p.desired, m, p.times, *self.limits)
        inspect_path(p.candidate, r, p.times, *self.limits, prior=prior)
        inspect_path(p.candidate, m, p.times, *self.limits, prior=prior)
        stamps, bound = planner(p, m)
        require(
            len(stamps) == len(p.times)
            and all(abs(t - u) < 1e-9 for t, u in zip(stamps, p.times, strict=True)),
            "timing",
        )
        inspect_path(bound, m, stamps, *self.limits, prior=prior)
        for a, b in zip(bound, p.candidate, strict=True):
            require(delta(a, b)["m"] < 1e-7 and delta(a, b)["rad"] < 1e-6, "binding")
        self.previous = p
        self.error = error
        self.last_t, self.last_used = o.t, o.consumed
        self.remaining -= 1
        return p
