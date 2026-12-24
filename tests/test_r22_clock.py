"""No ROS graph or clock writes. Every failure is injected into copies only."""

from dataclasses import replace

import pytest

from rua.harness.clock_gate import (
    BLIND,
    EPS,
    WIDTH,
    ClockGate,
    Credential,
    Tick,
    dual_age,
)
from rua.harness.continuous import LIMIT_NS

BOOT = Credential("boot", "time-ns", "service", "run")
M = 33_000_000_000
OFFSET = 1_700_000_000_000_000_000


def tick(m, **kw):
    return replace(Tick(BOOT, m, m + OFFSET, m, m + 12, m - 1000, True, True), **kw)


@pytest.mark.parametrize(
    "failure",
    [
        {"credential": replace(BOOT, boot="new")},
        {"credential": replace(BOOT, run="different")},
        {"credential": replace(BOOT, service="other")},
        {"credential": replace(BOOT, domain="namespace")},
        {"continuous": False},
        {"continuous": None},
        {"synchronized": False},
        {"synchronized": None},
        {"pulse": M - LIMIT_NS},
        {"pulse": M + 2_000_000},
        {"hi": M + 1_000_000 + WIDTH + 1},
        {"boottime": M + 2_000_000},
        {"real": M + OFFSET - 1},
        {"real": M + OFFSET + 1_010_000},
    ],
)
def test_no_old_credential_or_self_recovery(failure):
    g = ClockGate(BOOT)
    assert g.accept(tick(M))
    assert not g.accept(tick(M + 1_000_000, **failure))
    why = g.fault
    assert why and not g.accept(tick(M + 2_000_000)) and why == g.fault


@pytest.mark.parametrize("bad", [None, "", " "])
def test_no_partial_identity(bad):
    with pytest.raises(ValueError):
        ClockGate(replace(BOOT, service=bad))


def test_sampling_gap_is_an_additional_veto():
    g = ClockGate(BOOT)
    assert g.accept(tick(M))
    assert g.accept(tick(M + BLIND - 12))
    assert not g.accept(tick(M + 2 * BLIND))
    assert g.fault == "blind"


def test_prefix_does_not_use_future_or_receiver_time():
    g = ClockGate(BOOT)
    start = tick(M)
    assert g.accept(start)
    now = tick(M + 10_000_000)
    assert g.accept(now)
    sample = OFFSET + M + 2_000_000
    lo, hi, rt = dual_age(start, now, sample)
    assert lo == 8_000_000 - 12 - EPS and hi == 8_000_000 + 12 + EPS and rt == 8_000_000
    assert g.fresh(sample)
    assert not g.fresh(OFFSET + M - 1)
    assert not g.fresh(now.real)
    assert not g.accept(tick(M + 12_000_000, continuous=False))
    assert dual_age(start, now, sample) == (lo, hi, rt)
    assert not g.fresh(sample)


def test_crossing_age_limit_vetoes_even_when_reported_age_is_not_overdue():
    g = ClockGate(BOOT)
    for i in range(13):
        assert g.accept(tick(M + i * 10_000_000))
    t = M + 120_000_000 + OFFSET - LIMIT_NS
    assert not g.fresh(t)
    assert not g.fresh(t + EPS + 11)
    assert g.fresh(t + EPS + 12)
    assert not g.fresh(True)


def test_old_pulse_and_backwards_samples_revoke():
    g = ClockGate(BOOT)
    assert g.accept(tick(M))
    assert not g.accept(tick(M + 100, pulse=M - 2000))
    other = ClockGate(BOOT)
    assert other.accept(tick(M))
    assert not other.accept(tick(M - 1))


def test_slow_offset_creep_cannot_walk_the_reference():
    g = ClockGate(BOOT)
    assert g.accept(tick(M))
    for i in range(1, 4):
        m = M + i * 1_000_000
        v = g.accept(tick(m, real=m + OFFSET + i * EPS // 2))
        assert v == (i <= 2)
    assert g.fault == "offset"


@pytest.mark.parametrize(
    "status,allowed", [(11, True), (125, False), (4, False), (5, False), (None, False)]
)
def test_timer_notification_is_fail_closed(monkeypatch, status, allowed):
    monkeypatch.syspath_prepend("scripts")
    from r22_clock_guard import unbroken

    def read(fd, size):
        assert fd == 123 and size == 8
        if status is None:
            return bytes(8)
        raise OSError(status, "injected into a fake read")

    assert unbroken(123, read) == allowed


def test_original_veto_precedes_secondary(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import r17_feed
    from r22_clock_guard import CheckedGuard

    from rua.harness.continuous import ChannelWatch

    out = []
    monkeypatch.setattr(r17_feed, "clock", lambda: M)
    monkeypatch.setattr(r17_feed, "wall", lambda: M + OFFSET - 1)
    g = CheckedGuard("e", lambda: out.append("stop"), lambda: True, None)
    g.watch = ChannelWatch("e", M)
    g.active = True
    for k in ("ac", "bc"):
        assert g.watch.offer(k, "e", 1, M, M)
        g.latest[k] = dict(seq=1, source=M, header=None, dds=M + OFFSET)
    assert not g.read("WATCH") and not g.read("WATCH")
    assert g.failure == "stale or child exit" and out == ["stop"] and not g.dual


def test_bad_lease_cannot_authorize_processing(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r22_clock_guard import healthy

    values = [0, 0, 0, 0, 0, 1, 500 * 65536]
    assert healthy(values)
    for i, bad in enumerate([5, 64, 501 * 65536, 12001, 1001, 2, 0]):
        v = values.copy()
        v[i] = bad
        assert not healthy(v)
