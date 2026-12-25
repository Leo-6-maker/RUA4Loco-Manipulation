"""Final release gate owned by a single serialized sender, not a second ROS writer."""

import math
from dataclasses import dataclass
from threading import RLock


@dataclass(frozen=True)
class Binding:
    session: str
    epoch: int
    token: str
    origin: float
    ticket: int
    obs: float
    ee_stamp: float
    frame: str
    target: tuple


def geometry(p):
    return (
        len(p) == 14
        and all(math.isfinite(v) for v in p)
        and all(abs(math.hypot(*p[j : j + 4]) - 1) < 1e-5 for j in (3, 10))
    )


class FinalGate:
    def __init__(self, session):
        self.session = session
        self.lock = RLock()
        self.epoch = -1
        self.revoked = set()
        self.used = set()
        self.live = None
        self.flight = set()
        self.evaluated = set()
        self.last = -1
        self.origin = math.inf

    def reset(self, epoch, origin):
        with self.lock:
            if epoch <= self.epoch or not math.isfinite(origin) or self.flight:
                return False
            self.live = None
            self.epoch = epoch
            self.last = -1
            self.origin = origin
            return True

    def authorize(self, item):
        with self.lock:
            if self.flight or self.live or item.token in self.revoked | self.used:
                return False
            if (item.session, item.epoch, item.origin) != (self.session, self.epoch, self.origin):
                return False
            if item.frame != "world" or not geometry(item.target) or item.ticket <= 0:
                return False
            if (
                not all(map(math.isfinite, (item.obs, item.ee_stamp)))
                or abs(item.obs - item.ee_stamp) > 1e-6
                or item.obs < self.origin
            ):
                return False
            self.live = item
            return True

    def revoke(self, token):
        with self.lock:
            self.revoked.add(token)
            if self.live and self.live.token == token:
                self.live = None
            return (
                "pending"
                if token in self.flight
                else "applied"
                if token in self.evaluated
                else "retired"
            )

    def acknowledge(self, token, stage):
        with self.lock:
            if token not in self.flight or stage not in ("consumed", "dropped", "applied"):
                return False
            if stage == "consumed":
                return True
            if stage == "applied":
                self.evaluated.add(token)
            self.flight.remove(token)
            return True

    def release(self, item, physical, dispatch, renew=False):
        with self.lock:
            if self.live != item or item.token in self.revoked:
                return "stale"
            if self.flight:
                return "pending"
            if (item.token in self.used) != renew:
                return "duplicate"
            ctx = physical()
            if not all(
                ctx.get(k) is True
                for k in ["authorized", "exclusive", "clock", "clear", "same_epoch", "enabled"]
            ):
                return "unknown"
            now = ctx["obs"]
            if (
                not math.isfinite(now)
                or now < item.obs
                or now <= self.last
                or abs(now - ctx["ee_stamp"]) > 1e-6
                or not math.isfinite(ctx["ee_stamp"])
            ):
                return "time"
            if not 0 <= ctx["age"] < 0.03 or (not renew and now - item.obs > 0.03):
                return "age"
            if ctx["payload"] != item.target:
                return "payload"
            if any(
                len(x) != 3 or not all(map(math.isfinite, x)) for x in (ctx["actual"], ctx["old"])
            ):
                return "geometry"
            if (
                max(math.dist(ctx["actual"], x) for x in (item.target[:3], ctx["old"])) > 0.010
                or math.dist(item.target[:3], ctx["old"]) > 0.010
            ):
                return "geometry"
            self.flight.add(item.token)
            self.used.add(item.token)
            self.last = now
            dispatch(now, item.target)
            return "renewed" if renew else "sent"


def prior_packet(mode, epoch, source_epoch, source_time, last_reset):
    """R29 never forwards inactive output into an armed or different generation."""
    return (
        mode in ("HOME", "HOLD")
        and epoch == source_epoch
        and math.isfinite(source_time)
        and source_time >= last_reset
    )
