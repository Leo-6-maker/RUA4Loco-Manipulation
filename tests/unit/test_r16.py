"""Decision cases from the pinned R16 plan. No actuators or network."""

import math

import pytest

from rua.harness.continuous import (
    ChannelWatch,
    Request,
    Transaction,
    angle,
    attribution,
    barrier,
    cancellation,
    physical,
)


def fresh():
    w = ChannelWatch("e", 0)
    for ch in ("ac", "bc"):
        w.offer(ch, "e", 1, 0, 0)
    return w


def test_f01_f02_thresholds():
    w = fresh()
    for t in range(1, 105):
        for k in ("ac", "bc"):
            w.offer(k, "e", t + 1, t * 10**6, t * 10**6)
        assert w.check(t * 10**6)
    w = fresh()
    for t in (99_999_999, 100_000_000):
        w.offer("bc", "e", t, t, t)
        assert w.check(t)
    assert not w.check(100_000_001) and w.reason == ("ac",)


def test_f03_f04_f05():
    w = fresh()
    assert not w.offer("ac", "e", 1, 80, 80)
    assert not w.offer("ac", "e", 2, 0, 90)
    assert not w.offer("bc", "other", 2, 90, 90)
    assert not w.offer("ac", "e", 3, 120000000, 120000000)
    assert not w.check(120000001)
    assert w.stopped_at == 120000000
    assert not fresh().offer("ac", "e", 2, 500, 400)
    x = tx()
    assert not x.submit(2, "old", "owner", True, lambda _: None)


def tx():
    return Transaction(Request("run", "e", 1, "owner", "obs", 1, 8, b"test"))


def test_r01_r02_r03_r04():
    for delta in (0.01, 0.001):
        assert "ENDPOINT" in barrier(0.032, [0, 0.032, 0.032 - delta], 0.010)
    assert "WINDOW" in barrier(0, [0, 0.032, 0], 0.010)
    assert not barrier(0.020, [0], 0.010, other_radius=0.010)
    assert "DISJOINT" in barrier(0.0317, [0], 0.010, other_radius=0.010)
    assert barrier(float("nan"), [0], 0.01)
    assert angle([0, 0, 0, 1], [0, 0, 0, -1]) == 0
    assert angle([0, 0, 0, 1], [0, 0, 1, 0]) == pytest.approx(math.pi)


def test_r05_r12():
    for now, owner, ready in [
        (2, "other", True),
        (2, "owner", False),
        (8, "owner", True),
        (0, "owner", True),
    ]:
        x = tx()
        assert not x.submit(now, "e", owner, ready, pytest.fail)
        assert not x.submit(3, "e", "owner", True, pytest.fail)


def test_r06_r07():
    assert attribution(None, None, False, False, 7) == "UNKNOWN"
    assert attribution("a", "a", True, False, 7) == "UNKNOWN"
    assert attribution("a", "a", True, True, 14) == "FAILED"
    assert attribution("a", "a", True, True, 7) == "VERIFIED"
    assert attribution("a", "b", True, True, 7) == "FAILED"


def test_r08_late_ack_and_old_flow():
    t = tx()
    t.cancel(1)
    assert not t.submit(2, "e", "owner", True, pytest.fail)
    assert not t.receipt(3, "old", t.request.key)
    t = tx()
    called = []
    assert t.submit(2, "e", "owner", True, called.append)
    assert not t.submit(3, "e", "owner", True, called.append)
    assert not t.receipt(3, "old", t.request.key)
    assert t.receipt(4, "e", t.request.key)
    t.cancel(5)
    assert not t.receipt(6, "e", t.request.key)
    assert len(called) == 1
    t = tx()
    with pytest.raises(TimeoutError):
        t.submit(2, "e", "owner", True, lambda _: (_ for _ in ()).throw(TimeoutError()))
    assert not t.submit(3, "e", "owner", True, pytest.fail)
    assert not t.receipt(9, "e", t.request.key)


def test_r09_r10_r11():
    assert not physical(0, 0.001, 0.002, True)
    assert not physical(0.005, 0.012, 0.015, True)
    assert not physical(0.005, 0.008, 0.015, False)
    assert physical(0.004, 0.010, 0.020, True)
    assert not cancellation(0, 2.5, 2.6, 2.7, 2.61, 0.001)
    assert not cancellation(0, 2.5, 1, 1.01, 1.02, 0.001)
    assert cancellation(0, 2.5, 1, 1.01, 1.005, 0.001)


def test_one_active_id_and_lost_ack():
    from dataclasses import replace

    from rua.harness.continuous import ReferenceLane

    lane = ReferenceLane("run", "e", "owner")
    r = tx().request
    a = lane.register(r)
    assert a.submit(2, "e", "owner", True, lambda _: None)
    assert a.cancel(3)
    assert not lane.close(r.key, 4, mode_hold=True)
    with pytest.raises(ValueError):
        lane.register(replace(r, seq=2))
    assert lane.close(r.key, 5, mode_hold=True, drained=True)
    for stale in (r, replace(r, epoch="old", seq=2)):
        with pytest.raises(ValueError):
            lane.register(stale)
    assert lane.register(replace(r, seq=2))


def test_receipt_order_base_and_reflow():
    from rua.harness.continuous import reconcile

    events = [
        (1, "published", "g", "w", 7),
        (2, "solver", "g", "w", 7),
        (3, "applied", "g", "w", 7),
        (6, "disabled_hold", "g", "h", 7),
        (7, "drained", "g", "h", 7),
    ]

    def score(data):
        return reconcile(data, start=0, stop=4, hold=5, epoch="g", expected={"w"}, exclusive=True)

    assert score(events)["drain"] == "VERIFIED"
    assert score(events[:1])["solver"] == "UNKNOWN"
    assert score(events + [(8, "applied", "g", "w", 7)])["drain"] == "FAILED"
    assert score([(1, "published", "g", "w", 14)])["published"] == "FAILED"
    assert score([(1, "solver", "g", "w", 7)])["solver"] == "FAILED"
    assert score([(1, "published", "old", "w", 7)])["published"] == "UNKNOWN"
    with pytest.raises(ValueError):
        score(list(reversed(events)))


def test_world_request_never_reanchors_nonzero_bias(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r16_path import world

    r = [0.0, 0.0, 0.6, 0.0, 0.0, 0.0, 1.0]
    m = [0.0, 0.0, 0.632, 0.0, 0.0, 0.0, 1.0]
    for kind, goal in [("M0", 0.6), ("C2", 0.61), ("E2", 0.59)]:
        path = world(r, m, kind)["ee"]
        assert path["frame"] == "world" and path["waypoints"][0]["position"] == r[:3]
        assert path["waypoints"][-1]["position"][2] == pytest.approx(goal)
    with pytest.raises(ValueError):
        world(r + r, m)
