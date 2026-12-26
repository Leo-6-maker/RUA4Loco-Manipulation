"""Transport-independent monitoring and single-flight admission for R16.

Timestamps supplied to the monitor are integer nanoseconds on one monotonic
clock. Only a source with independently validated provenance may call offer.
This module contains no actuator, transport or permission to run hardware.
"""

import hashlib
import math
import threading
from dataclasses import dataclass

LIMIT_NS = 100_000_000


class ChannelWatch:
    """Single reader/writer executor. Trip before processing even a fresh backlog."""

    def __init__(self, epoch, start_ns):
        self.epoch = epoch
        self.start = start_ns
        self.latest = {}
        self.stopped_at = self.due = None
        self.reason = ()
        self.last = start_ns
        self.peak = 0
        self.gaps = {"ac": 0, "bc": 0}

    def check(self, now):
        if self.stopped_at is not None:
            return False
        if now < self.last:
            self.stopped_at = now
            self.reason = ("clock",)
            return False
        self.last = now
        age = {k: now - self.latest.get(k, (0, self.start))[1] for k in self.gaps}
        self.peak = max(self.peak, *age.values())
        stale = tuple(k for k, v in age.items() if v > LIMIT_NS)
        if stale:
            self.reason = stale
            self.stopped_at = now
            self.due = now - max(age.values()) + LIMIT_NS + 1
            return False
        return len(self.latest) == len(self.gaps)

    def offer(self, ch, epoch, seq, source_ns, now):
        self.check(now)
        if self.stopped_at is not None or epoch != self.epoch or ch not in self.gaps:
            return False
        if (
            not all(type(x) is int for x in (source_ns, seq, now))
            or seq < 1
            or not self.start <= source_ns <= now
            or now - source_ns > LIMIT_NS
        ):
            return False
        if ch in self.latest:
            old, t = self.latest[ch]
            if seq <= old or source_ns <= t:
                return False
            self.gaps[ch] += seq - old - 1
        self.latest[ch] = (seq, source_ns)
        self.peak = max(self.peak, now - source_ns)
        return True


def angle(a, b):
    if (
        len(a) != 4
        or len(b) != 4
        or not all(math.isfinite(v) for v in (*a, *b))
        or any(abs(math.hypot(*q) - 1) > 1e-4 for q in (a, b))
    ):
        raise ValueError("quaternion")
    return 2 * math.acos(
        min(
            1,
            abs(sum(x * y for x, y in zip(a, b, strict=True))) / (math.hypot(*a) * math.hypot(*b)),
        )
    )


def barrier(distance, window, radius, *, other_radius=None):
    """Check the mandatory endpoint, or a separately established two-ball hypothesis."""
    if not len(window) or any(not math.isfinite(v) or v < 0 for v in (distance, radius, *window)):
        return ["INVALID"]
    errors = []
    if other_radius is None:
        if distance > radius:
            errors.append("ENDPOINT")
    elif not math.isfinite(other_radius) or other_radius < 0 or distance > other_radius + radius:
        errors.append("DISJOINT")
    if max(window) > radius + 1e-9:
        errors.append("WINDOW")
    return errors


@dataclass(frozen=True)
class Request:
    run: str
    epoch: str
    seq: int
    owner: str
    observation: str
    valid_from: int
    expires: int
    payload: bytes

    @property
    def digest(self):
        return hashlib.sha256(self.payload).hexdigest()

    @property
    def key(self):
        return (self.run, self.epoch, self.seq, self.digest)


