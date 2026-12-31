"""Write-ahead command receipts. A committed send intent survives a missing RPC reply."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from threading import Lock

OPS = ("idle", "submit", "cancel", "grip", "release", "walk")


class Unresolved(RuntimeError):
    """Only read-only plant reconciliation may settle a command of uncertain disposition."""


class Withdrawn(Unresolved):
    """A local veto BEFORE send. This ID is permanently consumed."""


def check_proposal(packet: tuple[float, ...], epoch: int) -> int:
    if len(packet) != 12 or not all(map(math.isfinite, packet)):
        raise ValueError("malformed proposal")
    op, cid, version, x, y, z, dur, grip, credential, yaw, r1, r2 = packet
    if (
        op not in range(1, 6)
        or cid not in range(1, 2**31)
        or version != epoch
        or credential
        or r1
        or r2
    ):
        raise ValueError("op, id, epoch or reserved field")
    if op == 5 and (abs(x) > 0.45 or abs(y) > 0.32 or abs(z) > 0.65 or not 0.15 <= dur <= 6):
        raise ValueError("outside walk contract")
    if op == 1 and (math.hypot(x, y, z) > 0.300001 or not 0.4 <= dur <= 4):
        raise ValueError("outside arm contract")
    if (
        (op not in (1, 5) and any((x, y, z, dur)))
        or (op != 1 and yaw)
        or (op != 3 and grip)
        or not 0 <= grip <= 0.044
    ):
        raise ValueError("invalid payload")
    return int(cid)


class Journal:
    """One namespace per episode. Atomic uniqueness even with concurrent callers."""

    def __init__(self, path: Path, session: str):
        self.session = session
        self.lock = Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS journal (
          session TEXT, request INTEGER, owner TEXT, epoch INTEGER, op TEXT, digest TEXT,
          tick INTEGER, pending_ns INTEGER, terminal_ns INTEGER, state TEXT,
          PRIMARY KEY (session,request))""")

    def entries(self):
        with self.lock:
            self.db.row_factory = sqlite3.Row
            return [
                dict(r)
                for r in self.db.execute(
                    "SELECT * FROM journal WHERE session=? ORDER BY rowid", (self.session,)
                )
            ]

    def issue(self, packet, *, owner, epoch, tick, send: Callable[[], bool], retired_owner=None):
        cid = check_proposal(packet, epoch)
        op = OPS[int(packet[0])]
        digest = hashlib.sha256(
            json.dumps(list(map(float, packet)), allow_nan=False).encode()
        ).hexdigest()
        key = (self.session, cid)
        with self.lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old = self.db.execute(
                "SELECT digest,owner,state FROM journal WHERE session=? AND request=?", key
            ).fetchone()
            if old:
                if old[0] != digest or old[1] != owner:
                    raise ValueError("conflicting request")
                if old[2] == "sent":
                    return "duplicate"
                raise Unresolved(old[2])
            unresolved = self.db.execute(
                "SELECT owner, op, epoch, state FROM journal WHERE session=? AND state NOT IN ('sent','withdrawn')",
                (self.session,),
            ).fetchall()
            if unresolved:
                # A different, already fenced principal may still STOP. Never
                # replay a pending stop or use recovery to issue new motion.
                if not (
                    retired_owner
                    and retired_owner != owner
                    and op in ("cancel", "release")
                    and all(
                        r[0] == retired_owner
                        and r[1] in ("walk", "submit", "grip")
                        and r[2] == epoch - int(op == "release")
                        and r[3] == "unknown"
                        for r in unresolved
                    )
                ):
                    raise Unresolved("session fenced")
                if (
                    op == "release"
                    and not self.db.execute(
                        "SELECT 1 FROM journal WHERE session=? AND owner=? AND epoch=? AND op='cancel' AND state='sent'",
                        (self.session, owner, epoch - 1),
                    ).fetchone()
                ):
                    raise Unresolved("unconfirmed cancel")
            self.db.execute(
                "INSERT INTO journal VALUES(?,?,?,?,?,?,?,?,?,?)",
                (*key, owner, epoch, op, digest, tick, time.monotonic_ns(), None, "pending"),
            )
        state = "unknown"
        try:
            if send() is not True:
                raise Unresolved("send not confirmed")
            state = "sent"
        except Withdrawn:
            state = "withdrawn"
            raise
        finally:
            with self.lock, self.db:
                self.db.execute(
                    "UPDATE journal SET state=?,terminal_ns=? WHERE session=? AND request=?",
                    (state, time.monotonic_ns(), *key),
                )
        return state

    def reconcile(self, applications):
        """Attach plant evidence by ID, op and resulting epoch. Never replay."""
        indexed = {}
        for event in applications:
            indexed.setdefault(event["id"], []).append(event)
        out = []
        for row in self.entries():
            events = indexed.pop(row["request"], [])
            match = (
                row["state"] != "withdrawn"
                and len(events) == 1
                and events[0]["accepted"]
                and events[0]["event"] == row["op"]
                and events[0]["epoch"] == row["epoch"] + int(row["op"] in ("cancel", "release"))
            )
            rejected = (
                row["state"] != "withdrawn"
                and row["op"] == "submit"
                and len(events) == 1
                and events[0]["accepted"] is False
                and events[0]["event"] == "busy"
                and events[0]["epoch"] == row["epoch"]
            )
            out.append(
                {
                    **row,
                    "received": match,
                    "application": events[0] if match or rejected else None,
                    "disposition": "received"
                    if match
                    else "rejected"
                    if rejected
                    else "mismatch"
                    if events
                    else "withdrawn"
                    if row["state"] == "withdrawn"
                    else "unknown",
                }
            )
        return out, sorted(indexed)

    def close(self):
        self.db.close()
