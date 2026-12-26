"""Causal world-space evidence. Only public observations cross this boundary."""

from dataclasses import dataclass
from math import dist, isfinite


@dataclass(frozen=True)
class Motion:
    time: float
    point: tuple[float, float, float]
    speed: float | None
    peak: float
    continuous: bool


class MotionWindow:
    def __init__(self, max_gap=0.1):
        self.last = None
        self.origin = None
        self.max_gap = max_gap

    def feed(self, time, point):
        point = tuple(point)
        if len(point) != 3 or not all(map(isfinite, (time, *point))):
            raise ValueError("invalid sample")
        speed = None
        valid = True
        if self.last is not None:
            dt = time - self.last.time
            if dt <= 0:
                raise ValueError("non-causal sample")
            valid = self.last.continuous and dt <= self.max_gap
            if dt <= self.max_gap:
                speed = dist(self.last.point, point) / dt
        else:
            self.origin = point
        peak = max(self.last.peak if self.last else 0.0, dist(self.origin, point))
        self.last = Motion(time, point, speed, peak, valid)
        return self.last


class StopEvidence:
    """Separate a HOLD response, cessation of old applications and world stability."""

    def __init__(self, requested, deadline, window, drift):
        self.requested = requested
        self.timeout = requested + deadline
        self.window = window
        self.drift = drift
        self.ack = None
        self.motion = MotionWindow()
        self.late = False
        self.started = False
        self.completed = False
        self.now = requested
        self.prior_use = False
        self.stream_ok = True
        self.last_cycle = None

    def feed(self, t, kind, value):
        if t < self.now or not isfinite(t):
            raise ValueError("time order")
        self.now = t
        if kind == "ack" and self.ack is None and t <= self.timeout:
            self.ack = t
        if kind == "cycle":
            if self.last_cycle is not None and t - self.last_cycle > 0.1:
                self.stream_ok = False
            self.last_cycle = t
        if kind == "use":
            if self.ack is None:
                self.prior_use = True
            elif t > self.ack:
                self.late = True
        if self.ack is not None and kind == "tcp" and not self.completed:
            if self.motion.last is None:
                self.started = t - self.ack <= 0.1
            if t <= self.ack + self.window:
                self.motion.feed(t, value)
            else:
                self.completed = True
        return self.verdict()

    def verdict(self):
        ack = "PASS" if self.ack is not None else "FAIL" if self.now >= self.timeout else "UNKNOWN"
        ceased = world = "UNKNOWN"
        m = self.motion.last
        if self.ack is not None:
            boundary = self.ack + self.window
            if self.late:
                ceased = "FAIL"
            elif (
                self.prior_use
                and self.stream_ok
                and self.last_cycle is not None
                and self.last_cycle >= boundary
            ):
                ceased = "PASS"
            if m and m.peak > self.drift and self.started:
                world = "FAIL"
            elif (
                self.completed and m and self.started and m.continuous and boundary - m.time <= 0.1
            ):
                world = "PASS"
        return dict(
            ack=ack,
            old_stopped=ceased,
            world_position=world,
            world_pose="FAIL" if world == "FAIL" else "UNKNOWN",
        )
