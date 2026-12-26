"""One external successor per predecessor. No native provider is registered here.

A committed INTENT with no durable acknowledgement always needs reconciliation.
No automatic retries or exactly-once delivery assumption. Exit handling is independent.
"""

import json
import os
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from math import isfinite

from rua.harness.evidence import canonical, digest

VERSION = "rua.sys0.r8.verified-handoff.v1"
EDGES = {
    ("STEP", "close"): ("reopen", {"target_m": 0.040}),
    ("MACRO", "stance"): ("fingers", {}),
    ("MACRO", "fingers"): ("observe", {}),
}
INERT = digest([VERSION, "inert-only", [[*edge, *dest] for edge, dest in EDGES.items()]])


@dataclass(frozen=True)
class Scope:
    campaign: str
    episode: str
    provider: str
    contract: str
    boundary: str


@dataclass(frozen=True)
class Evidence:
    scope: Scope
    parent: str
    predecessor: str
    sequence: int
    received: float
    reference: str
    sample_digest: str
    provider_status: str
    physical_effect: str
    evidence_quality: str
    protected: bool
    exclusive: bool
    payload: str
    remaining: int
    deadline: float


def check(scope, req, obs, now):
    if obs.protected is not False:
        return "PROTECTION"
    if obs.exclusive is not True:
        return "NO_CONTROL"
    if obs.payload != "empty":
        return "UNKNOWN_PAYLOAD"
    if (
        scope != obs.scope
        or not all(asdict(scope).values())
        or scope.contract != VERSION
        or scope.provider != INERT
    ):
        return "IDENTITY"
    if (
        req.episode != scope.episode
        or req.version != scope.contract
        or not req.parent
        or req.parent != obs.parent
        or not req.request
        or req.request == req.parent
        or req.observation != obs.reference
        or not obs.reference
        or not obs.sample_digest
        or type(obs.sequence) is not int
        or obs.sequence < 0
        or req.frame != "finger_slide"
        or req.requirements != ("empty", "exclusive", "fresh")
    ):
        return "REQUEST"
    if EDGES.get((scope.boundary, obs.predecessor)) != (req.skill, req.parameters):
        return "BOUNDARY"
    if (
        not all(map(isfinite, (now, req.deadline, obs.received, obs.deadline)))
        or now < obs.received
    ):
        return "CLOCK"
    if (
        now >= req.deadline
        or req.deadline != obs.deadline
        or obs.remaining != 1
        or req.deadline - obs.received > 0.500000001
    ):
        return "BUDGET"
    if obs.provider_status != "COMPLETED":
        return "RECEIPT"
    if obs.evidence_quality != "VALID":
        return "EVIDENCE"
    if obs.physical_effect != "PASS":
        return "EFFECT"
    if now - obs.received > 0.100:
        return "STALE"
    return "OK"