class Transaction:
    """One request, one linearization point. The caller serializes the session."""

    def __init__(self, request):
        self.request = request
        self.lock = threading.Lock()
        self.sent = self.cancelled = self.received = None
        self.terminal = False

    def cancel(self, now):
        with self.lock:
            if self.cancelled is None:
                self.cancelled = now
            self.terminal = True
            return self.sent is not None

    def submit(self, now, epoch, owner, ready, send):
        with self.lock:
            r = self.request
            if self.terminal or self.sent is not None:
                return False
            if not (
                ready
                and r.epoch == epoch
                and owner == r.owner
                and owner
                and r.run
                and r.observation
                and r.seq > 0
                and r.payload
                and r.valid_from <= now < r.expires
            ):
                self.terminal = True
                return False
            self.sent = now
            send(r.payload)
            return True

    def receipt(self, now, epoch, key):
        with self.lock:
            if (
                self.terminal
                or self.received is not None
                or epoch != self.request.epoch
                or key != self.request.key
                or self.sent is None
                or not self.sent <= now < self.request.expires
            ):
                return False
            self.received = now
            return True


def attribution(expected, observed, exclusive, distinct, dim):
    if dim != 7:
        return "FAILED"
    if not expected or not observed or not exclusive or not distinct:
        return "UNKNOWN"
    return "VERIFIED" if expected == observed else "FAILED"


def physical(progress, rms, peak, covered):
    """Necessary E003-C effect gates. The original scorer must also pass."""
    return bool(
        covered
        and all(math.isfinite(x) for x in (progress, rms, peak))
        and progress >= 0.004
        and 0 <= rms <= 0.010
        and rms <= peak <= 0.020
    )


def cancellation(start, end, request, hold, last_used, drift):
    return (
        all(math.isfinite(v) for v in (start, end, request, hold, last_used, drift))
        and start <= request <= hold < end
        and start <= last_used <= hold
        and 0 <= drift <= 0.05
    )


class ReferenceLane:
    """Hold the active slot even on timeouts. A confirmed stop is needed to release it."""

    def __init__(self, run, epoch, owner):
        self.scope = (run, epoch, owner)
        self.active = None
        self.last = 0
        self.lock = threading.Lock()

    def register(self, r):
        with self.lock:
            if self.active or r.seq <= self.last or (r.run, r.epoch, r.owner) != self.scope:
                raise ValueError("occupied or out of generation")
            self.last = r.seq
            self.active = Transaction(r)
            return self.active

    def close(self, key, at, *, mode_hold=False, drained=False):
        with self.lock:
            t = self.active
            if t is None or t.request.key != key:
                return False
            if t.cancelled is None or at < t.cancelled:
                return False
            if t.sent is not None and not (mode_hold and drained):
                return False
            self.active = None
            return True


def reconcile(windows, *, start, stop, hold, epoch, expected, exclusive):
    """Match complete window digests in one clock domain. No inferred policy ID."""
    chain = {
        "published": "UNKNOWN",
        "solver": "UNKNOWN",
        "applied": "UNKNOWN",
        "drain": "UNKNOWN",
        "selected_policy": "UNKNOWN",
    }
    if not exclusive or not expected or not start <= stop <= hold:
        return chain
    offered, matched, used = set(), set(), set()
    last = start
    for at, kind, scope, token, dim in windows:
        if scope != epoch:
            continue
        if at < last:
            raise ValueError("unordered evidence")
        last = at
        if kind == "disabled_hold":
            if dim != 7 or token in expected:
                chain["drain"] = "FAILED"
            continue
        if kind == "drained":
            if at >= hold and chain["drain"] != "FAILED":
                chain["drain"] = "VERIFIED"
            continue
        if kind not in ("published", "solver", "applied"):
            raise ValueError("unknown receipt")
        if at >= hold or dim != 7 or token not in expected:
            chain["drain" if at >= hold else kind] = "FAILED"
            continue
        if kind == "published":
            if at >= stop:
                chain["drain"] = "FAILED"
            offered.add(token)
        elif kind == "solver" and token in offered:
            matched.add(token)
        elif kind == "applied" and token in matched:
            used.add(token)
        else:
            chain[kind] = "FAILED"
    for k, data in (("published", offered), ("solver", matched), ("applied", used)):
        if data == set(expected) and chain[k] == "UNKNOWN":
            chain[k] = "VERIFIED"
    return chain
