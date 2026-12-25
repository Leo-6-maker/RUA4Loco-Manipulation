"""Counterexamples exercise event order and payload, never a case label."""

import importlib
from dataclasses import replace
from pathlib import Path
from threading import Event, Thread

import pytest

T = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0) * 2


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "research/r29"))
    return importlib.import_module("guard29"), importlib.import_module("session29")


@pytest.fixture
def setup(api):
    mod, _ = api
    g = mod.FinalGate("run")
    assert g.reset(3, 1)
    item = mod.Binding("run", 3, "x", 1, 2, 1.01, 1.01, "world", T)
    ctx = dict(
        authorized=True,
        exclusive=True,
        enabled=True,
        clear=True,
        same_epoch=True,
        clock=True,
        obs=1.01,
        ee_stamp=1.01,
        age=0.008,
        payload=T,
        actual=T[:3],
        old=T[:3],
    )
    return g, item, ctx, []


@pytest.mark.parametrize(
    "bad",
    [
        dict(origin=0),
        dict(epoch=2),
        dict(session="stale"),
        dict(frame="base"),
        dict(ticket=0),
        dict(obs=0.9, ee_stamp=0.9),
        dict(ee_stamp=1.02),
        dict(target=T[:7]),
        dict(target=T[:7] + (0.0,) * 7),
    ],
)
def test_before_bind(setup, bad):
    g, item, _, _ = setup
    assert not g.authorize(replace(item, **bad))
    assert g.authorize(item)


@pytest.mark.parametrize(
    "bad",
    [
        dict(clock=None),
        dict(enabled=False),
        dict(age=0.03),
        dict(age=-1),
        dict(authorized=False),
        dict(clear=None),
        dict(exclusive=False),
        dict(same_epoch=False),
        dict(payload=T[:7]),
        dict(actual=(0.0100001, 0, 0)),
        dict(ee_stamp=float("nan")),
        dict(obs=1.009, ee_stamp=1.009),
    ],
)
def test_final_boundary(setup, bad):
    g, s, c, out = setup
    assert g.authorize(s)
    assert g.release(s, lambda: c | bad, lambda *a: out.append(a)) not in ("sent", "renewed")
    assert not out
    assert g.release(s, lambda: c, lambda *a: out.append(a)) == "sent" and len(out) == 1


def test_late_policy_and_identical_new_intent(setup):
    g, s, c, out = setup

    def send(*v):
        out.append(v)

    assert g.authorize(s) and g.release(s, lambda: c, send) == "sent"
    assert g.revoke("x") == "pending" and g.acknowledge("x", "consumed")
    assert not g.reset(4, 1)
    assert not g.authorize(replace(s, token="y"))
    assert g.acknowledge("x", "applied") and g.revoke("x") == "applied"
    assert g.reset(4, 1) and not g.authorize(s)
    new = replace(s, epoch=4, token="y")
    assert g.authorize(new) and g.release(new, lambda: c, send) == "sent"
    assert g.acknowledge("y", "applied")
    assert g.release(new, lambda: c, send) == "duplicate"
    assert g.release(new, lambda: c, send, True) == "time"
    c.update(obs=1.02, ee_stamp=1.02)
    assert g.release(new, lambda: c, send, True) == "renewed"
    assert len(out) == 3 and out[0] == out[1]


@pytest.mark.parametrize("first", ["renew", "cancel"])
def test_race(setup, first):
    g, s, c, out = setup
    assert g.authorize(s)

    def send(*v):
        out.append(v)

    if first == "cancel":
        g.revoke("x")
        assert g.release(s, lambda: c, send) == "stale" and not out
        return
    assert g.release(s, lambda: c, send) == "sent"
    assert g.acknowledge("x", "applied")
    c.update(obs=1.02, ee_stamp=1.02)
    inside, attempt = Event(), Event()

    def sink(*v):
        inside.set()
        assert attempt.wait(2)
        send(*v)

    def cancel():
        assert inside.wait(2)
        attempt.set()
        g.revoke("x")

    worker = Thread(target=cancel)
    worker.start()
    assert g.release(s, lambda: c, sink, True) == "renewed"
    worker.join()
    assert g.release(s, lambda: c, send, True) == "stale" and len(out) == 2


def test_epoch(api):
    m, s = api
    assert not m.prior_packet("OCS2", 1, 0, 3.0, 1.0)
    assert not m.prior_packet("HOME", 1, 0, 3.0, 1.0)
    assert m.prior_packet("HOLD", 1, 1, 3.0, 1.0)
    t = T[:7]
    agent = s.ScriptAgent(s.Contract("return", t, "point"), "s", 1)
    assert agent.spec.status([t] * 200, 0.005, False) is None
    r = agent.observe([t] * 201, 0.005, 1.0)
    agent.cancel("old")
    assert agent.decide(r, 1.01, "old", 1, True) == "refuse"
    assert agent.decide(r, 1.04, "renew", 1, True) == "observe"
    r = agent.observe([t] * 201, 0.005, 2.0)
    assert agent.decide(r, 2.01, "new", 1, None) == "refuse"
    assert agent.decide(r, 2.01, "new", 1, True) == "reverse3"
    assert agent.decide(r, 2.01, "new", 1, True) == "refuse"
    agent.observe([t] * 201, 0.005, 2.02, True)
    assert agent.decide(r, 2.02, "other", 1, True) == "refuse"


def test_pose(api):
    _, m = api
    t = T[:7]
    assert m.rotation(t[3:], (0, 0, 0, -1)) == 0
    a = (0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for kind, ok in [("point", True), ("pose", False), ("release", None)]:
        contract = m.Contract("return", t, kind)
        assert contract.status([a] * 501, 0.002, False) is ok
    assert contract.status([a] * 501, 0.002, True)
    assert abs(m.rotation(t[3:], m.toward(t[3:], a[3:], 0.026)) - 1.48969) < 1e-4


def test_release_cannot_borrow_history(api):
    _, m = api
    t = T[:7]
    agent = m.ScriptAgent(m.Contract("return", t, "release"), "s", 1)
    for count in [None, 1, 200]:
        assert agent.observe([t] * 201, 0.005, 3.0, True, count)["success"] is None
    rec = agent.observe([t] * 201, 0.005, 4.0, True, 201)
    assert rec["success"] and rec["next_skill"] is None
    assert agent.decide(rec, 4.01, "retry", 1, True) == "refuse"
    rec = agent.observe([t] * 200 + [(0.011, *t[1:])], 0.005, 5.0, True, 201)
    assert rec["success"] is False
