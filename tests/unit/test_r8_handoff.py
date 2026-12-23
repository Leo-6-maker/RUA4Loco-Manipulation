"""Real Runtime boundary, temporary durable intent and an inert receiver only."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from rua.evaluation.handoff_fixture import receiver, scenario
from rua.harness.handoff import Book
from rua.harness.runtime import Runtime


def issue(tmp_path, mode="STEP", **kw):
    run = scenario(mode, **kw)
    book = Book(tmp_path / "db", run.scope, run.now)
    key = Runtime.prepare_handoff(book, run.request, run.see())
    return run, book, key


def test_race(tmp_path):
    run, book, key = issue(tmp_path)
    assert key
    call = receiver(tmp_path / "received")

    def submit(_):
        return Runtime.dispatch_handoff(book, key, run.request, run.see, call)

    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(submit, [0, 1]))
    assert codes.count("ACK") == 1
    assert len((tmp_path / "received").read_text().splitlines()) == 1
    assert submit(2) != "ACK"
    assert (
        Runtime.prepare_handoff(book, replace(run.request, request="alternate"), run.see()) is None
    )


@pytest.mark.parametrize(
    "change",
    [
        "request",
        "provider",
        "parent",
        "episode",
        "contract",
        "campaign",
        "action",
        "params",
        "deadline",
        "expiry",
        "effect",
        "payload",
        "protection",
        "budget",
        "owner",
        "revoke",
        "restart",
        "late",
        "unknown",
        "receipt",
        "frame",
    ],
)
def test_recheck(tmp_path, change):
    run, book, key = issue(tmp_path)
    assert key
    req, obs = run.request, run.see()
    if change in {"request", "parent", "episode", "frame"}:
        req = replace(req, **{change: "other"})
    elif change in {"provider", "contract", "campaign"}:
        obs = replace(obs, scope=replace(obs.scope, **{change: "other"}))
    elif change == "action":
        req = replace(req, skill="close")
    elif change == "params":
        req.parameters["target_m"] = 0.003
    elif change == "deadline":
        req = replace(req, deadline=req.deadline + 1)
    elif change == "expiry":
        run.time += 0.05
    elif change == "revoke":
        book.revoke(key)
    elif change == "restart":
        book = Book(tmp_path / "db", run.scope, run.now)
    elif change == "late":
        run.time += 1.0
    else:
        obs = replace(
            obs,
            **dict(
                effect={"physical_effect": "FAIL"},
                unknown={"evidence_quality": "UNKNOWN"},
                protection={"protected": True},
                budget={"remaining": 0},
                payload={"payload": "unknown"},
                owner={"exclusive": False},
                receipt={"provider_status": "ACCEPTED"},
            )[change],
        )
    assert (
        Runtime.dispatch_handoff(book, key, req, lambda: obs, receiver(tmp_path / "received"))
        != "ACK"
    )
    assert not (tmp_path / "received").exists()


def test_crash(tmp_path):
    run, book, key = issue(tmp_path)
    count = 0

    def fault():
        nonlocal count
        count += 1
        if count == 2:
            raise OSError("after commit")
        return run.see()

    with pytest.raises(OSError, match="commit"):
        Runtime.dispatch_handoff(book, key, run.request, fault, receiver(tmp_path / "received"))
    other = Book(tmp_path / "db", run.scope, run.now)
    assert (
        other.pending()
        and Runtime.dispatch_handoff(
            other, key, run.request, run.see, receiver(tmp_path / "received")
        )
        == "RECONCILE"
    )
    assert not (tmp_path / "received").exists()


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("echo", "EFFECT"),
        ("spike", "EFFECT"),
        ("gap", "EFFECT"),
        ("protection", "PROTECTION"),
        ("unknown", "UNKNOWN_PAYLOAD"),
    ],
)
def test_guard_precedes_refresh(tmp_path, kind, code):
    run = scenario("MACRO", kind)
    run.time += 0.12
    db = Book(tmp_path / "db", run.scope, run.now)
    assert not Runtime.prepare_handoff(
        db, run.request, run.see(), refresh=lambda: pytest.fail("not solely stale")
    )
    assert db.events()[-1]["reason"] == code


def test_after_claim_protection(tmp_path):
    run, book, key = issue(tmp_path)
    readings = iter([run.see(), replace(run.see(), protected=True)])
    assert (
        Runtime.dispatch_handoff(
            book, key, run.request, lambda: next(readings), receiver(tmp_path / "received")
        )
        == "PROTECTION"
    )
    assert not book.pending()
    assert (
        Runtime.dispatch_handoff(book, key, run.request, run.see, receiver(tmp_path / "received"))
        == "NO_PERMIT"
    )
    assert not (tmp_path / "received").exists()


def test_no_macro_step_and_no_second_read(tmp_path):
    r = scenario("MACRO", "stale")
    b = Book(tmp_path / "db", r.scope, r.now)
    assert not Runtime.prepare_handoff(
        b, replace(r.request, skill="reopen"), r.public, refresh=r.reread
    )
    assert not Runtime.prepare_handoff(b, r.request, r.public, refresh=r.reread)
    assert not any(e["kind"] == "PERMIT" for e in b.events())


def test_external_macro_entry_then_information_only(tmp_path):
    run = scenario("MACRO", entry=True)
    b = Book(tmp_path / "db", run.scope, run.now)
    k = Runtime.prepare_handoff(b, run.request, run.see())
    assert (
        Runtime.dispatch_handoff(b, k, run.request, run.see, receiver(tmp_path / "seen")) == "ACK"
    )
    r = scenario("MACRO", "stale")
    run.time = r.now()
    assert r.request.parent == run.request.request
    t = Runtime.prepare_handoff(b, r.request, r.see(), refresh=r.reread)
    assert (
        t and Runtime.dispatch_handoff(b, t, r.request, r.see, receiver(tmp_path / "seen")) == "ACK"
    )
    assert [s["request"]["skill"] for s in b.events() if s["kind"] == "INTENT"] == [
        "fingers",
        "observe",
    ]
    assert sum(e["kind"] == "REREAD" for e in b.events()) == 1


def test_missing_ack_latches(tmp_path):
    r, b, t = issue(tmp_path)
    f = receiver(tmp_path / "received", acknowledge=False)
    assert Runtime.dispatch_handoff(b, t, r.request, r.see, f) == "RECONCILE"
    reopened = Book(tmp_path / "db", r.scope, r.now)
    assert Runtime.dispatch_handoff(reopened, t, r.request, r.see, f) == "RECONCILE"
    assert reopened.pending()
    assert not Runtime.prepare_handoff(
        reopened,
        replace(r.request, parent="other", request="next"),
        replace(r.public, parent="other"),
    )
    assert len((tmp_path / "received").read_text().splitlines()) == 1
