from dataclasses import replace

import pytest

from rua.harness.early_guard import Early, SinglePoint, Snapshot, locate
from rua.harness.revocation import Authority, Ledger, Permit

LIMIT = 100_000_000


def prepared():
    stops = []
    g = Early("g", stops.append)
    assert not g.feed("ac", "g", 1, 0, 0)
    assert g.enter(1)
    assert not g.feed("ac", "g", 2, 0, 2)
    assert not g.feed("ac", "g", 3, 3, 3)
    assert g.feed("bc", "g", 1, 4, 4)
    return g, stops


@pytest.mark.parametrize("channel", ["ac", "bc"])
def test_each_edge(channel):
    g, stops = prepared()
    t = 3 if channel == "ac" else 4
    assert g.feed("bc" if channel == "ac" else "ac", "g", 4, 20, 20)
    assert g.check(t + LIMIT)
    assert not g.feed(channel, "g", 5, t + LIMIT + 1, t + LIMIT + 1)
    assert len(stops) == 1 and g.watch.due == t + LIMIT + 1
    assert not g.enter(t + LIMIT + 2)
    assert not g.check(t + LIMIT + 3)


@pytest.mark.parametrize(
    "seq,stamp,epoch", [(3, 6, "g"), (4, 3, "g"), (2, 7, "g"), (4, 7, "old"), (5, 12, "g")]
)
def test_invalid(seq, stamp, epoch):
    g, stops = prepared()
    assert not g.feed("ac", epoch, seq, stamp, 10)
    assert stops and not g.check(11)


def test_partial_and_no_first():
    stops = []
    g = Early("a", stops.append)
    g.enter(1)
    assert not g.check(100) and not stops
    assert not g.feed("ac", "a", 1, 101, 102)
    assert not g.feed("ac", "a", 2, 501, 502)
    assert not g.check(101 + LIMIT + 1) and stops
    assert not g.feed("bc", "a", 1, 101 + LIMIT + 2, 101 + LIMIT + 2)
    g.close()
    assert not g.check(101 + LIMIT + 3)
    h = Early("b", stops.append)
    h.enter(1)
    assert not h.feed("bc", "b", 1, 2, LIMIT + 3)
    assert h.reason


def test_progress_and_causal_choice():
    g, stops = prepared()
    for i in range(5, 205):
        for ch in ("ac", "bc"):
            assert g.feed(ch, "g", i, i * 1_000_000, i * 1_000_000)
    assert not stops
    a = [0, 0, 0, 0, 0, 0, 1]
    b = [0, 0, 0.004, *a[3:]]
    for future in [a, b, None]:
        first = next(x for x in (a, b, future) if locate(a, x, 0.0001))
        assert first == b
    assert not locate(a, [0, 0, 0.011, *a[3:]], 0.0001)
    assert not locate(a, [0, 0, float("nan"), *a[3:]], 0.0001)


def fixture():
    a = Authority("batch", "build", "owner", "boot", "wbc")
    p = Permit(a, "one", 1, 1, 50, "v", b"pose")
    g = Ledger(a)
    assert g.request(p, 1) == "NEW"
    s = Snapshot(a, "one", "v", b"pose", True, True, True, True, True, True)
    return SinglePoint(g, p), s


@pytest.mark.parametrize(
    "fault", ["healthy", "clearance", "synchronized", "exclusive", "world", "no_competitor"]
)
def test_last_check(fault):
    f, s = fixture()
    assert not f.publish(1, lambda: 3, s, lambda: replace(s, **{fault: False}), pytest.fail)


def test_cancel_refresh_and_pending():
    f, s = fixture()
    got = []
    assert f.publish(1, lambda: 2, s, lambda: s, lambda: got.append(1))
    assert not f.publish(2, lambda: 3, s, lambda: replace(s, wire=b"changed"), pytest.fail)
    newer = replace(s, version="next")
    assert f.publish(2, lambda: 4, newer, lambda: newer, lambda: got.append(2))
    assert f.cancel(lambda: None)
    assert not f.publish(3, lambda: 5, newer, lambda: newer, pytest.fail)
    assert got == [1, 2] and f.ledger.query("one") == ("CANCELLED", (1, 2))


def test_races():
    def withdraw():
        f.cancel(lambda: None)
        return s

    f, s = fixture()
    assert not f.publish(1, lambda: 3, s, withdraw, pytest.fail)
    f, s = fixture()
    assert not f.publish(1, lambda: 3, s, lambda: replace(s, version="different"), pytest.fail)
    assert not f.publish(1, lambda: 50, s, lambda: s, pytest.fail)
    f, s = fixture()
    with pytest.raises(TimeoutError):
        f.publish(1, lambda: 9, s, lambda: s, lambda: (_ for _ in ()).throw(TimeoutError()))
    assert f.ledger.query("one") == ("UNKNOWN", (1,))
    assert not f.publish(1, lambda: 10, s, lambda: s, pytest.fail)
