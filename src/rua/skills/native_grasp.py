"""Unregistered fixed-station supervisor. Decisions have no transport."""

from dataclasses import dataclass
from math import dist, isfinite

from rua.skills.feedback_reach import preview

STAGES = (
    "STAND",
    "OPEN",
    "PREGRASP",
    "APPROACH",
    "CLOSE",
    "VERIFY",
    "LIFT",
    "LOADED_WAIT",
    "LOWER",
    "RELEASE",
    "RETRACT",
)
MOVES = ("PREGRASP", "APPROACH", "LIFT", "LOWER", "RETRACT")


@dataclass(frozen=True)
class Observation:
    t: float
    age: float
    measured: tuple
    reference: tuple
    speed: float
    angle_error: float
    gap: float
    squeeze: bool
    supported: bool
    unloaded: bool
    safe: bool
    receipt: int
    consumed_m: float
    valid_reference: bool
    observed_slip_m: float


@dataclass(frozen=True)
class Decision:
    stage: str
    action: str
    sequence: int
    reason: str = ""
    proposal: object = None


class OracleGrasp:
    """Preview only. Geometry and sensed contact flags are not task scores."""

    def __init__(self, goals, config, qualified=False):
        self.goals = goals
        self.limits = config
        self.ready = qualified
        self.i = self.seq = self.actions = self.stalls = 0
        self.travel = 0.0
        self.issued = None
        self.start = self.last = self.enter = self.settle = self.error = None
        self.stop = None
        self.pending = None
        self.moved = 0

    def decide(self, o):
        if self.stop:
            return self.stop
        phase = STAGES[self.i]

        def stop(reason):
            self.stop = Decision(phase, "ABORT", self.seq, reason)
            return self.stop

        if not self.ready:
            return stop("admission")
        c = self.limits
        if (
            len(o.measured) != 7
            or len(o.reference) != 7
            or not all(
                map(
                    isfinite,
                    (
                        *o.measured,
                        *o.reference,
                        o.t,
                        o.age,
                        o.speed,
                        o.angle_error,
                        o.gap,
                        o.consumed_m,
                        o.observed_slip_m,
                    ),
                )
            )
        ):
            return stop("invalid")
        if self.start is None:
            self.start = self.enter = o.t
        if (
            not o.safe
            or not o.valid_reference
            or not 0 <= o.age <= 0.1
            or (self.last is not None and not 0 < o.t - self.last <= 0.020000001)
        ):
            return stop("guard")
        self.last = o.t
        if (
            min(o.speed, o.angle_error, o.gap) < 0
            or o.t - self.start > c["timeout_s"]
            or o.t - self.enter > (2.2 if phase in ("OPEN", "CLOSE", "RELEASE") else 45.0)
        ):
            return stop("timeout or sensor")
        if o.receipt > self.seq or o.consumed_m < self.travel or o.consumed_m > c["max_path_m"]:
            return stop("ownership or budget")
        if dist(o.measured[:3], o.reference[:3]) > 0.010 + 1e-12:
            return stop("reference gap")
        if o.squeeze and o.unloaded:
            return stop("contradictory hand readings")
        if (
            phase in ("VERIFY", "LIFT", "LOADED_WAIT", "LOWER")
            and not 0 <= o.observed_slip_m <= 0.002
        ):
            return stop("slip")
        if phase in ("LIFT", "LOADED_WAIT", "LOWER") and (
            not o.squeeze or not 0.036 < o.gap < 0.042
        ):
            return stop("loss")
        if phase == "LOADED_WAIT" and o.supported:
            return stop("support")
        if phase in ("RELEASE", "RETRACT") and not o.supported:
            return stop("no place support")
        if self.pending is not None:
            if o.t - self.pending > 0.1:
                return stop("missing receipt")
            if o.receipt != self.seq:
                return Decision(phase, "AWAIT", self.seq)
            self.pending = None
        elif o.receipt != self.seq:
            return stop("stale receipt")
        if self.issued is not None:
            when, origin, limit = self.issued
            if o.t - when > 2.1 or o.consumed_m - origin > limit + 1e-7:
                return stop("consumption")
            self.travel = o.consumed_m
            if o.consumed_m - origin < limit - 1e-7:
                return Decision(phase, "WAIT_CONSUMPTION", self.seq)
            self.issued = None
        elif o.consumed_m != self.travel:
            return stop("unexpected motion")
        self.travel = o.consumed_m
        duration = c["settle_s"]
        settled = o.speed <= c["speed_m_s"] and o.angle_error <= c["rotation_rad"]
        if phase in MOVES:
            goal = self.goals.get(phase)
            if goal is None or len(goal) != 7 or not all(map(isfinite, goal)):
                return stop("missing goal")
            error = dist(goal[:3], o.measured[:3])
            if phase in ("PREGRASP", "APPROACH", "RETRACT") and (not o.unloaded or o.gap <= 0.078):
                return stop("obstruction")
            if error > c["position_m"]:
                self.settle = None
                if self.error is not None:
                    self.stalls = self.stalls + 1 if self.error - error < c["no_progress_m"] else 0
                if self.stalls >= c["stall_actions"] or self.actions >= c["actions"]:
                    return stop("no progress or budget")
                step = min(error, c["step_m"], c["max_path_m"] - self.travel)
                if step <= 1e-6:
                    return stop("distance")
                self.actions += 1
                self.moved += 1
                self.seq += 1
                self.issued = (o.t, self.travel, step)
                self.error = error
                self.pending = o.t
                return Decision(
                    phase,
                    "PREVIEW_ONLY",
                    self.seq,
                    proposal=preview(o.measured, o.reference, goal, o.t, step, self.seq),
                )
            if phase == "PREGRASP" and self.moved < 2:
                return stop("insufficient feedback")
            if phase == "LIFT" and o.supported:
                return stop("still supported")
            if phase == "LOWER":
                settled &= o.supported
        elif phase in ("OPEN", "CLOSE", "RELEASE"):
            if not self.moved:
                self.moved = 1
                self.seq += 1
                self.pending = o.t
                return Decision(phase, "SQUEEZE" if phase == "CLOSE" else "OPEN", self.seq)
            settled &= (
                (o.squeeze and 0.036 < o.gap < 0.042)
                if phase == "CLOSE"
                else o.gap > 0.078 and o.unloaded
            )
        elif phase == "VERIFY":
            settled &= o.squeeze and 0.036 < o.gap < 0.042
        elif phase == "LOADED_WAIT":
            duration = 1.0
        if not settled:
            if phase in ("VERIFY", "LOADED_WAIT"):
                return stop("unstable")
            self.settle = None
        elif self.settle is None:
            self.settle = o.t
        elif o.t - self.settle >= duration - 1e-9:
            if self.i == len(STAGES) - 1:
                self.stop = Decision(phase, "END_UNSCORED", self.seq)
                return self.stop
            self.i += 1
            self.settle = self.error = None
            self.moved = self.stalls = 0
            self.enter = o.t
        return Decision(phase, "CONTINUE_REFERENCE", self.seq)
