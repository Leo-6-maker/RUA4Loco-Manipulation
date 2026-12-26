"""Adversarial copies of G2 + B1 tables. No archive or simulator required.

Mutations run after loading the digest-pinned baseline so that the semantic
rules, independently of file checksums, must detect the counterexamples.
"""

from pathlib import Path
from runpy import run_path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AUDIT = run_path(str(ROOT / "research/r35b/b1_verify.py"))
verify = AUDIT["verify_data"]


@pytest.fixture
def data():
    return AUDIT["load"]()


def test_clean_matrix(data):
    totals = verify(data)
    assert totals["public"] == dict(
        original_claim=8, claim_trusted=8, at42=8, transparent_receipts=6, full_acceptance=6
    )
    assert totals["all"]["claim_trusted"] == 10
    assert totals["all"]["full_acceptance"] == 8
    assert totals["reference"]["full_acceptance"] == 2
    for key in ("direct", "xr"):
        assert totals[key]["claim_trusted"] == 4 and totals[key]["full_acceptance"] == 3


@pytest.mark.parametrize("index", range(9))
def test_every_sync_pair_is_required(data, index):
    del data["parity"][index]
    with pytest.raises(ValueError, match="nine sync pairs"):
        verify(data)


def test_swap_real_direct_and_xr_scores_even_with_equal_physics(data):
    rows = data["scores"]
    direct, xr = rows[1:3]
    assert direct["physical_sha256"] == xr["physical_sha256"]
    rows[1], rows[2] = dict(xr, run_id=direct["run_id"]), dict(direct, run_id=xr["run_id"])
    with pytest.raises(ValueError, match="evidence ownership"):
        verify(data)


@pytest.mark.parametrize("change", ["order", "duplicate", "missing"])
def test_assignment_integrity(data, change):
    rows = data["episodes"]
    if change == "order":
        rows[0], rows[1] = rows[1], rows[0]
    elif change == "duplicate":
        rows[2] = rows[1]
    else:
        del rows[-1]
    with pytest.raises(ValueError, match="assignment order"):
        verify(data)


@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        ("goal_sha256", "0" * 64, "goal"),
        ("safety_stop", "1", "protection"),
        ("unsafe_step", "9950", "protection"),
        ("clean_end", "0", "protection"),
        ("post_cutoff_actions", "1", "protection"),
    ],
)
def test_episode_falsification(data, key, value, match):
    data["episodes"][1][key] = value
    with pytest.raises(ValueError, match=match):
        verify(data)


@pytest.mark.parametrize("window", ["claim", "tail"])
def test_one_step_hole_with_same_row_count(data, window):
    frames = [x for x in data["frames"] if x["window"] == window]
    frames[30]["step"] = frames[31]["step"]
    with pytest.raises(ValueError, match="100-step window"):
        verify(data)


def test_early_report_despite_passing_deadline(data):
    # Advance the original announcement one tick. Even a single unstable
    # frame in the earlier interval rules it out despite the pristine tail.
    for name in ("episodes", "scores"):
        data[name][0]["claim_tick"] = "2144"
    for e in data["events"]:
        if e["run_id"] == "sync_F1_reference" and e["tick"] == 2145:
            e["tick"] -= 1
            e["sim_step"] -= 5
    frames = [
        r for r in data["frames"] if r["run_id"] == "sync_F1_reference" and r["window"] == "claim"
    ]
    for r in frames:
        r["step"] = str(int(r["step"]) - 5)
    frames[0].update(vx="0.015", vy="0", vz="0")
    assert data["episodes"][0]["at42"] == "1"
    with pytest.raises(ValueError, match="claim stability"):
        verify(data)


def test_missing_transition(data):
    row = next(
        e for e in data["events"] if e["event"] == "phase" and e["reason"] == "REGRASP_B_LIFT"
    )
    data["events"].remove(row)
    with pytest.raises(ValueError, match="phase sequence"):
        verify(data)


def test_pads_even_once(data):
    data["frames"][100]["pads"] = "1"
    with pytest.raises(ValueError, match="pad contact"):
        verify(data)


def test_no_unsupported_lift(data):
    data["frames"][0]["support"] = "1"
    with pytest.raises(ValueError, match="simultaneous lift"):
        verify(data)


def test_revoked_sequence_id_wrote(data):
    denied = next(e for e in data["events"] if e["event"] == "old_worker")
    cancel = next(e for e in data["events"] if e["run_id"] == denied["run_id"] and e.get("op") == 2)
    cancel["request_id"] = denied["request_id"]
    with pytest.raises(ValueError, match="revoked ID"):
        verify(data)


def test_duplicate_reissue_after_unknown(data):
    cmds = [e for e in data["events"] if e["event"] == "command"]
    cmds[2]["received"] = False
    cmds[2]["applied_step"] = None
    cmds[3]["request_id"] = cmds[2]["request_id"]
    with pytest.raises(ValueError, match="duplicated"):
        verify(data)


@pytest.mark.parametrize(
    ("key", "value", "reason"),
    [
        ("epoch", 42, "epoch"),
        ("digest", "0" * 64, "request origin"),
        ("received", False, "unattested receipt"),
        ("applied_step", 27000, "first use"),
        ("evidence_id", "0" * 64, "source"),
    ],
)
def test_receipt_chain(data, key, value, reason):
    data["events"][0][key] = value
    with pytest.raises(ValueError, match=reason):
        verify(data)


def test_busy_is_not_an_applied_motion(data):
    clock = next(c for c in data["clocks"] if c["result"] == "busy")
    clock["first_active_step"] = clock["plant_step"]
    with pytest.raises(ValueError, match="busy disposition"):
        verify(data)


def test_terminal_failure_not_promoted_by_successful_tail(data):
    row = next(r for r in data["episodes"] if r["run_id"] == "async_F1_xr_40")
    assert row["status"] == "unknown" and row["at42"] == "1"
    row.update(status="verified", verified_claim42="1")
    next(e for e in data["events"] if e["run_id"] == row["run_id"] and e["event"] == "claim")[
        "reason"
    ] = "verified"
    with pytest.raises(ValueError, match="historical acceptance"):
        verify(data)
