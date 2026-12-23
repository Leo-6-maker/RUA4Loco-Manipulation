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
