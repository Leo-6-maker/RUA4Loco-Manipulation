"""Evidence-scoped requests. No engine, provider transport or scoring truth."""

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from math import acos, isfinite, sqrt

SCHEMA = "rua.sys0.r6.wbc-harness.v2"


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(canonical(data).encode()).hexdigest()


@dataclass(frozen=True)
class Request:
    episode: str
    request: str
    parent: str | None
    skill: str
    parameters: dict
    observation: str
    deadline: float
    frame: str = "world"
    requirements: tuple = ("empty", "exclusive", "fresh")
    version: str = SCHEMA

    def record(self):
        return dict(asdict(self), parameter_digest=digest(self.parameters))


@dataclass(frozen=True)
class Event:
    source: str
    sequence: int
    basis: str
    sim_s: float
    received: float
    state: dict
    selected_id: str | None = None


@dataclass(frozen=True)
class Result:
    request: str
    provider_status: str
    dispatch: str
    motion_stop: str
    effect: str
    reason: str
    evidence_refs: list
    remaining_budget: float
    allowed_next: list
    missing: list
    rereads: int
    decided: float

    @property
    def advance(self):
        return self.effect == "VERIFIED" and self.reason == "OK"


class Journal:
    """Commit intent before I/O. Unresolved calls latch across process exits."""

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY, body TEXT NOT NULL, result TEXT, pending INTEGER UNIQUE)"
        )

    def claim(self, request):
        body = canonical(request.record())
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT body,result FROM calls WHERE id=?", (request.request,)
            ).fetchone()
            if old:
                if body != old[0]:
                    return "CONFLICT"
                return Result(**json.loads(old[1])) if old[1] else "RECONCILE"
            if db.execute("SELECT 1 FROM calls WHERE pending=1").fetchone():
                return "RECONCILE"
            db.execute("INSERT INTO calls VALUES (?,?,NULL,1)", (request.request, body))
        return None

    def finish(self, result):
        latch = result.reason in ("UNCONFIRMED", "PROTECTION", "OWNERSHIP_LOST", "UNKNOWN_PAYLOAD")
        with self.db as db:
            cur = db.execute(
                "UPDATE calls SET result=?, pending=? WHERE id=? AND result IS NULL",
                (canonical(asdict(result)), 1 if latch else None, result.request),
            )
            if cur.rowcount != 1:
                raise RuntimeError("unclaimed")
        return result


def angle(a, b):
    if len(a) != 4 or len(b) != 4 or not all(isfinite(x) for x in (*a, *b)):
        raise ValueError("quaternion")

    def unit(q):
        return sqrt(sum(x * x for x in q))

    if any(abs(unit(x) - 1) > 1e-4 for x in (a, b)):
        raise ValueError("unit")
    return 2 * acos(
        min(1, abs(sum(x * y for x, y in zip(a, b, strict=True))) / (unit(a) * unit(b)))
    )


def admission(req, ev, now):
    s = ev.state
    if s.get("protected") is not False:
        return "PROTECTION" if s.get("protected") else "UNKNOWN_PROTECTION"
    if s.get("ownership") is not True:
        return "OWNERSHIP_LOST"
    if s.get("payload") != "empty":
        return "UNKNOWN_PAYLOAD"
    if not isfinite(now) or now >= req.deadline:
        return "TIMEOUT"
    if req.version != SCHEMA or ev.source != req.episode or ev.sequence < 1 or not ev.basis:
        return "IDENTITY"
    if req.frame != "world" or not s.get("transform"):
        return "MISSING_TRANSFORM"
    if not s.get("standing"):
        return "UNSTABLE"
    if req.skill == "reach":
        offsets = s.get("offsets_m")
        if not offsets or not all(isfinite(x) and x >= 0 for x in offsets):
            return "INCOMPLETE_PATH"
        if max(offsets) > 0.010:
            return "REFERENCE_OUT_OF_BOUNDS"
    if s.get("capability") != "VERIFIED":
        return "UNSUPPORTED"
    if not isfinite(ev.sim_s) or ev.sim_s < 0 or not 0 <= now - ev.received <= 0.1:
        return "STALE_OBSERVATION"
    return "OK"


def terminal(status, protected, observed, valid):
    if protected:
        return "PROTECTION", "FAILED"
    if not observed:
        return "NO_EVIDENCE", "UNKNOWN"
    if status in {"FAILED", "CANCELLED"} or not valid:
        return "EFFECT_MISSING", "FAILED"
    return "OK", "VERIFIED"


def confirmed_stop(ack, mode, late, arm_drift):
    return bool(
        ack and mode == "HOLD" and late == 0 and arm_drift is not None and 0 <= arm_drift <= 0.05
    )


def execute_evidenced(journal, request, backend, first, *, allow_reread=False):
    """Backend owns time. start/step here consume a public service response only."""
    value = journal.claim(request)
    if value is not None:
        return value
    refs = []
    dispatch = "NONE"
    status = "UNKNOWN"
    reads = 0

    def finish(reason, effect="UNKNOWN"):
        t = backend.now()
        options = ["QUERY", "EXIT"] if effect == "VERIFIED" else ["ESCALATE", "EXIT"]
        if reason == "UNCONFIRMED":
            options = ["RECONCILE"]
        return journal.finish(
            Result(
                request.request,
                status,
                dispatch,
                "UNKNOWN" if reason == "UNCONFIRMED" else "NOT_APPLICABLE",
                effect,
                reason,
                refs,
                max(0, request.deadline - t),
                options,
                (["provider_status"] if status == "UNKNOWN" else [])
                + (["physical_effect"] if effect == "UNKNOWN" else []),
                reads,
                t,
            )
        )

    ev = first
    refs.append(asdict(ev))
    why = admission(request, ev, backend.now())
    if why == "STALE_OBSERVATION" and allow_reread:
        reads = 1
        ev = backend.reread()
        if ev is None:
            return finish("NO_EVIDENCE")
        refs.append(asdict(ev))
        if (
            ev.sequence <= first.sequence
            or ev.sim_s <= first.sim_s
            or ev.received <= first.received
        ):
            return finish("STALE_OBSERVATION")
        why = admission(request, ev, backend.now())
    if why != "OK":
        return finish(why)
    try:
        dispatch = "ATTEMPTED"
        backend.start(request, ev)
        dispatch = "SENT"
        reply = backend.step()
    except (OSError, RuntimeError, TimeoutError):
        return finish("UNCONFIRMED")
    if reply is None:
        return finish("UNCONFIRMED")
    status, returned = reply
    dispatch = "RECEIVED"
    if returned != ev:
        refs.append(asdict(returned))
    why = admission(request, returned, backend.now())
    if why != "OK":
        return finish(why, "FAILED" if why == "PROTECTION" else "UNKNOWN")
    why, effect = terminal(status, False, returned == ev, returned.state["standing"])
    return finish(why, effect)


def agent(result):
    if isinstance(result, str):
        return "RECONCILE" if result == "RECONCILE" else "ESCALATE"
    if result.advance and "QUERY" in result.allowed_next:
        return "QUERY"
    return result.allowed_next[0]
