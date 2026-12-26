"""Current-generation admission on a single Linux time domain, in nanoseconds.

A live adapter must supply a pre-production anchor, discontinuity notification,
source identity, service and kernel evidence. This module does no clock I/O.
An accepted measurement alone is never permission to publish a command.
"""

from dataclasses import dataclass

from .continuous import LIMIT_NS

WIDTH = 1_000_000  # original WATCH polling period
EPS = 1_000  # one kernel precision unit, for the same-host offset only
BLIND = LIMIT_NS // 2


@dataclass(frozen=True)
class Credential:
    boot: str
    domain: str
    service: str
    run: str


@dataclass(frozen=True)
class Tick:
    credential: Credential
    lo: int
    real: int
    boottime: int
    hi: int
    pulse: int
    synchronized: bool
    continuous: bool


def step(a: Tick, b: Tick, *, suspend=False):
    """Lower bounds on backward and forward steps. Not continuity evidence."""
    x, y = (a.boottime, b.boottime) if suspend else (a.real, b.real)
    return max(0, x - a.hi - (y - b.lo)), max(0, y - b.hi - (x - a.lo))


def dual_age(start: Tick, now: Tick, stamp: int):
    """Use only an offset measured before the source. Enclose the full interval."""
    return (
        now.lo - stamp + start.real - start.hi - EPS,
        now.hi - stamp + start.real - start.lo + EPS,
        now.real - stamp,
    )


class ClockGate:
    """One serialized generation. Any lost guarantee is terminal."""

    def __init__(self, credential: Credential):
        if not isinstance(credential, Credential) or not all(
            isinstance(x, str) and x.strip()
            for x in (credential.boot, credential.domain, credential.service, credential.run)
        ):
            raise ValueError("missing evidence identity")
        self.credential = credential
        self.first = self.last = None
        self.fault = None

    def deny(self, reason):
        self.fault = self.fault or reason
        return False

    def accept(self, t: Tick):
        if self.fault:
            return False
        if not isinstance(t, Tick) or t.credential != self.credential:
            return self.deny("generation")
        if t.continuous is not True or t.synchronized is not True:
            return self.deny("clock evidence")
        if not all(type(x) is int and x > 0 for x in (t.lo, t.real, t.boottime, t.hi, t.pulse)):
            return self.deny("missing sample")
        if not 0 <= t.hi - t.lo <= WIDTH:
            return self.deny("width")
        if not t.pulse <= t.lo or t.hi - t.pulse > LIMIT_NS:
            return self.deny("lease")
        if self.last:
            if t.lo < self.last.hi or t.pulse < self.last.pulse:
                return self.deny("order")
            if t.hi - self.last.lo > BLIND:
                return self.deny("blind")
            # Both clocks share Linux's disciplined timekeeping base. Do not
            # accumulate a fresh offset after each step or backfill a gap.
            for old in (self.last, self.first):
                if max(step(old, t, suspend=True)) > EPS:
                    return self.deny("suspend")
                if max(step(old, t)) > EPS:
                    return self.deny("offset")
        else:
            self.first = t
        self.last = t
        return True

    def fresh(self, stamp):
        if self.fault or self.first is None or type(stamp) is not int:
            return False
        if stamp - self.first.real + self.first.lo - EPS < self.first.hi:
            return False
        lower, upper, real = dual_age(self.first, self.last, stamp)
        return 0 <= lower <= real <= upper <= LIMIT_NS
