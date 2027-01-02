"""Minimal counterexample unit tests for A0 offline host auditor (zero physics)."""

from __future__ import annotations

from research.r46a.host_audit import (
    audit_clock_sequence,
    audit_wg_retracts,
    classify_sync_termination,
)


def test_wg_auditor_catches_all_three_unverified_schemas_and_missing_shadow():
    # 1. Missing shadow stream MUST be marked unknown, NEVER 0!
    missing = audit_wg_retracts(None, None)
    assert missing["shadow_present"] is False
    assert missing["unverified_status"] == "unknown"
    assert missing["unverified_episodes"] is None

    # 2. Upstream R44 schema: kind == wg_safe_retract_unverified_halt
    sh_new = [
        {"kind": "wg_safe_retract", "action": "lift", "tick": 500, "cid": 1001},
        {
            "kind": "wg_safe_retract_unverified_halt",
            "reason": "active_id_unseen",
            "tick": 530,
            "cid": 1001,
        },
    ]
    res_new = audit_wg_retracts(sh_new, [])
    assert res_new["unverified_status"] == "unverified_halt"
    assert res_new["unverified_episodes"] == 1
    assert res_new["retract_episodes"] == 1

    # 3. Legacy composite schema: kind == wg_safe_retract & action == unverified_halt
    sh_old = [{"kind": "wg_safe_retract", "action": "unverified_halt", "tick": 600, "cid": 1002}]
    res_old = audit_wg_retracts(sh_old, [])
    assert res_old["unverified_status"] == "unverified_halt"
    assert res_old["unverified_episodes"] == 1

    # 4. Proposal-only R42A_WG_RETRACT_UNVERIFIED (nested inside proposal.reason) + deduplication
    props = [
        {"tick": 700, "proposal": {"reason": "R42A_WG_RETRACT_UNVERIFIED"}},
        {"tick": 701, "proposal": {"reason": "R42A_WG_RETRACT_UNVERIFIED"}},
    ]
    res_prop = audit_wg_retracts([], props)
    assert res_prop["unverified_status"] == "unverified_halt"
    assert res_prop["unverified_episodes"] == 1
    assert res_prop["unverified_proposal_hits"] == 2

    # 5. Verified safe retract (2 lifts + release) -> clean
    sh_ok = [
        {"kind": "wg_safe_retract", "action": "lift", "tick": 517, "cid": 1008},
        {"kind": "wg_safe_retract", "action": "lift", "tick": 597, "cid": 1009},
        {
            "kind": "wg_safe_retract",
            "action": "release",
            "tick": 677,
            "active_cid": 1009,
            "wrist_clear_mm": 89.3,
        },
    ]
    res_ok = audit_wg_retracts(sh_ok, [], abort_reason="r42a_windup_safe_retract_abort")
    assert res_ok["unverified_status"] == "clean"
    assert res_ok["retract_episodes"] == 1
    assert res_ok["lift_steps"] == 2
    assert res_ok["verified_releases"] == 1


def test_clock_auditor_detects_reboot_overlap_and_utc_drift():
    entries = [
        {
            "stage": "M",
            "order": 1,
            "run_id": "r1",
            "utc": "2027-01-01T12:00:50+00:00",
            "start_ns": 100_000_000_000,
            "cost_s": 50.0,
        },
        # UTC stepped back by 3s relative to monotonic (no overlap: dt_mono=51s >= 50s)
        {
            "stage": "M",
            "order": 2,
            "run_id": "r2",
            "utc": "2027-01-01T12:01:38+00:00",
            "start_ns": 151_000_000_000,
            "cost_s": 50.0,
        },
        # True overlap: dt_mono=30s < prev_cost=50s
        {
            "stage": "M",
            "order": 3,
            "run_id": "r3",
            "utc": "2027-01-01T12:02:08+00:00",
            "start_ns": 181_000_000_000,
            "cost_s": 40.0,
        },
        # Cross-boot monotonic reset: MUST NOT subtract start_ns across boot cycles or report false overlap!
        {
            "stage": "T",
            "order": 1,
            "run_id": "r4",
            "utc": "2027-01-01T12:10:00+00:00",
            "start_ns": 5_000_000_000,
            "cost_s": 45.0,
        },
    ]
    res = audit_clock_sequence(entries)
    assert res["boot_cycles"] == 2
    assert res["n_overlaps"] == 1
    assert res["overlaps"][0]["run_id"] == "r3"
    assert res["n_utc_mono_jumps"] == 1
    assert res["row_flags"][3]["cross_boot"] is True
    assert res["row_flags"][3]["dt_mono_s"] is None
    assert res["row_flags"][3]["overlap"] is False


def test_sync_termination_distinguishes_pure_prefix_mismatch_from_anomalies():
    base = dict(
        exit_code=0,
        prefix_exact_match=True,
        prefix_mismatch_detail="ok",
        clock_monotonic_ok=True,
        bad_token_events=0,
        active_accept_at_or_after_4200=0,
        has_complete_terminal=True,
        safety_stop=False,
        collision=False,
        eof_or_exception=False,
    )
    assert classify_sync_termination(**base)[0] == "clean_attributable"

    # Explicit prefix diff + clean exit_code=0 + complete terminal + safe -> pure_prefix_mismatch
    v, _ = classify_sync_termination(
        **{
            **base,
            "prefix_exact_match": False,
            "prefix_mismatch_detail": "tick=120 col=10 diff=1e-4",
        }
    )
    assert v == "pure_prefix_mismatch"

    # EOF or non-zero exit or missing terminal MUST NOT be masked as pure_prefix_mismatch!
    assert (
        classify_sync_termination(
            **{
                **base,
                "prefix_exact_match": False,
                "prefix_mismatch_detail": "eof",
                "eof_or_exception": True,
            }
        )[0]
        == "anomaly_stop"
    )
    assert (
        classify_sync_termination(
            **{
                **base,
                "prefix_exact_match": False,
                "prefix_mismatch_detail": "tick=5",
                "exit_code": 1,
            }
        )[0]
        == "anomaly_stop"
    )
    assert (
        classify_sync_termination(
            **{
                **base,
                "prefix_exact_match": False,
                "prefix_mismatch_detail": "tick=5",
                "has_complete_terminal": False,
            }
        )[0]
        == "anomaly_stop"
    )
    assert classify_sync_termination(**{**base, "bad_token_events": 1})[0] == "anomaly_stop"
