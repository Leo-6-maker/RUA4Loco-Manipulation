"""Historical observation order. Nothing here calls the live arbitration policy."""

import runpy
from pathlib import Path

import pytest

A = runpy.run_path(str(Path(__file__).resolve().parents[2] / "research/r35b/b1_timing.py"))
PUBLIC = A["PUBLIC"]


def test_all_sealed_controls_and_clocks():
    result = A["verify"](PUBLIC)
    assert (result["admitted"], result["busy"], result["public_arm"]) == (266, 4, 211)
    rows = A["read"](PUBLIC / "all_commands.csv")
    subset = [row for row in rows if A["delayed"](row)]
    assert len(subset) == 180
    assert all(
        float(r["proposal_latest_sim_ms"]) > 25
        and float(r["latest_capture_ms"]) == 0
        and float(r["proposal_capture_ms"]) == 0
        for r in subset
    )
    assert all(float(r["send_rx_ms"]) >= 0 for r in rows)
    assert sum(not r["apply_step"] for r in subset) == 4


def test_same_tick_receipt_cannot_predict_next_sample():
    rows = A["read"](PUBLIC / "busy_timeline.csv")
    for prev, rejected, after in zip(rows[::3], rows[1::3], rows[2::3], strict=True):
        assert prev["receive_tick"] == rejected["proposal_tick"]
        assert prev["rx_feed_busy"] == rejected["proposal_busy"] == "0"
        assert prev["rx_feed_active"] == rejected["proposal_active"] != prev["cid"]
        assert prev["next_active"] == rejected["latest_active"] == prev["cid"]
        assert prev["next_busy"] == rejected["latest_busy"] == "1"
        assert int(after["proposal_tick"]) >= int(rejected["idle_tick"])
        assert after["proposal_busy"] == "0"
        assert not rejected["apply_step"] and rejected["level"] == "rejected"


@pytest.mark.parametrize(
    "bad",
    [
        {"latest_busy": "0"},
        {"next_active": "1008"},
        {"apply_step": "8215"},
        {"receive_tick": "10000"},
    ],
)
def test_reject_rewritten_busy_chronology(bad):
    rows = A["read"](PUBLIC / "all_commands.csv")
    next(r for r in rows if r["result"] == "busy").update(bad)
    with pytest.raises(ValueError):
        A["check"](rows)


def test_omitting_a_control_and_duplicate_are_invalid():
    rows = A["read"](PUBLIC / "all_commands.csv")
    for bad in (rows[:-1], rows[:-1] + rows[:1]):
        with pytest.raises(ValueError):
            A["check"](bad)


def test_no_idle_evidence_or_manifest_substitution(tmp_path):
    with pytest.raises(ValueError):
        A["observed_after"]([[0] * 8, [1] * 8], 0)
    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(ValueError):
        A["verify"](tmp_path)
