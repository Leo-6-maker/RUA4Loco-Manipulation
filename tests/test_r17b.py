"""Regressions for an expired lease, stale worker and false successor grants."""

import pytest

from rua.harness.handoff_window import Evidence, Scope, bounded_step, common, successor


def test_expired_before_observation():
    scope = Scope("b1", "wbc1", "mono", "v1")
    checks = {k: Evidence(scope, 0, 100) for k in ("owner", "reset", "ee", "obs", "preflight")}
    checks["owner"] = Evidence(scope, 0, 40)
    checks["obs"] = Evidence(scope, 50, 90)
    assert max(e.at for e in checks.values()) < 80
    assert common(scope, checks, 51) is None
    checks["owner"] = Evidence(scope, 20, 60)
    assert common(scope, checks, 50) == (50, 60)
    assert common(scope, checks, 60) is None
    for other in (
        Scope("b1", "wbc2", "mono", "v1"),
        Scope("b1", "wbc1", "ctrl", "v1"),
        Scope("b1", "wbc1", "mono", "v2"),
    ):
        assert common(other, checks, 54) is None
    del checks["ee"]
    assert common(scope, checks, 54) is None


def test_stop_wins_even_if_provider_claims_success():
    assert successor("VERIFIED", "FAILED", False, True) == "DENY"
    assert successor("VERIFIED", "VERIFIED", True, True) == "STOP"
    assert successor("VERIFIED", "VERIFIED", False, False) == "DENY"
    assert successor("VERIFIED", "VERIFIED", False, True) == "ELIGIBLE"


def test_preview_tail_is_not_consumed_progress():
    p = [(0.0, 0.0, 0.01 * (10 * u**3 - 15 * u**4 + 6 * u**5)) for u in (i / 50 for i in range(41))]
    assert (p[-1][2] - p[10][2]) * 1000 == pytest.approx(8.8416)
    with pytest.raises(ValueError):
        bounded_step(p, None, p[10], (0, 0, 0.01), 0.001)
    step = bounded_step(p, 10, p[10], (0, 0, 0.01), 0.001)
    assert step["target"][2] == pytest.approx(0.0015792)
    assert not step["dispatch"] and step["effect"] == "NOT_RUN"
    assert bounded_step(p, 40, (0, 0, -0.032), (0, 0, 0.01), 0.001)["reject"]


def test_lost_ack_and_new_generation():
    from rua.harness.handoff_window import Requests

    s = Scope("a", "m", "mono", "v1")
    facts = {k: Evidence(s, 0, 60) for k in ("owner", "reset", "ee", "obs", "preflight")}
    sent = []

    def missing(blob):
        sent.append(blob)
        raise TimeoutError

    r = Requests(s)

    def attempt():
        return r.submit(1, b"a", lambda: facts, lambda: 59, missing)

    with pytest.raises(TimeoutError):
        attempt()
    r.revoke()
    assert attempt() == "QUERY"
    assert r.submit(1, b"b", lambda: facts, lambda: 59, missing) == "CONFLICT"
    assert r.submit(2, b"a", lambda: facts, lambda: 59, missing) == "REJECT"
    assert Requests(s).submit(1, b"a", lambda: facts, lambda: 60, missing) == "REJECT"
    assert (
        Requests(Scope("b", "m", "mono", "v1")).submit(1, b"a", lambda: facts, lambda: 59, missing)
        == "REJECT"
    )
    assert sent == [b"a"]


def test_worker_is_one_version_and_expires():
    from rua.harness.handoff_window import Snapshot

    s = Scope("a", "m", "mono", "v1")
    snap = Snapshot(s, b"one", 1, 60)

    def accept(scope=s, now=59, alive=True, stopped=False):
        return snap.accept(snap, scope, now, alive=alive, stopped=stopped)

    assert accept() and not accept(now=60) and not accept(alive=False) and not accept(stopped=True)
    assert not accept(Scope("a", "m", "mono", "v2"))
    assert not accept(Scope("a", "n", "mono", "v1"))
    assert not snap.accept(Snapshot(s, b"two", 1, 60), s, 59, alive=True, stopped=False)


def test_studio_does_not_invent_an_active_target():
    from rua.studio.reference_review import history_text

    point = dict(
        tcp=[0, 0, 0.5],
        mount=[0, 0, 0.3],
        local=[0, 0, 0.2],
        bridge_link=None,
        solver_seen=[0, 0, 0.51],
        section="stop",
    )
    text = history_text(point, True)
    assert "桥接参考  NA" in text and "510.00" in text and "末帧后" in text
