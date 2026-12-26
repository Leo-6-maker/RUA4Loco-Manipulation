"""One WBC generation. Source-time supervision and a serialized fixture-only owner."""

import math
from dataclasses import dataclass

from .continuous import LIMIT_NS, ChannelWatch, angle
from .revocation import Authority


class Early:
    """Drive feed and check on a dedicated reader. Never renew an epoch in place."""

    def __init__(self, epoch, stop):
        self.epoch = epoch
        self.stop = stop
        self.reason = None
        self.entered = None
        self.ready_at = None
        self.watch = None
        self.closed = False
        self.first = None
        self.last = None

    def enter(self, now):
        if self.closed or self.entered is not None or self.reason or not self.epoch:
            return False
        self.entered = self.last = now
        return True

    def trip(self, reason):
        if not self.closed and self.reason is None:
            self.reason = reason
            self.stop(reason)
        return False

    def check(self, now):
        if self.closed or self.reason or self.entered is None:
            return False
        if type(now) is not int or now < self.last:
            return self.trip("clock")
        self.last = now
        if self.watch is None:
            if self.first and now - self.wait_since > LIMIT_NS:
                return self.trip("partial")
            return False
        return self.watch.check(now) or self.trip("expired")

    def feed(self, key, epoch, seq, source, now):
        self.check(now)
        if self.closed or self.reason or self.entered is None:
            return False
        if (
            key not in ("ac", "bc")
            or epoch != self.epoch
            or type(source) is not int
            or type(seq) is not int
            or seq < 1
            or not 0 <= now - source <= LIMIT_NS
        ):
            return self.trip("source")
        if source < self.entered:
            return self.trip("old") if self.first else False
        if self.first is None:
            self.wait_since = source
            self.first = (key, seq, source)
            return False
        if self.watch is None:
            old, n, t = self.first
            if key == old:
                if seq <= n or source <= t:
                    return self.trip("order")
                self.first = (key, seq, source)
                return False
            self.watch = ChannelWatch(epoch, min(t, source))
            if not self.watch.offer(old, epoch, n, t, now):
                return self.trip("initial")
        if not self.watch.offer(key, epoch, seq, source, now):
            return self.trip("order")
        if self.ready_at is None:
            self.ready_at = now
        return self.check(now)

    def close(self):
        self.closed = True


def locate(anchor, pose, noise_m):
    """Position distinguishability only. Never infers delivery or clearance."""
    if len(anchor) != 7 or len(pose) != 7 or not 0 <= noise_m < 0.01:
        return False
    try:
        angle(anchor[3:], pose[3:])
    except ValueError:
        return False
    return noise_m < math.dist(anchor[:3], pose[:3]) <= 0.01


@dataclass(frozen=True)
class Snapshot:
    authority: Authority
    request: str
    version: str
    wire: bytes
    synchronized: bool
    healthy: bool
    exclusive: bool
    world: bool
    no_competitor: bool
    clearance: bool

    def permits(self, p):
        return (
            self.authority == p.authority
            and self.request == p.key
            and bool(self.version)
            and self.wire == p.body
            and all(
                v is True
                for v in (
                    self.synchronized,
                    self.healthy,
                    self.exclusive,
                    self.world,
                    self.no_competitor,
                    self.clearance,
                )
            )
        )


class SinglePoint:
    """Test owner. Immutable pose across refresh, fresh version on each review."""

    def __init__(self, ledger, permit):
        self.ledger = ledger
        self.permit = permit

    def cancel(self, stop):
        return self.ledger.cancel(self.permit, stop)

    def publish(self, seq, clock, prepared, read, transfer):
        p = self.permit
        if not prepared.permits(p):
            return False
        if seq == 1 and (prepared.version != p.version or not self.ledger.bind(p, clock())):
            return False
        return self.ledger.tick(p, seq, clock, lambda: read() == prepared, transfer)
