from dataclasses import replace

import pytest

from rua.harness.revocation import Authority, Ledger, Permit, judges


def example():
    a = Authority("trial", "issuer", "owner", "boot", "mode")
    return a, Permit(a, "u", 1, 10, 50, "ee1", b"goal")


def test_no_resurrection(tmp_path):
    a, u = example()
    store = tmp_path / "history"
    g = Ledger(a, store)
    assert g.request(u, 10) == "NEW"
    assert g.request(u, 10) == "QUERY"
    assert g.request(replace(u, body=b"x"), 10) == "CONFLICT"
    assert g.bind(u, 11)
    assert g.tick(u, 1, lambda: 12, lambda: True, lambda: None)
    assert not g.tick(u, 1, lambda: 13, lambda: True, pytest.fail)
    stops = []
    assert g.cancel(u, lambda: stops.append(True))
    assert stops and not g.cancel(u, pytest.fail)
    assert not g.tick(u, 2, lambda: 14, lambda: True, pytest.fail)
    assert g.query("u") == ("CANCELLED", (1,))
    v = replace(u, key="v", seq=2)
    assert g.request(v, 15) == "BLOCK"
    assert g.retire(u, 1)
    assert g.request(v, 15) == "NEW"
    assert not g.cancel(u, pytest.fail)
    g.close()
    recovered = Ledger(replace(a, boot="second"), store)
    assert recovered.request(v, 20) == "QUERY"
    assert not recovered.bind(v, 20)
    assert recovered.query("v")[0] == "UNKNOWN"
    assert recovered.request(replace(v, key="x", seq=3), 21) == "REJECT"
    recovered.close()


@pytest.mark.parametrize("now,ok", [(9, False), (10, True), (49, True), (50, False), (51, False)])
def test_every_window(now, ok):
    a, u = example()
    g = Ledger(a)
    assert g.request(u, 10) == "NEW" and g.bind(u, 10)
    sent = []
    assert g.tick(u, 1, lambda: now, lambda: True, lambda: sent.append(1)) is ok
    assert bool(sent) is ok


def test_preflight_race():
    a, u = example()
    g = Ledger(a)
    g.request(u, 10)
    assert g.bind(u, 11)
    assert not g.tick(u, 1, lambda: 12, lambda: g.cancel(u, lambda: None), pytest.fail)
    assert judges(True, True, True, None, True, False) == (True, True, False)
    assert judges(True, True, True, True, True, False) == (True, True, True)


def test_same_owner_different_downstream_needs():
    from rua.harness.recheck import Release

    r = Release("u", True, False, True, protected=False)
    args = dict(locally_closed=True, enabled=True, scope="fixture")
    assert r.decide("u", **args) == "TEST_ONLY"
    assert r.decide("v", **args) == "OWNER_UNCONFIRMED"
    assert replace(r, selection_required=True).decide("u", **args) == "SELECTION_UNRESOLVED"
    assert replace(r, pending=True).decide("u", **args) == "PENDING"
    assert replace(r, effect=None).decide("u", **args) == "EFFECT_UNCONFIRMED"
    assert r.decide("u", **dict(args, scope="physical")) == "OUT_OF_SCOPE"


def test_guard_dominates_preview_and_cancellation():
    from rua.harness.recheck import Review

    q = Review("a", b"frozen", 100, (0.001, 0.009))

    def test_value(window, now=99, guard=True, cancel=False):
        return q.resolve(
            now, "a", b"frozen", window, healthy=guard, cancelled=cancel, pending=False
        )

    assert test_value((0.001, 0.008)) == "TEST_ONLY"
    assert test_value((0.001, 0.011)) == "GEOMETRY"
    assert test_value((0.001,), 100) == "TIMEOUT"
    assert test_value((0.001,), 100, False, True) == "PROTECT"


def test_abandoned_delivery_cannot_be_reissued(tmp_path):
    a, p = example()
    g = Ledger(a, tmp_path / "db")
    assert g.request(p, 10) == "NEW" and g.bind(p, 11)

    def lose_receipt():
        raise TimeoutError

    with pytest.raises(TimeoutError):
        g.tick(p, 1, lambda: 12, lambda: True, lose_receipt)
    assert g.query(p.key) == ("UNKNOWN", (1,))
    assert g.request(p, 15) == "QUERY"
    assert g.request(replace(p, key="other", seq=2), 15) == "BLOCK"
    assert not g.tick(p, 2, lambda: 16, lambda: True, pytest.fail)
    g.close()


def test_tombstone_survives_other_traffic(tmp_path):
    a, p = example()
    g = Ledger(a, tmp_path / "db")
    assert g.request(p, 10) == "NEW" and g.cancel(p, lambda: None)
    for i in range(2, 259):
        q = replace(p, key=str(i), seq=i)
        assert g.request(q, 11) == "NEW" and g.cancel(q, lambda: None)
    assert g.request(p, 13) == "QUERY"
    assert g.request(replace(p, key="reused"), 13) == "REJECT"
    assert not g.bind(p, 14)
    g.close()
