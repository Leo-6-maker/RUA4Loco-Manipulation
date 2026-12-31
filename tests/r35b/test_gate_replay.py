"""CPU-only prefix replay and public reconciliation of every G2 ARM proposal."""

import json
import sys
from pathlib import Path

import pytest

# The pytest console entry point may omit the repository namespace.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from research.r35b.b1_timing import BASE, EVIDENCE, PUBLIC, pins, read
    from research.r35b.gate_replay import replay
finally:
    sys.path.pop(0)


def sample(tick, active=0, busy=0, epoch=1):
    row = [0.0] * 52
    row[:8] = tick, tick * 0.01, tick * 0.01, 100 + tick, 2, epoch, active, busy
    row[14] = row[48] = 1
    row[28] = 15
    row[45] = 60
    return (*row, 110 + tick)


def write(tick, cid=1001, epoch=1):
    return tick, (1, cid, epoch, 0.01, 0, 0, 0.5, 0, 0, 0, 0, 0), tick, 120 + tick


def test_no_future_sample_or_rejection_becomes_an_arm():
    def frames():
        yield sample(0)
        yield sample(1, 1001, 1)
        yield sample(2, 1001, 0)
        pytest.fail("future observation consumed")

    x, y, z = replay(frames(), [write(0), write(1, 1002), write(2, 1003)])
    assert x["prior"] is None
    assert y["prior"] == 1001 and y["seen"] and y["R1"] == "arm_busy"
    assert z["prior"] == 1001 and z["R1"] == "allow"


def test_selection_must_be_observed_even_if_current_arm_idle():
    writes = [write(0), write(2, 1002)]
    a, b = replay([sample(0), sample(1), sample(2)], writes)
    assert a["R1"] == b["R0"] == "allow" and b["R1"] == "selection_unobserved"
    _, seen = replay([sample(0), sample(1, 1001, 1), sample(2)], writes)
    assert seen["R1"] == "allow" and seen["seen"] is True
    _, new = replay([sample(0), sample(1), sample(2, epoch=2)], [write(0), write(2, 1002, 2)])
    assert new["prior"] is None and new["R1"] == "allow"


@pytest.mark.parametrize("frames", [[sample(0), sample(2)], [(*sample(0)[:-1], 999), sample(1)]])
def test_gap_or_frame_not_yet_available(frames):
    with pytest.raises(ValueError, match="observation"):
        list(replay(frames, [write(1)]))


def test_public_gate_reconciliation():
    result = json.loads((PUBLIC.parent / "gate_replay.json").read_text())
    assert result["source"] == BASE and result["evidence_sha256"] == EVIDENCE
    assert result["arm_rows"].keys() == pins().keys()
    assert result["commands"]["submit"] == dict(n=270, R0_allow=270, R1_allow=266, R1_arm_busy=4)
    for op, n in {"walk": 793, "grip": 49, "release": 5, "cancel": 15}.items():
        assert result["commands"][op] == dict(n=n, R0_allow=n, R1_allow=n)
    arms = [
        (name, dict(zip(result["arm_columns"], fields, strict=True)))
        for name, rows in result["arm_rows"].items()
        for fields in rows
    ]
    truth = [r for r in read(PUBLIC / "all_commands.csv") if r["op"] == "1"]
    blocked = []
    for (name, row), real in zip(arms, truth, strict=True):
        assert name == real["run_id"]
        for k in (
            "cid",
            "proposal_tick",
            "proposal_active",
            "proposal_busy",
            "latest_tick",
            "epoch",
        ):
            assert row[k] == int(real[k])
        assert row["active"] == int(real["latest_active"]) and row["busy"] == int(
            real["latest_busy"]
        )
        assert row["R0"] == "allow"
        if real["result"] == "busy":
            assert row["R1"] == "arm_busy" and row["prior"] == row["active"] and row["seen"]
            blocked.append((name, row["cid"]))
        else:
            assert real["result"] == "submit" and row["R1"] == "allow"
    assert len(arms) == 270 and blocked == [
        ("async_F1_direct_40", 1008),
        ("async_F1_xr_40", 1008),
        ("async_F1_xr_40", 1013),
        ("async_F1_xr_40", 1086),
    ]
    assert result["arm_counts"]["public"]["submit_R1_allow"] == 207
