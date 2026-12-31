"""Small counterexamples plus invariants of the sealed descent ledger."""

import csv
from collections import Counter

import numpy as np
import pytest

from research.r35b.b4 import descent as ds


def _fixture(count=5, tick=592, busy=False):
    # Synthetic pre-state. Nothing is written to an execution channel.
    p = ds.provider(ds.MobileRequest("fixture"))
    p.phase = ds.DESC
    p.grasp_xy = np.array([0.435, 0.0])
    p.grasp_z = 0.531
    p.last_cmd_tick = 585
    p.sub_iters = count
    row = [0.0] * 52
    row[:8] = [tick, 11.50 + tick * 0.01, 11.50 + tick * 0.01, 1, 2, 1, 1009, int(busy)]
    row[8:11] = [0.435, 0, 0.539]
    row[14] = row[48] = 1
    row[17] = 0.32
    row[28], row[45] = 15, 55
    row[30:33] = [0.435, 0, 0.522]
    row[37] = 1
    return p, tuple(row)


def test_thresholds_are_inclusive():
    assert ds._classify(5, 0.006) == "tolerance"
    assert ds._classify(6, 0.006) == "both"
    assert ds._classify(6, 0.00601) == "limit"
    assert ds._classify(5, 0.00601) == "other"


@pytest.mark.parametrize(
    ("tick", "busy", "phase"), [(591, False, ds.DESC), (592, True, ds.DESC), (592, False, ds.CLOSE)]
)
def test_exact_seventh_tick_and_idle(tick, busy, phase):
    p, row = _fixture(6, tick, busy)
    before = ds.frozen._state(p)
    assert ds._local_probe(p, row, 6)["test_phase"] == phase
    assert ds.frozen._state(p) == before


def test_only_local_veto_rolls_back_and_burns_id():
    p, row = _fixture()
    cid = p.cid + 1
    stage, after, cmd = ds._step(p, row, {"request": cid, "epoch": 1})
    assert cmd[0] == 1 and stage.sub_iters == 6 and stage.last_cmd_tick == 592
    assert after.cid == cid and after.sub_iters == 5 and after.last_cmd_tick == 585
    with pytest.raises(ValueError, match="veto identity"):
        ds._step(p, row, {"request": cid, "epoch": 1})
    _, committed, _ = ds._step(p, row, None)
    assert committed.sub_iters == 6 and committed.last_cmd_tick == 592


def test_cut_before_veto_or_future_on_changed_decision():
    p, row = _fixture()
    _, after, first = ds._step(p, row, None)
    _, eligible = _fixture(tick=599)
    truth = [(592, None, None, ds.DESC, first), (599, None, None, ds.CLOSE, (0.0,) * 12), None]
    branch = ds._first_difference(
        after, 0, [row, eligible, None], truth, {599: None}, [0.435, 0, 0.531]
    )
    assert branch["end_tick"] == 599 and branch["stop"] == "diverged"
    assert branch["test_phase"] == ds.DESC and branch["test_op"] == 1
    assert after.sub_iters == 6


def _rows(name):
    with (ds.PUBLISHED / f"{name}.csv").open() as fd:
        return list(csv.DictReader(fd))


def test_sealed_receipts_and_count_probes():
    summary = _rows("episodes")
    assert len({x["run_id"] for x in summary}) == 24
    assert Counter(x["exit_reason"] for x in summary) == {"tolerance": 21, "limit": 3}
    actions = [r for r in _rows("actions") if r["ordinal"]]
    paths = _rows("paths")
    assert len(actions) == len(paths) == 126
    for a, p in zip(actions, paths, strict=True):
        assert all(a[k] == p[k] for k in ("run_id", "cid", "ordinal", "event"))
        assert a["iters_after"] == p["actual_after"]
        assert int(a["iters_staged"]) == int(a["iters_before"]) + 1
        if a["event"] == "withdrawn":
            assert a["last_after"] == a["last_before"] and not a["rx_tick"]
            assert a["iters_after"] == a["iters_before"] and p["stop"] == "same_exit"
        else:
            assert a["last_after"] == a["tick"] and a["iters_after"] == a["iters_staged"]
            if a["event"] == "busy":
                assert not a["apply_step"] and p["stop"] == "diverged"
            else:
                assert a["level"] == "drive" and a["first_selected_policy"]
    assert Counter(r["event"] for r in actions) == {"submit": 119, "busy": 4, "withdrawn": 3}
    selected = [int(r["tick"]) for r in _rows("focus") if r["selected"] == "True"]
    assert selected == [585, 592, 593, 599] * 2
