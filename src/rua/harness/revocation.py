"""Test-only single-owner commit journal. No device or transport dependencies.

Only the trusted issuer calls request. A wire reader may present a previously
issued grant, never create one. Control events use a single serial executor.
The independent safety interrupt calls inhibit before scheduling cancellation.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from threading import Event

from .handoff_window import successor


@dataclass(frozen=True)
class Authority:
    run: str
    session: str
    owner: str
    boot: str
    mode: str


@dataclass(frozen=True)
class Permit:
    authority: Authority
    key: str
    seq: int
    since: int
    until: int
    version: str
    body: bytes
    scope: str = "test"
    clock: str = "monotonic_ns"

    def valid(self, a, now):
        return (
            self.authority == a
            and all(vars(a).values())
            and self.key
            and self.version
            and type(self.body) is bytes
            and bool(self.body)
            and self.scope == "test"
            and self.clock == "monotonic_ns"
            and all(type(n) is int for n in (self.seq, self.since, self.until, now))
            and self.seq > 0
            and 0 <= self.since <= now < self.until
        )

    def fingerprint(self):
        fields = [
            vars(self.authority),
            self.key,
            self.seq,
            self.since,
            self.until,
            self.version,
            self.scope,
            self.clock,
            hashlib.sha256(self.body).hexdigest(),
        ]
        return json.dumps(fields, sort_keys=True)


class Ledger:
    """One writer per resource. Durable intake precedes consumption.

    Crash while active is ambiguous, even if the last recorded set was empty.
    A new process needs a new authority. No implicit recovery of an old lease.
    """

    def __init__(self, authority, path=":memory:"):
        self.authority = authority
        self.db = sqlite3.connect(path)
        with self.db:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS journal (id TEXT PRIMARY KEY, fp TEXT, seq INTEGER, status TEXT, pending TEXT)"
            )
            self.db.execute("UPDATE journal SET status='UNKNOWN' WHERE status='ACTIVE'")
        self.active = None
        self.bound = False
        self.stop = Event()
        self.last = 0
        self.pending = set()

    def close(self):
        self.db.close()

    def query(self, key):
        row = self.db.execute("SELECT status,pending FROM journal WHERE id=?", (key,)).fetchone()
        if row is None:
            return "UNKNOWN", ()
        return row[0], tuple(json.loads(row[1]))

    def request(self, p, now):
        if (
            not isinstance(p, Permit)
            or not isinstance(p.authority, Authority)
            or type(p.body) is not bytes
        ):
            return "REJECT"
        prior = self.db.execute("SELECT fp FROM journal WHERE id=?", (p.key,)).fetchone()
        if prior:
            return "QUERY" if prior[0] == p.fingerprint() else "CONFLICT"
        if not p.valid(self.authority, now):
            return "REJECT"
        if self.db.execute(
            "SELECT 1 FROM journal WHERE pending!='[]' OR status IN ('UNKNOWN','ACTIVE')"
        ).fetchone():
            return "BLOCK"
        high = self.db.execute("SELECT max(seq) FROM journal").fetchone()[0]
        if high is not None and p.seq <= high:
            return "REJECT"
        with self.db:
            self.db.execute(
                "INSERT INTO journal VALUES(?,?,?,'ACTIVE','[]')", (p.key, p.fingerprint(), p.seq)
            )
        self.active = p
        self.stop = Event()
        self.last = 0
        self.bound = False
        self.pending = set()
        return "NEW"

    def valid(self, p, now):
        return (
            self.active is not None
            and p == self.active
            and not self.stop.is_set()
            and p.valid(self.authority, now)
        )

    def bind(self, p, now):
        if not self.valid(p, now) or self.bound:
            return False
        self.bound = True
        return True

    def _record(self, p, status):
        with self.db:
            self.db.execute(
                "UPDATE journal SET status=?,pending=? WHERE id=?",
                (status, json.dumps(sorted(self.pending)), p.key),
            )

    def tick(self, p, seq, clock, review, deliver):
        """review may yield. The final step hands off once, with no ACK wait."""
        if not self.bound or type(seq) is not int or seq != self.last + 1 or review() is not True:
            return False
        if not self.bound or seq != self.last + 1 or not self.valid(p, clock()):
            return False
        self.last = seq
        self.pending.add(seq)
        try:
            deliver()
        except BaseException:
            self.stop.set()
            self.active = None
            self._record(p, "UNKNOWN")
            raise
        if self.active == p:
            self._record(p, "ACTIVE")
        return True

    def inhibit(self, p, stop):
        if self.active is None or self.active != p:
            return False
        self.stop.set()
        stop()
        return True

    def cancel(self, p, stop):
        if not self.inhibit(p, stop):
            return False
        self.active = None
        self.bound = False
        self._record(p, "CANCELLED")
        return True

    def retire(self, p, seq):
        """Only after independently correlating delivery for this exact window."""
        if type(seq) is not int:
            return False
        status, waiting = self.query(p.key)
        if status == "UNKNOWN" or seq not in waiting:
            return False
        if (
            self.db.execute("SELECT fp FROM journal WHERE id=?", (p.key,)).fetchone()[0]
            != p.fingerprint()
        ):
            return False
        self.pending = set(waiting) - {seq}
        self._record(p, status)
        return True


def judges(terminal, enabled, local, accounted, effect, guard):
    j0 = terminal is True
    j1 = j0 and enabled is True and local is True
    j2 = (
        j1
        and successor("VERIFIED", "VERIFIED" if effect is True else "UNKNOWN", guard, accounted)
        == "ELIGIBLE"
    )
    return j0, j1, j2
