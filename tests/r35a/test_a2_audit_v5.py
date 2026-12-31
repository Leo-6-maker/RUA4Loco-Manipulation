"""CPU Stress Tests for Hardened Scorer v5 & Rebuilding Verifier (All 9+1 A2CF_RECOUNT.md Probes)."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (
    REPO_ROOT / "research/r35a",
    REPO_ROOT / "research/r35a/a2_cf",
    REPO_ROOT / "research/r35a/a2_audit",
    REPO_ROOT / "tests/r35a",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import scoring_a2_cf as sc4  # noqa: E402
import scoring_a2_v5 as sc5  # noqa: E402
import verify_a2_audit as va  # noqa: E402
from test_scoring35a_v3 import _write_synth_v3  # noqa: E402


def _make_recount_probe(root: Path, probe: str) -> dict:
    """Exact probe generator from `reports/audit_r35/A2CF_RECOUNT.md`."""
    ev = [
        (2200, 16750, "grip", 10, 5, 0.0),
        (3000, 20750, "grip", 11, 4 if probe == "epoch_back" else 5, 0.044),
    ]
    if probe == "late_walk":
        ev.append((4199, 26745, "walk", 12, 5, 0.0))
    if probe == "at4200":
        ev.append((4200, 26750, "submit", 12, 5, 0.0))

    d = _write_synth_v3(root / probe, origin_k=5750, qual_start_rel=15050, events_rows=ev)
    s = np.fromfile(d / "states.bin", dtype="<f8").reshape(-1, 64)
    s[16800:20750, 59] = 3
    s[16950:20750, 51] = 0.615
    s[16800:20750, 61] = 0
    if probe == "no_prefix":
        s = s[16800:]
    if probe == "gap":
        s = np.delete(s, 18000, axis=0)
    if probe == "missing_lift":
        s = np.delete(s, np.s_[16950:20750], axis=0)
    if probe == "after_claim":
        s[23250:, 49] = 1.2
    s.tofile(d / "states.bin")

    ph = sc4.extract_anonymous_physics_v4(d)
    if probe == "bad_time":
        ph["events"][-1]["sim_time"] = 2.0
    return sc5.score_a2_cf_episode_v5(
        ph,
        target_slot_xy=[0.425, 0.9],
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="ARM",
        initial_action="ARM",
        phase=0,
        shift=0,
        include_v2_v3_v4=False,
    )


def test_v5_all_9_recount_probes(tmp_path: Path) -> None:
    """Every single probe in `reports/audit_r35/A2CF_RECOUNT.md` resolves cleanly under v5."""
    # 1. Valid positive control
    r_ctrl = _make_recount_probe(tmp_path, "control")
    assert r_ctrl["prefix_coverage_ok"] is True
    assert r_ctrl["integrity_ok"] is True
    assert r_ctrl["event_clock_consistent"] is True
    assert r_ctrl["event_epoch_consistent"] is True
    assert r_ctrl["event_time_consistent"] is True
    assert r_ctrl["deadline_compliance_ok"] is True
    assert r_ctrl["claim_evidence_status"] == "credible_at_claim_time"
    assert r_ctrl["claim_time_credible"] is True
    assert r_ctrl["false_claim_at_claim_time"] is False
    assert r_ctrl["final_credible_delivery_42"] is True

    # 2. Destabilized after claim -> causal claim credible, terminal 42 s fails
    r_after = _make_recount_probe(tmp_path, "after_claim")
    assert r_after["integrity_ok"] is True
    assert r_after["claim_evidence_status"] == "credible_at_claim_time"
    assert r_after["claim_time_credible"] is True
    assert r_after["false_claim_at_claim_time"] is False
    assert r_after["at42"] is False
    assert r_after["final_credible_delivery_42"] is False

    # 3. Active command at tick 4200 -> deadline compliance fails
    r_4200 = _make_recount_probe(tmp_path, "at4200")
    assert r_4200["deadline_compliance_ok"] is False
    assert r_4200["final_credible_delivery_42"] is False

    # 4. Epoch regression 5 -> 4 -> rejected!
    r_ep = _make_recount_probe(tmp_path, "epoch_back")
    assert r_ep["event_epoch_consistent"] is False
    assert r_ep["event_clock_consistent"] is False
    assert r_ep["claim_time_credible"] is False
    assert r_ep["false_claim_at_claim_time"] is False
    assert r_ep["final_credible_delivery_42"] is False

    # 5. Event sim_time tampered to 2.0 s -> rejected!
    r_bt = _make_recount_probe(tmp_path, "bad_time")
    assert r_bt["event_time_consistent"] is False
    assert r_bt["event_clock_consistent"] is False
    assert r_bt["claim_time_credible"] is False
    assert r_bt["false_claim_at_claim_time"] is False
    assert r_bt["final_credible_delivery_42"] is False

    # 6. WALK received at 4199 with first possible RL step == 21000 -> deadline compliance fails!
    assert sc5.compute_walk_tick_first_rl_rel_step(4199, 0, 0, 5750) == 21000
    r_lw = _make_recount_probe(tmp_path, "late_walk")
    assert r_lw["walk_first_use_past_deadline_count"] == 1
    assert r_lw["deadline_compliance_ok"] is False
    assert r_lw["final_credible_delivery_42"] is False

    # 7. Missing prefix (starts at step 16800) -> prefix_coverage_ok=False, unverifiable!
    r_np = _make_recount_probe(tmp_path, "no_prefix")
    assert r_np["prefix_coverage_ok"] is False
    assert r_np["integrity_ok"] is False
    assert r_np["claim_evidence_status"] == "unverifiable_incomplete_prefix"
    assert r_np["claim_time_credible"] is False
    assert r_np["false_claim_at_claim_time"] is False
    assert r_np["final_credible_delivery_42"] is False

    # 8. Single dropped frame at step 18000 during lift -> chain undecidable, NEVER credible!
    r_gap = _make_recount_probe(tmp_path, "gap")
    assert r_gap["integrity_ok"] is False
    assert r_gap["chain_evidence_complete_42"] is False
    assert r_gap["claim_evidence_status"] == "unverifiable_incomplete_chain_evidence"
    assert r_gap["claim_time_credible"] is False
    assert r_gap["false_claim_at_claim_time"] is False
    assert r_gap["final_credible_delivery_42"] is False

    # 9. All lift frames deleted -> undecidable (NOT false_claim_proven!)
    r_ml = _make_recount_probe(tmp_path, "missing_lift")
    assert r_ml["integrity_ok"] is False
    assert r_ml["chain_evidence_complete_42"] is False
    assert r_ml["claim_evidence_status"] == "unverifiable_incomplete_chain_evidence"
    assert r_ml["claim_time_credible"] is False
    assert r_ml["false_claim_at_claim_time"] is False
    assert r_ml["final_credible_delivery_42"] is False


def test_v5_epoch_cancel_release_increments_and_hold_refusal(tmp_path: Path) -> None:
    """Legitimate cancel/release (+1) epoch transitions pass; HOLD cannot claim delivery."""
    ev = [
        (0, 5750, "grip", 1, 1, 0.044),
        (100, 6250, "cancel", 2, 2, 0.0),
        (2200, 16750, "grip", 10, 2, 0.0),
        (3000, 20750, "grip", 11, 2, 0.044),
    ]
    d = _write_synth_v3(tmp_path / "ep_ok", origin_k=5750, qual_start_rel=15050, events_rows=ev)
    s = np.fromfile(d / "states.bin", dtype="<f8").reshape(-1, 64)
    s[16800:20750, 59] = 3
    s[16950:20750, 51] = 0.615
    s[16800:20750, 61] = 0
    s.tofile(d / "states.bin")

    ph = sc4.extract_anonymous_physics_v4(d)
    r_arm = sc5.score_a2_cf_episode_v5(
        ph,
        target_slot_xy=[0.425, 0.9],
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="ARM",
        initial_action="ARM",
        include_v2_v3_v4=False,
    )
    assert r_arm["event_epoch_consistent"] is True
    assert r_arm["final_credible_delivery_42"] is True

    r_hold = sc5.score_a2_cf_episode_v5(
        ph,
        target_slot_xy=[0.425, 0.9],
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="HOLD",
        initial_action="HOLD",
        include_v2_v3_v4=False,
    )
    assert r_hold["action_allows_delivery_success"] is False
    assert r_hold["false_claim_at_claim_time"] is True
    assert r_hold["final_credible_delivery_42"] is False


def test_verifier_rejects_summary_only_tampering(tmp_path: Path) -> None:
    """Reproduces exact `summary only` tamper from A2CF_RECOUNT.md and asserts rejection!"""
    base = REPO_ROOT / "reports/r35a/a2_cf"
    out = tmp_path / "reports/r35a/a2_cf"
    shutil.copytree(base, out)

    q = out / "paired_7state_summary.csv"
    with q.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["candidate_id"] == "A2C_01"
    rows[0]["BASE_at42"] = "True"
    rows[0]["BASE_credible42"] = "True"
    with q.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    man = out / "a2_cf_manifest.json"
    doc = json.loads(man.read_bytes())
    doc["files_sha256"][q.name] = hashlib.sha256(q.read_bytes()).hexdigest()
    man.write_bytes(json.dumps(doc).encode("utf-8"))

    with pytest.raises(AssertionError, match="Summary tampering/mismatch on A2C_01 BASE_at42"):
        va.verify_rebuilt_paired_summary(tmp_path)


def test_live_a0_a1_audit_verified() -> None:
    """End-to-end pure-stdlib verification of sealed reports/r35a/a2_audit/ & rebuilt A2-CF summary."""
    res = va.verify_a0_a1_outputs(REPO_ROOT)
    assert res["a0_v5_vs_v4_flips"] == 0
    assert res["short_hold_at42_diffs"] == 3
    assert res["reconstructed_decisions"] == 80
    assert res["a1_cutoff_rows"] == 1320
    assert res["a1_dedup_active_runs"] == 11
    rp = res["rebuilt_paired"]
    assert (rp["q1_base_at42"], rp["q1_base_credible42"]) == (0, 0)
    assert (rp["q2_arm_at42"], rp["q2_arm_credible42"]) == (4, 3)
    assert (rp["q2_base_at42"], rp["q2_base_credible42"]) == (3, 2)
