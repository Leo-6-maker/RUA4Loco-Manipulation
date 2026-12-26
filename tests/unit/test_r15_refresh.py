from dataclasses import replace

import pytest

from rua.harness.refresh import Permit, Snapshot, decide, reasons

OLD = Snapshot("run", 17, 0.75, 2.0, True)
FRESH = Snapshot("run", 40, 0.998, 2.24, True)


@pytest.mark.parametrize(
    "first,next_obs,clear,extra,at,expected,reads,expected_calls",
    [
        (FRESH, FRESH, True, 1, 1, [], 0, 1),
        (OLD, FRESH, True, 0, 1, ["STALE"], 0, 0),
        (OLD, FRESH, True, 1, 1, [], 1, 1),
        (OLD, replace(FRESH, source=0.8), True, 1, 1, ["STALE"], 1, 0),
        (OLD, replace(FRESH, sequence=17), True, 1, 1, ["NOT_NEW"], 1, 0),
        (OLD, replace(FRESH, simulation=2), True, 1, 1, ["NOT_NEW"], 1, 0),
        (OLD, replace(FRESH, scope="other"), True, 1, 1, ["GENERATION"], 1, 0),
        (OLD, FRESH, False, 1, 1, ["REVOKED", "STALE"], 0, 0),
        (replace(OLD, ready=False), FRESH, True, 1, 1, ["PRECONDITION", "STALE"], 0, 0),
        (OLD, replace(FRESH, source=1.24), True, 1, 1.25, ["BUDGET"], 1, 0),
        (None, FRESH, True, 1, 1, ["NO_ELIGIBLE_PREFIX"], 0, 0),
    ],
)
def test_constructed(first, next_obs, clear, extra, at, expected, reads, expected_calls):
    log = []

    def read():
        log.append("read")
        return next_obs

    def clock():
        return at if "read" in log else 1.0

    s, err = decide(
        first,
        scope="run",
        extra=extra,
        read=read,
        now=clock,
        deadline=1.25,
        clear=lambda: clear,
        trace=lambda *args: None,
    )
    assert err == expected
    if not err:
        token = Permit("run", s, clock(), 1.25)
        assert not token.submit(
            clock, lambda: clear, lambda: log.append("consume"), lambda: log.append("call")
        )
    assert log == ["read"] * reads + ["consume", "call"] * expected_calls


def test_strict_age_and_exclusive_deadline():
    item = replace(OLD, source=0.0)
    assert not reasons(item, "run", 0.1, 0.5)
    assert reasons(item, "run", 0.1000001, 0.5) == ["STALE"]
    assert reasons(item, "run", 0.5, 0.5) == ["BUDGET", "STALE"]


def test_expired_at_submit():
    log = []
    token = Permit("run", FRESH, 1.0, 1.25)
    err = token.submit(
        lambda: 1.05, lambda: True, lambda: log.append("consume"), lambda: log.append("call")
    )
    assert err == ["EXPIRED"] and not log and not token.consumed


def test_no_resend_after_lost_ack():
    token = Permit("run", FRESH, 1.0, 1.25)
    log = []

    def send():
        log.append("send")
        raise TimeoutError("ack")

    for exc in (TimeoutError, RuntimeError):
        with pytest.raises(exc):
            token.submit(lambda: 1.0, lambda: True, lambda: log.append("consume"), send)
    assert token.consumed and log == ["consume", "send"]


def test_revoke_after_consumption():
    log = []
    token = Permit("run", FRESH, 1.0, 1.25)
    err = token.submit(
        lambda: 1.0, lambda: not log, lambda: log.append("consume"), lambda: log.append("call")
    )
    assert err == ["REVOKED"] and token.consumed and log == ["consume"]
