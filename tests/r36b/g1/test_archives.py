"""Dual-rail evidence checks. CI consumes the disclosed projection only."""

import csv
import io
import json

import pytest

from research.r35b.b13_terminal import encode, sha
from research.r36b.allocation import ROOT
from research.r36b.g1.archives import _join, write_table
from research.r36b.history import B4, F2, G3


def test_cross_task_readback_is_not_caller_proof():
    with pytest.raises(ValueError, match="restart disagreement"):
        _join({}, {}, {"task_id": "a"}, {"task_id": "b"})


def test_legacy_return_does_not_imply_modern_receipts():
    task = dict(task_id="a", status="verified")
    quality = dict(eligible_for_acceptance=False, credible_claim=True, false_claim=False)
    row = _join({"at42": True}, quality, task, task)
    assert row["legacy_api_false_verified"] and not row["compatible_full"]
    assert row["g1_false_public"] is row["g1_full_acceptance"] is None


def test_locked_history_projection_and_separate_denominators():
    folder = ROOT / "reports/r36b/g1"
    audit = json.loads((folder / "history.json").read_bytes())
    assert audit["matrices"] == dict(b43=B4, g3=G3)
    assert audit["r36_starts"] == 0 and audit["historical_only"]
    rows = [t["summary"] for t in audit["trials"]]
    assert [r["run_id"] for r in rows] == [f"b4_{i:02}" for i in range(1, 13)] + [F2]
    assert sum(r["eligible"] for r in rows) == 9
    assert [r["run_id"] for r in rows if not r["eligible"]] == ["b4_04", "b4_06", "b4_09", "b4_12"]
    for t, r in zip(audit["trials"], rows, strict=True):
        assert sha(encode(t["physical"])) == t["physical_sha256"]
        assert t["first_difference"] is None and t["terminal"] == t["query"]
        assert r["physical"] and r["credible"] and not r["false_claim"]
        assert r["old_full"] == r["compatible_full"]
        assert r["g1_full_acceptance"] is r["g1_false_public"] is None
        assert r["passive_repad"] == int(r["run_id"] == F2)
    projection = io.StringIO()
    write_table(audit, projection)
    assert list(csv.DictReader(io.StringIO(projection.getvalue()))) == list(
        csv.DictReader((folder / "history.csv").read_text().splitlines())
    )


def test_g3_real_passive_return_then_active_relift():
    g3 = json.loads((ROOT / "reports/r36b/g1/history.json").read_bytes())["trials"][-1]["contact"]
    a, b = g3["releases"]
    (force,) = g3["disturbances"]
    assert (a["open_step"], a["pad"]["loss_step"]) == (16495, 16566)
    assert (force["first_step"], force["end_exclusive"]) == (16955, 17019)
    assert force["force_retouch_step"] == 16979 and force["force_repad_step"] == 16992
    assert force["impulse_xyz_ns"] == pytest.approx([0, 0.16896, 0])
    assert a["pad"]["runs"][-1] == [16992, 17030]
    assert force["exposure"]["pad"]["during"]["steps"] == 27
    assert force["exposure"]["pad"]["after"]["steps"] == 11
    assert (a["next_close_step"], a["after_close_first_pad"]) == (19890, 19980)
    assert a["subsequent_lift_runs"] == [[20537, 21521]] and a["subsequent_lift_ms"] == 1968
    assert (b["open_step"], b["pad"]["loss_step"], b["table_b"]["return_step"]) == (
        22245,
        22321,
        22334,
    )