class Book:
    """SQLite serializes competing callers. Only the issuing session can consume."""

    def __init__(self, path, scope, now=time.monotonic):
        self.path, self.scope, self.now = path, scope, now
        self.session = uuid.uuid4().hex
        self.pid = os.getpid()
        with self.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS permits(
                episode TEXT NOT NULL, edge TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
                token TEXT UNIQUE, session TEXT, body TEXT, evidence TEXT,
                issued REAL, expires REAL, state TEXT, busy INTEGER UNIQUE)""")
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, at REAL, kind TEXT, record TEXT)""")

    @contextmanager
    def tx(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def event(self, db, kind, **data):
        db.execute(
            "INSERT INTO events(at,kind,record) VALUES(?,?,?)",
            (self.now(), kind, canonical(dict(data, mono_ns=time.monotonic_ns()))),
        )

    def events(self):
        with self.tx() as db:
            return [
                dict(id=i, at=at, kind=k, **json.loads(v))
                for i, at, k, v in db.execute("SELECT * FROM events ORDER BY id")
            ]

    def pending(self):
        with self.tx() as db:
            return [r[0] for r in db.execute("SELECT request_id FROM permits WHERE state='INTENT'")]

    def revoke(self, token):
        with self.tx() as db:
            changed = db.execute(
                "UPDATE permits SET state='REVOKED',busy=NULL WHERE token=? AND state='READY'",
                (token,),
            ).rowcount
            self.event(db, "REVOKE", token=token, changed=changed)
            return bool(changed)


def prepare(book, req, obs, *, refresh=None):
    episode = digest([book.scope.campaign, book.scope.episode])
    edge = digest([episode, obs.predecessor])
    key = digest([book.scope.campaign, book.scope.episode, req.request])
    with book.tx() as db:
        if db.execute(
            """SELECT 1 FROM permits WHERE edge=? OR request_id=? OR busy=1 OR
               (episode=? AND state!='ACK')""",
            (edge, key, episode),
        ).fetchone():
            book.event(db, "DENY", request=req.request, reason="RESERVED")
            return None
        db.execute(
            "INSERT INTO permits(episode,edge,request_id,session,state,busy) VALUES(?,?,?,?,'CHECK',1)",
            (episode, edge, key, book.session),
        )
        reason = check(book.scope, req, obs, book.now())
        book.event(db, "CHECK", request=req.record(), evidence=asdict(obs), reason=reason)
        reread = reason == "STALE" and refresh is not None
        if reread:
            book.event(db, "REREAD", request=req.request)
    if reread:
        old = obs
        obs = refresh()
        if (
            obs.received <= old.received
            or obs.sequence <= old.sequence
            or obs.predecessor != old.predecessor
        ):
            reason = "STALE"
        else:
            reason = check(book.scope, req, obs, book.now())
    with book.tx() as db:
        now = book.now()
        if reason == "OK":
            reason = check(book.scope, req, obs, now)
        if reason != "OK":
            db.execute("UPDATE permits SET state='DENIED',busy=NULL WHERE edge=?", (edge,))
            book.event(db, "DENY", request=req.request, reason=reason, evidence=asdict(obs))
            return None
        token = uuid.uuid4().hex
        expires = min(now + 0.05, req.deadline)
        db.execute(
            """UPDATE permits SET token=?,body=?,evidence=?,issued=?,expires=?,state='READY'
                      WHERE edge=?""",
            (token, canonical(req.record()), canonical(asdict(obs)), now, expires, edge),
        )
        book.event(
            db, "PERMIT", token=token, request=req.record(), evidence=asdict(obs), expires=expires
        )
    return token


def validate(book, row, req, obs):
    now = book.now()
    reason = check(book.scope, req, obs, now)
    if reason != "OK":
        return reason
    if now < row["issued"] or now >= row["expires"]:
        return "EXPIRED"
    if row["session"] != book.session or book.pid != os.getpid():
        return "SESSION"
    if canonical(req.record()) != row["body"]:
        return "REQUEST_CHANGED"
    if canonical(asdict(obs)) != row["evidence"]:
        return "STATE_CHANGED"
    return "OK"


def dispatch(book, token, req, snapshot, submit):
    """Submit after durable consumption and a last public read. Never resend."""
    req = replace(req, parameters=dict(req.parameters))
    with book.tx() as db:
        row = db.execute("SELECT * FROM permits WHERE token=?", (token,)).fetchone()
        if row is None or row["state"] != "READY":
            reason = "RECONCILE" if row and row["state"] == "INTENT" else "NO_PERMIT"
            book.event(db, "DENY", request=req.request, token=token, reason=reason)
            return reason
        obs = snapshot()
        reason = validate(book, row, req, obs)
        if reason != "OK":
            db.execute("UPDATE permits SET state='INVALID',busy=NULL WHERE token=?", (token,))
            book.event(
                db, "DENY", request=req.request, token=token, reason=reason, evidence=asdict(obs)
            )
            return reason
        db.execute("UPDATE permits SET state='INTENT' WHERE token=?", (token,))
        book.event(db, "INTENT", request=req.record(), token=token, consumed=True)
    obs = snapshot()
    reason = validate(book, row, req, obs)
    if reason != "OK":
        with book.tx() as db:
            db.execute("UPDATE permits SET state='CANCELLED',busy=NULL WHERE token=?", (token,))
            book.event(
                db, "DENY", request=req.request, token=token, reason=reason, evidence=asdict(obs)
            )
        return reason
    ack = submit(req, token)
    with book.tx() as db:
        if ack != (req.request, token):
            book.event(db, "UNCONFIRMED", request=req.request, token=token)
            return "RECONCILE"
        db.execute("UPDATE permits SET state='ACK',busy=NULL WHERE token=?", (token,))
        book.event(db, "ACK", request=req.request, token=token)
    return "ACK"
