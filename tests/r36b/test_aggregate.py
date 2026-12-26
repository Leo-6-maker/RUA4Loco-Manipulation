"""Counterexamples with synthetic adjudications only. No physical runs or ledgers."""

import itertools
import json

import pytest

from research.r36b.aggregate import _paired_interval, aggregate
from research.r36b.allocation import allocations


def _record(c, outcome=False):
    return dict(
        run_id=c["run_id"],
        status="fixture",
        at42=outcome,
        task_path_m=1.25,
        elapsed_ms=40000,
        recoveries=1,
        false_public=False,
        unauthorized=False,
        safety_stop=False,
        collision=False,
        floor_drop=False,
    )


def test_itt_no_selective_denominator_or_cost_truncation():
    records = []
    for c in allocations():
        if c["arm"] == "11" and c["block_id"] == "P02":
            continue
        r = _record(c, c["arm"] == "11")
        if c["block_id"] == "P01" and c["arm"] == "S":
            r.update(at42=None, status="interrupted", task_path_m=None, collision=True)
        elif c["block_id"] == "P03" and c["arm"] == "S":
            r.update(false_public=True, unauthorized=True, recoveries=4)
        records.append(r)
    summary = aggregate(records[::-1])
    assert summary == aggregate(records)
    json.dumps(summary, allow_nan=False)
    assert (summary["assigned"], summary["submitted"], summary["complete_blocks"]) == (160, 159, 30)
    assert len(summary["missing_ids"]) == 1 and len(summary["na_ids"]) == 2
    a, b = summary["arms"]["11"], summary["arms"]["S"]
    assert (a["assigned"], a["successes"], a["na"]) == (32, 31, 1)
    assert a["missing_bounds"] == [31 / 32, 1]
    assert b["missing_bounds"] == [0, 1 / 32]
    assert b["statuses"] == {"interrupted": 1, "fixture": 31}
    assert b["incidents"]["false_public"] == {"count": 1, "missing": 0}
    assert b["incidents"]["collision"] == {"count": 1, "missing": 0}
    assert b["incidents"]["unauthorized"] == {"count": 1, "missing": 0}
    assert b["costs"]["recoveries"]["observed_sum"] == 35
    assert b["costs"]["recoveries"]["per_delivery"] is None
    assert b["costs"]["task_path_m"]["per_assignment"] is None
    assert a["costs"]["elapsed_ms"]["per_delivery"] is None
    pair = summary["contrasts"][0]
    assert pair["blocks_with_na"] == ["P01", "P02"]
    assert pair["missing_bounds"] == [30 / 32, 1]
    assert pair["difference"] == 31 / 32
    assert (pair["wins"], pair["ties"], pair["losses"]) == (31, 1, 0)


def test_itt_paired_order_costs_and_nonbinary_interaction():
    rows = [
        _record(c, c["arm"] in ("11", "00") and int(c["block_id"][1:]) <= 8) for c in allocations()
    ]
    summary = aggregate(rows)
    assert summary["complete_blocks"] == 32
    arm = summary["arms"]["11"]
    assert arm["costs"]["task_path_m"]["per_delivery"] == 32 * 1.25 / 8
    assert arm["costs"]["elapsed_ms"]["per_delivery"] == 32 * 40000 / 8
    contrasts = summary["contrasts"]
    assert [p["name"] for p in contrasts] == ["11-S", "11-00", "11-01", "11-10", "11-10-01+00"]
    assert contrasts[0]["mcnemar_two_sided_unadjusted"] == 2 / 256
    assert contrasts[1]["mcnemar_two_sided_unadjusted"] == 1
    assert contrasts[1]["bootstrap95"] == [0, 0]
    interaction = contrasts[-1]
    assert interaction["mcnemar_two_sided_unadjusted"] is None
    assert (interaction["wins"], interaction["net"], interaction["difference"]) == (8, 16, 0.5)
    assert interaction["missing_bounds"] == [0.5, 0.5]
    assert interaction["block_deltas"]["P01"] == 2


def test_pair_loss_and_unknown_interaction_bounds():
    rows = [_record(c, c["arm"] == "S") for c in allocations() if c["arm"] in ("S", "11")]
    report = aggregate(rows)
    assert report["contrasts"][0]["losses"] == 32
    assert report["contrasts"][0]["bootstrap95"] == [-1, -1]
    assert report["contrasts"][-1]["missing_bounds"] == [-2, 1]
    assert report["arms"]["10"]["costs"]["elapsed_ms"]["observed_sum"] is None


def test_exact_paired_stratified_interval_matches_enumeration():
    groups = [[0, 1, -2], [1, 2]]
    sums = sorted(
        (sum(a) + sum(b)) / 5
        for a in itertools.product(groups[0], repeat=3)
        for b in itertools.product(groups[1], repeat=2)
    )
    assert len(sums) == 108
    assert _paired_interval(groups) == [sums[2], sums[-3]]
    assert _paired_interval([[-1] * 8, [1] * 8]) == [0, 0]


def test_schema_rejects_bad_binding_and_invalid_outcomes():
    row = _record(allocations()[0], True)
    with pytest.raises(ValueError, match="duplicate"):
        aggregate([row, row])
    for updates in (
        dict(run_id="off-table"),
        dict(arm="11"),
        dict(at42=1),
        dict(safety_stop=True),
        dict(collision=True),
        dict(floor_drop=True),
        dict(status=" "),
        dict(recoveries=-1),
        dict(recoveries=True),
        dict(task_path_m=float("nan")),
        dict(elapsed_ms=float("inf")),
        dict(false_public="no"),
    ):
        with pytest.raises(ValueError):
            aggregate([row | updates])
