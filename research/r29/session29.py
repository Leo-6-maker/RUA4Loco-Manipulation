"""Contracts over measured world poses. A receipt never grants actuator authority."""

import math
from dataclasses import asdict, dataclass


def rotation(q, r):
    c = abs(sum(a * b for a, b in zip(q, r, strict=True))) / (math.hypot(*q) * math.hypot(*r))
    return math.degrees(2 * math.acos(min(1.0, c)))


def toward(q, r, step):
    c = sum(a * b for a, b in zip(q, r, strict=True))
    den = math.hypot(*r)
    r = [x * (1 if c >= 0 else -1) / den for x in r]
    angle = math.radians(rotation(q, r)) / 2
    if angle <= step / 2:
        return r
    a, b = math.sin(angle - step / 2), math.sin(step / 2)
    v = [a * x + b * y for x, y in zip(q, r, strict=True)]
    return [x / math.hypot(*v) for x in v]


@dataclass(frozen=True)
class Contract:
    task: str
    anchor: tuple
    kind: str
    frame: str = "world"
    position: float = 0.010
    angle: float = 5
    duration: float = 1.0
    expiry_s: float = 0.03
    tool: str = "x5_ee and paired pad centers"
    fallback: str = "observe; withhold successor"
    successor: str = "reverse3"

    def __post_init__(self):
        if (
            self.kind not in ("point", "pose", "release")
            or self.frame != "world"
            or len(self.anchor) != 7
            or not all(map(math.isfinite, self.anchor))
            or abs(math.hypot(*self.anchor[3:]) - 1) > 1e-4
        ):
            raise ValueError("invalid contract")

    def status(self, ticks, dt, held):
        if not ticks or dt <= 0 or (len(ticks) - 1) * dt < self.duration - 1e-9:
            return None
        if self.kind == "release" and not held:
            return None
        if self.kind != "release" and held:
            return False
        if any(
            len(p) != 7 or not all(map(math.isfinite, p)) or abs(math.hypot(*p[3:]) - 1) > 1e-4
            for p in ticks
        ):
            return None
        return all(
            math.dist(p[:3], self.anchor[:3]) <= self.position + 1e-12
            and (self.kind != "pose" or rotation(self.anchor[3:], p[3:]) <= self.angle)
            for p in ticks
        )


class ScriptAgent:
    def __init__(self, contract, session, epoch):
        self.spec = contract
        self.session = session
        self.epoch = epoch
        self.dead = set()
        self.history = []
        self.armed = True

    def observe(self, ticks, dt, now, holding=False, post_samples=None):
        if holding:
            self.armed = False
        if self.spec.kind == "release" and holding:
            # Holding is a mode, not a timestamp. Count samples from the actual switch.
            if type(post_samples) is not int or post_samples <= 0:
                ticks = []
            else:
                ticks = ticks[-post_samples:]
        ok = self.spec.status(ticks, dt, holding)
        result = dict(
            contract=asdict(self.spec),
            session=self.session,
            epoch=self.epoch,
            sampled=now,
            expires=now + self.spec.expiry_s,
            active=self.armed,
            success=ok,
            next_skill=self.spec.successor if self.armed and ok is True else None,
        )
        self.history.append(result)
        return result

    def cancel(self, token):
        self.dead.add(token)

    def decide(self, receipt, now, token, epoch, clear):
        if not self.armed or epoch != self.epoch or token in self.dead:
            return "refuse"
        if (
            not self.history
            or self.history[-1] is not receipt
            or not receipt["sampled"] <= now <= receipt["expires"]
        ):
            return "observe"
        if receipt["success"] is not True or clear is not True:
            return "refuse"
        self.dead.add(token)
        return receipt["next_skill"]
