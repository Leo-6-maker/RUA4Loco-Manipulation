"""Request-level accounting above a frozen, identity-free trajectory transport."""

from dataclasses import dataclass, field
from threading import RLock

from rua.harness.continuous import Transaction


@dataclass
class Installation:
    ticket: Transaction
    boot: str
    mode: str
    until: int
    width: int
    journal: list = field(default_factory=list)
    rejected: str | None = None
    closed: bool = False
    installed: int = 0
    pending: dict = field(default_factory=dict)
    last: int = 0
    lock: object = field(default_factory=RLock)

    def __post_init__(self):
        if (
            not self.mode
            or not self.boot
            or self.width not in (7, 14)
            or self.until <= self.ticket.request.valid_from
        ):
            raise ValueError("invalid lease")

    def cancel(self, now, why="REVOKED"):
        with self.lock:
            self.ticket.cancel(now)
            self.closed = True
            self.journal.append((now, why))
            return False

    def send(self, now, boot, mode, owner, reset, ready, send):
        with self.lock:
            if self.closed or self.ticket.sent is not None:
                return False
            if not reset or (boot, mode) != (self.boot, self.mode) or now >= self.until:
                return self.cancel(now, "NO_AUTHORITY")
            if not self.ticket.submit(now, self.ticket.request.epoch, owner, ready, send):
                return self.cancel(now, "REFUSED")
            self.journal.append((now, "SENT"))
            return True

    def window(self, now, boot, mode, seq, digest, width):
        with self.lock:
            if (
                self.closed
                or self.ticket.received is None
                or now < max(self.last, self.ticket.received)
                or (boot, mode) != (self.boot, self.mode)
                or now >= self.until
                or width != self.width
                or seq != len(self.pending) + 1
                or digest in self.pending.values()
            ):
                self.rejected = "WINDOW"
                return self.cancel(now, "WINDOW")
            self.pending[seq] = digest
            self.last = now
            self.journal.append((now, "PUBLISHED", seq, digest))
            return True

    def carried(self, now, boot, mode, seq, digest):
        with self.lock:
            if (
                self.closed
                or (boot, mode) != (self.boot, self.mode)
                or not self.last <= now < self.until
                or seq != self.installed + 1
                or self.pending.get(seq) != digest
            ):
                self.rejected = "CARRY"
                return self.cancel(now, "CARRY")
            self.installed = seq
            self.last = now
            self.journal.append((now, "CARRIED", seq, digest))
            return True

    def outcome(self):
        return dict(
            dispatch="VERIFIED" if self.ticket.sent is not None else "NOT_RUN",
            installation="FAILED"
            if self.rejected
            else "VERIFIED"
            if self.installed and self.installed == len(self.pending)
            else "UNKNOWN",
            adopted="UNKNOWN",
            physical="NOT_RUN",
            stop="UNKNOWN",
            retry=False,
            allow_next=False,
        )
