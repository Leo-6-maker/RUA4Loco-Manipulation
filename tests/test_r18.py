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
