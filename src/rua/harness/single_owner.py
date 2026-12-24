"""Frozen-solver fixture only. One final port on the existing target publisher.

No concurrent controller, dynamics, implicit acknowledgements or native authority.
The caller serializes all input updates and revocations on the owner executor.
"""

import math
import struct
from dataclasses import dataclass

from .continuous import LIMIT_NS, angle
from .early_guard import SinglePoint, Snapshot
from .revocation import Authority, Ledger, Permit

MARGIN_NS = 5_000_000  # one source period reserved in the *fixture* deadline


def pose_bytes(value):
    if len(value) != 7 or not all(math.isfinite(v) for v in value):
        raise ValueError("pose")
    angle(value[3:], value[3:])
    return struct.pack("<7d", *value)


@dataclass(frozen=True)
class OwnerView:
    authority: Authority
    intent: str
    request_seq: int
    bound: str
    version: str
    frame: str
    reset: bool
    enabled: bool
    exclusive: bool
    undisputed: bool
    base_empty: bool
    fixed_input: bool
    observed: int
    measured: int
    requested: int
    observation_time: float
    ee_time: float
    times: tuple[float, ...]
    states: tuple[tuple[float, ...], ...]
    inputs: tuple[tuple[float, ...], ...]
    actual: tuple[float, ...]
    anchor: tuple[float, ...]

    def review(self, p, now, previous):
        if not p.valid(self.authority, now) or not all(
            v is True
            for v in (
                self.reset,
                self.enabled,
                self.exclusive,
                self.undisputed,
                self.base_empty,
                self.fixed_input,
            )
        ):
            return "scope"
        if self.intent != p.key or type(self.request_seq) is not int or self.request_seq != p.seq:
            return "intent"
        if not self.version or self.bound != p.version or self.frame != "world":
            return "binding"
        if not previous and self.version != p.version:
            return "version"
        if type(self.requested) is not int or not p.since <= self.requested <= now:
            return "request clock"
        if previous and (
            self.version == previous.version
            or self.requested != previous.requested
            or self.observation_time <= previous.observation_time
            or self.observed <= previous.observed
            or self.measured <= previous.measured
            or self.anchor != previous.anchor
        ):
            return "refresh"
        ages = [self.observed, self.measured]
        if previous is None:
            ages.append(self.requested)
        if now + MARGIN_NS >= p.until or not all(
            type(t) is int and 0 < t <= now and now + MARGIN_NS - t <= LIMIT_NS for t in ages
        ):
            return "deadline"
        if not (
            math.isfinite(self.ee_time)
            and self.observation_time == self.ee_time
            and self.times == (self.observation_time,)
        ):
            return "observation"
        if len(self.states) != 1 or self.inputs != ((0.0,) * 12,):
            return "shape"
        value = self.states[0]
        try:
            if (
                pose_bytes(value) != p.body
                or not pose_bytes(self.actual)
                or not pose_bytes(self.anchor)
            ):
                return "payload"
            if max(math.dist(y[:3], value[:3]) for y in (self.actual, self.anchor)) > 0.01:
                return "geometry"
        except (TypeError, OverflowError, ValueError):
            return "payload"
        return None

    def snapshot(self):
        return Snapshot(
            self.authority,
            self.intent,
            self.version,
            pose_bytes(self.states[0]),
            self.observation_time == self.ee_time,
            self.enabled,
            self.exclusive,
            self.frame == "world",
            self.undisputed and self.base_empty,
            self.fixed_input,
        )


class FrozenPort:
    """One permit. Delivery is irrevocable even if the receiver later times out."""

    def __init__(self, ledger, permit):
        self.db, self.permit = ledger, permit
        self.point = SinglePoint(ledger, permit)
        self.previous = None
        self.closed = False
        self.reason = None
        self.seq = 1
        self.checked_at = None

    def cancel(self, stop):
        self.closed = True
        return self.point.cancel(stop)

    def reject(self, why):
        self.reason = self.reason or why
        self.cancel(lambda: None)
        return False

    def publish(self, prepared, read, clock, transfer):
        if self.closed:
            return False
        if self.db.pending:
            return self.reject("pending")
        start = clock()
        why = prepared.review(self.permit, start, self.previous)
        if why:
            return self.reject(why)

        def final():
            v = read()
            now = clock()
            if v != prepared or now < start or v.review(self.permit, now, self.previous):
                return None
            return v.snapshot()

        def last():
            # Ledger calls this again at the atomic release point.
            now = clock()
            self.checked_at = now
            if now < start or prepared.review(self.permit, now, self.previous):
                self.cancel(lambda: None)
            return now

        try:
            ok = self.point.publish(self.seq, last, prepared.snapshot(), final, transfer)
        except BaseException:
            self.closed = True
            self.reason = "unresolved"
            raise
        if not ok:
            return self.reject("recheck")
        self.previous = prepared
        self.seq += 1
        return True


class OneInstallation(Ledger):
    """A solver receipt never proves the previous policy has ceased to act.

    Permit a fresh intake after an unsent rejection on this serial executor.
    Any committed packet consumes the graph. On reopen allow only queries.
    """

    def __init__(self, authority, path):
        super().__init__(authority, path)
        self.consumed = self.db.execute("SELECT 1 FROM journal LIMIT 1").fetchone() is not None

    def request(self, p, now):
        if self.consumed:
            if not isinstance(p, Permit):
                return "REJECT"
            if not self.db.execute("SELECT 1 FROM journal WHERE id=?", (p.key,)).fetchone():
                return "BLOCK"
        return super().request(p, now)

    def tick(self, p, seq, clock, review, deliver):
        def once():
            self.consumed = True
            deliver()

        return super().tick(p, seq, clock, review, once)
