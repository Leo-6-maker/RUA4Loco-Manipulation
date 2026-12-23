"""Final outer dispatch, with no launch or driver interface. Use the system trial class."""

import os
import time
from dataclasses import asdict
from pathlib import Path

from rua.harness.evidence import Request, canonical, digest
from rua.harness.handoff import INERT, VERSION, Book, Evidence, Scope, dispatch, prepare


def event(path, kind, **values):
    doc = canonical(dict(kind=kind, mono_ns=time.monotonic_ns(), pid=os.getpid(), **values)) + "\n"
    with path.open("a", encoding="utf-8") as out:
        out.write(doc)
        out.flush()
        os.fsync(out.fileno())


def boundary(*, macro_before_last_owned_gate=False, can_return=True, caller_known=True):
    return not macro_before_last_owned_gate and can_return and caller_known


def precheck(trial, reading, now, validate_hand):
    # Recorded precheck originates inside the original guard, before any finger packet.
    cfg = trial.cfg
    if (
        trial.phase != "B_hold"
        or trial.released
        or trial.last.get("mode") != "WBC"
        or trial.spec["trial"] != "hold"
        or trial.condition != "H0"
        or trial.spec["runner_mode"] != "batch"
        or trial.spec["sys0"]["stage"] != "fingers"
        or trial.spec["domain"] != 72
        or trial.sent is not None
    ):
        raise RuntimeError("wrong phase, startup or task")
    if (
        now - trial.b_start < cfg["hold_s"]
        or set(reading["age"]) != {"ee", "odom", "arm", "obs", "policy", "ac", "bc"}
        or not all(
            0 <= v + now - reading["stamp"] <= (0.25 if k == "policy" else 0.1)
            for k, v in reading["age"].items()
        )
    ):
        raise RuntimeError("standing preconditions")
    validate_hand(reading["hand"], now)
    if (
        reading["hand"][2:5] != [0, 0, 0]
        or reading["fault"]
        or not reading["exclusive"]
        or not reading["protected_clear"]
    ):
        raise RuntimeError("activity or protection")
    return digest(reading)


def request_deadline(start, received, budget):
    return min(start, received) + budget


class MacroDispatch:
    """R8 Runtime callables, with a capability limited to an isolated recording endpoint."""

    def __init__(self, out, episode, card, clock, read_state, fresh, endpoint):
        self.out = Path(out)
        self.card = card
        self.clock = clock
        self.read = read_state
        self.fresh = fresh
        self.endpoint = endpoint
        self.scope = Scope("m01/" + digest(card), episode, INERT, VERSION, "MACRO")
        self.log = self.out / "caller.jsonl"
        self.book = Book(self.out / "book.sqlite", self.scope, clock)

    def evidence(self, trial, public, deadline):
        reading = self.read()
        checked = precheck(trial, reading, self.clock(), self.fresh)
        return Evidence(
            self.scope,
            "B_hold",
            "stance",
            public["seq"],
            public["stamp"],
            "stance-cache",
            digest([checked, public]),
            "COMPLETED",
            "PASS",
            "VALID",
            False,
            True,
            "empty",
            1,
            deadline,
        )

    def request(
        self, trial, invoke, public, *, refresh=None, revoke=False, after_issue=None, contend=None
    ):
        # Invoke is the bound, unmodified sys0_probe.Trial.exercise. No steps are exposed.
        if (
            invoke.__self__ is not trial
            or invoke.__func__.__module__ != "sys0_probe"
            or invoke.__name__ != "exercise"
        ):
            raise RuntimeError("unexpected macro implementation")
        start = self.clock()
        req = Request(
            self.scope.episode,
            "cycle-1",
            "B_hold",
            "fingers",
            {},
            "stance-cache",
            request_deadline(start, public["stamp"], self.card["decision_s"]),
            "finger_slide",
            version=VERSION,
        )
        event(
            self.log,
            "OPPORTUNITY",
            request=req.record(),
            at=start,
            implementation="sys0_probe.Trial.exercise",
            scope=asdict(self.scope),
        )
        current = public

        def snapshot():
            return self.evidence(trial, current, req.deadline)

        def reread():
            nonlocal current
            current = refresh()
            return snapshot()

        token = prepare(self.book, req, snapshot(), refresh=reread if refresh else None)
        if token is None:
            return "DENY"
        if revoke and not self.book.revoke(token):
            raise RuntimeError("revocation lost")
        if after_issue:
            after_issue()

        def submit(request, key):
            event(self.log, "SUBMIT", request=request.record(), token=key, at=self.clock())
            # The recording port cannot call the bound native method.
            ack = self.endpoint.receive(invoke, request, key)
            event(self.log, "RETURN", token=key, ack=bool(ack), at=self.clock())
            return ack

        def attempt():
            return dispatch(self.book, token, req, snapshot, submit)

        if contend:
            return contend(attempt)
        return attempt()


def bind(original):
    """Use normal virtual dispatch from the inherited mark(E_cancel)."""

    class GatedTrial(original):
        def exercise(self):
            self.r9_status = self.r9.request(self, super().exercise, self.reference, **self.options)

    return GatedTrial
