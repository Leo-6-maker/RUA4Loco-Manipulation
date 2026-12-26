"""Bounded pre-dispatch refresh. A source record is distinct from a local read."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Snapshot:
    scope: str
    sequence: int
    source: float
    simulation: float
    ready: bool


def reasons(sample, scope, at, deadline, clear=True):
    if sample is None:
        return ["NO_ELIGIBLE_PREFIX"]
    issues = []
    if not clear:
        issues.append("REVOKED")
    if sample.scope != scope or not scope:
        issues.append("GENERATION")
    if not sample.ready:
        issues.append("PRECONDITION")
    if (
        not all(math.isfinite(x) for x in (at, deadline, sample.source, sample.simulation))
        or sample.sequence < 1
        or sample.simulation < 0
        or at < sample.source
    ):
        issues.append("CLOCK")
    if at >= deadline or deadline - sample.source > 0.500000001:
        issues.append("BUDGET")
    if at - sample.source > 0.100:
        issues.append("STALE")
    return issues


def decide(first, *, scope, extra, read, now, deadline, clear, trace):
    """At most one synchronous extra read. No polling and no permit issuance here."""
    if type(extra) is not int or extra not in (0, 1):
        raise ValueError("budget")
    t = now()
    err = reasons(first, scope, t, deadline, clear())
    trace("INITIAL", first, t, err)
    if err == ["STALE"] and extra and now() < deadline and clear():
        new = read()
        t = now()
        err = reasons(new, scope, t, deadline, clear())
        if new and (
            new.sequence <= first.sequence
            or new.source <= first.source
            or new.simulation <= first.simulation
        ):
            err.append("NOT_NEW")
        trace("REFRESH", new, t, err)
        return new, err
    return first, err


class Permit:
    """Single-use ticket bound to the newly checked observation."""

    def __init__(self, scope, selected, at, deadline):
        if reasons(selected, scope, at, deadline):
            raise ValueError("unqualified")
        self.scope = scope
        self.selected = selected
        self.expires = min(at + 0.050, deadline)
        self.deadline = deadline
        self.issued = at
        self.consumed = False

    def check(self, at, clear):
        err = reasons(self.selected, self.scope, at, self.deadline, clear)
        if at < self.issued or at >= self.expires:
            err.append("EXPIRED")
        return err

    def submit(self, now, clear, consume, call):
        if self.consumed:
            raise RuntimeError("USED")
        err = self.check(now(), clear())
        if err:
            return err
        self.consumed = True
        consume()
        err = self.check(now(), clear())
        if err:
            return err
        call()
        return []
