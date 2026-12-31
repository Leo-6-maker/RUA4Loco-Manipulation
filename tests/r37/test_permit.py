"""Synthetic-only deadline, order and publication checks. No host credentials."""

import pytest

from research.r37 import authority, deadline
from research.r37.design import matrix
from research.r37.records import create


def test_budget_uses_the_same_original_start_for_both_phases():
    assert deadline.budget("D")["latest"] == deadline.T0 + 35100
    assert deadline.budget("V", [52] * 32)["latest"] == deadline.T0 + 30300
    assert deadline.budget("V", [52] * 31 + [79.5])["c_s"] == 80
    with pytest.raises(ValueError):
        deadline.budget("V", [52] * 31)
    with pytest.raises(ValueError):
        deadline.budget("V", [52] * 31 + [float("nan")])
    assert deadline.utc(deadline.END) == "2026-12-29T13:43:37+00:00"
    assert deadline.utc(deadline.EXIT) == "2026-12-29T12:13:37+00:00"


def test_earliest_cutoff_and_rollback():
    anchor = dict(relative_boot_origin_ns=0, monotonic_ns=0, clock_sample_ns=deadline.T0 * 10**9)
    assert deadline.elapsed(anchor, (deadline.T0 + 5, 5.4, 5.5)) == 5.5
    with pytest.raises(ValueError):
        deadline.elapsed(anchor, (deadline.T0 + 3, 7.0, 7.0))
    with pytest.raises(ValueError):
        deadline.elapsed(anchor, (deadline.T0 + 35, 6.0, 35.0))


def test_reject_false_sibling_and_spent(tmp_path):
    cells = matrix("D")
    a, b = cells[:2]
    authority.next_cell(a, cells, [])
    entry = dict(order=1, run_id=a["run_id"], proceed=False)
    with pytest.raises(ValueError):
        authority.next_cell(b, cells, [entry])
    with pytest.raises(ValueError):
        authority.next_cell(dict(a, arm=b["arm"]), cells, [])
    with pytest.raises(ValueError):
        authority.next_cell(b, cells, [])
    with pytest.raises(ValueError):
        authority.allowed("V", tmp_path, tmp_path)
    authority.allowed("D", tmp_path, tmp_path)
    create(tmp_path / "D.spent", b"not a real ticket")
    with pytest.raises(FileExistsError):
        create(tmp_path / "D.spent", b"second")
    with pytest.raises(ValueError):
        authority.allowed("D", tmp_path, tmp_path)
    create(tmp_path / "STOP", b"synthetic")
    with pytest.raises(ValueError):
        authority.allowed("V", tmp_path, tmp_path)
