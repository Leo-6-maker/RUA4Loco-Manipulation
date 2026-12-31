"""Counterexamples constructed from public evidence, with no physical backend."""

import pytest

from research.r39 import recount as rc
from research.r39.overlap import action, inspect_views


def test_public_recount_no_imputation():
    result = rc.summary()
    assert result == rc.data(rc.REPORT / "recount.json")
    assert result["physical"]["P11_minus_P01"] is None
    assert result["physical"]["G0_bounds_count"] == [-5, 2]
    assert result["physical"]["total"]["unknown_started"] == 0
    assert result["overlap"]["alternate_outcomes_observed"] == 0
    assert rc.mcnemar(0, 0) is None
    assert rc.signed_range("NA", "0") == (0, 1)
    assert rc.signed_range("1", "NA") == (0, 1)


def test_actual_last_frame_and_failure_precedence():
    first, held, refused, _, stopped = rc.data(rc.PHYS / "intervals.json")

    def label(p):
        return rc.compute(p["packet"], "F3", None)[0]["at42"]

    assert label(first) and not label(held) and not label(refused)
    first["packet"]["slow"][-1][1] -= 1
    assert not label(first)
    assert stopped["packet"]["n"] < 21000 and label(stopped) is False


def test_cross_task_and_ghost_write():
    x = rc.rows(rc.PHYS / "ledger.csv")[0]
    a, b, *_ = rc.data(rc.PHYS / "intervals.json")
    cmd = [c for c in rc.rows(rc.PHYS / "commands.csv") if c["run_id"] == x["run_id"]]
    attempts = [q for q in rc.rows(rc.PHYS / "attempts.csv") if q["run_id"] == x["run_id"]]
    with pytest.raises(ValueError, match="cross-task"):
        rc.primary(x, b, attempts, cmd)
    next(c for c in cmd if c["state"] == "withdrawn")["rx_tick"] = "4199"
    with pytest.raises(ValueError, match="phantom"):
        rc.primary(x, a, attempts, cmd)


def test_held_frame_cannot_authorize_or_renew():
    nr = next(z for z in rc.data(rc.MON / "cuts.json") if z["block"] == "NR02")
    row = next(z for z in rc.rows(rc.MON / "opportunities.csv") if z["block"] == "NR02")
    w = nr["overlap"]
    rc.validate_vote(w, row)
    assert action(True, 0, True, False, True) == "WAIT"
    assert action(True, 3, True, False, True) == "SERIAL"
    assert action(True, 3, True, True, False) == "HANDOFF"
    assert action(True, 4, True, True, False) == "SERIAL"
    assert action(True, 1, False, True, False) == "SERIAL"
    w["vote"]["views"][-1]["tick"] += 1
    with pytest.raises(ValueError, match="camera chronology"):
        rc.validate_vote(w, row)
    observation = [0.0] * 53
    observation[30], observation[37] = 0.020, 4
    h = [(i, 10 if i == 14 else i - 3, observation) for i in range(10, 15)]
    assert not inspect_views(h, [0, 0], 14)["trend"]
