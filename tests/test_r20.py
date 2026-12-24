from dataclasses import replace

import pytest

from rua.harness.continuous import ChannelWatch
from rua.harness.revocation import Authority, Ledger, Permit
from rua.harness.static_handoff import Check, Epoch, install, reserve, score, stop

A = Authority("batch", "build", "owner", "boot", "wbc")
S = Epoch(A, "I1", "I7", "v1", "r3")
P = Permit(A, "opaque", 1, 2, 10, "v1", b"fixed")
X = Check(S, ("boot", "r3", True), True, True, True, True, 1, b"fixed")


def test_q03_q04_q12():
    assert X.reason(P, 3) is None
    for field in vars(A):
        assert X.reason(replace(P, authority=replace(A, **{field: "other"})), 3)
    for bad in (None, ("other", "r3", True), ("boot", "same-value", True), ("boot", "r3", False)):
        assert replace(X, ack=bad).reason(P, 3)
    for field in ("supported", "exclusive", "geometry", "healthy"):
        assert replace(X, **{field: False}).reason(P, 3)
    assert replace(X, remaining=0).reason(P, 3)
    for key in ("c33", "6f2", "f49"):
        assert X.reason(replace(P, key=key), 3) is None
    assert replace(X, wire=b"other").reason(P, 3)
    assert X.reason(replace(P, version="v0"), 3)
    assert X.reason(P, 10)


def test_q05_withdraw():
    g = Ledger(A)

    def cancel():
        assert g.cancel(P, lambda: None)
        return X

    assert not install(g, P, X, lambda: 3, cancel, pytest.fail)
    assert g.query(P.key) == ("CANCELLED", ())
    assert not install(g, P, X, lambda: 3, lambda: X, pytest.fail)
    g.close()


def test_q05_ambiguous(tmp_path):
    f = tmp_path / "journal"
    g = Ledger(A, f)
    with pytest.raises(TimeoutError):
        install(g, P, X, lambda: 3, lambda: X, lambda: (_ for _ in ()).throw(TimeoutError()))
    g.close()
    g = Ledger(A, f)
    assert g.query(P.key) == ("UNKNOWN", (1,))
    assert not install(g, P, X, lambda: 3, lambda: X, pytest.fail)
    g.close()


def test_q07_guard():
    w = ChannelWatch("run", 0)
    for key in ("ac", "bc"):
        w.offer(key, "run", 1, 0, 0)
    assert w.check(100_000_000)
    w.offer("ac", "run", 2, 100_000_000, 100_000_000)
    assert not w.check(100_000_001) and w.reason == ("bc",)
    assert not w.offer("bc", "run", 2, 100_000_001, 100_000_001)
    assert replace(X, healthy=False).reason(P, 11) == "PROTECT"
    for now, check in [
        (10, X),
        (3, replace(X, geometry=False)),
        (3, replace(X, epoch=replace(S, slot="I2"))),
    ]:
        g = Ledger(A)
        clock = iter([3, 3, 3, now, now])
        assert not install(g, P, X, clock.__next__, lambda check=check: check, pytest.fail)
        g.close()


def test_q11_interrupted(tmp_path):
    reserve(tmp_path, "N1", {"generation": 1})
    with pytest.raises(FileExistsError):
        reserve(tmp_path, "N1", {"generation": 2})
    stop(tmp_path, "lost")
    with pytest.raises(RuntimeError):
        reserve(tmp_path, "I1", {})


def test_q09_q12_independent():
    frames = [(0, 0, 0), (0, 0, 0.005)]
    before = X.reason(P, 4)
    assert score(frames, frames)["peak_m"] == 0
    assert score(frames, [(0, 0, 0), (0, 0, 0.03)])["peak_m"] > 0.02
    assert score(frames, frames)["dz_m"] == 0.005
    assert X.reason(P, 4) == before
    with pytest.raises(ValueError):
        score(frames, frames[:1])


def test_q08_separate_anchors():
    from rua.harness.static_handoff import fixed_window

    m = [0, 0, 0, 0, 0, 0, 1]
    off = [0.032, *m[1:]]
    b = [0, 0.2, 0, 0, 0, 0, 1]
    grid = [([0, 0.05], [m + b, off + b])]
    result = fixed_window(m, grid, b)
    assert result["ee"]["zero_m"] == result["mount"]["peak_m"] == 0
    assert result["ee"]["first_jump_m"] == result["ee"]["peak_m"] == 0.032
    with pytest.raises(ValueError):
        fixed_window(m, grid)
