"""Zero-physics offline regression tests for R43 closeout deliverables, recount, and hashes."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from research.r43 import export_manifest, recount

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r43"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_all_locked_r43_execution_files_unchanged():
    for rel, expected in export_manifest.LOCKED_EXECUTION_SHA256.items():
        actual = _sha256(ROOT / rel)
        assert actual == expected, f"Locked R43 execution file drifted: {rel}"


def test_recount_matches_committed_json_and_key_endpoints():
    committed = json.loads((REPORT / "recount.json").read_text(encoding="utf-8"))
    fresh = recount.recount_available()
    for key in ("blocks_sha256", "stage_y", "stage_s", "stage_s2", "stage_m", "stage_c"):
        assert fresh[key] == committed[key], f"Recount drift on {key}"

    # Stage Y (16/16 non-G1 diagnostic)
    sy = fresh["stage_y"]
    assert sy["n_cells"] == 16
    assert sy["completed_diagnostic"] == 16
    assert sy["safety_stops"] == 0
    assert sy["integrity_faults"] == 0
    assert sy["y1_seg1_ref_matched"] == 8
    assert sy["y1_seg2_ref_matched"] == 8

    # Stage S-v1 (16/16 negative Passive Finger-Caging discovery preserved)
    ss = fresh["stage_s"]
    assert ss["n_cells_started"] == 16
    assert ss["safety_stops"] == 0
    assert ss["integrity_faults"] == 0
    assert ss["false_public_known"] == 0
    assert ss["at42"]["control"] == 4
    assert ss["at42"]["candidate"] == 0

    # Stage S2 (16/16 Horizon-Gated R2 gate PASSED)
    ss2 = fresh["stage_s2"]
    assert ss2["n_cells_started"] == 16
    assert ss2["safety_stops"] == 0
    assert ss2["integrity_faults"] == 0
    assert ss2["false_public_known"] == 0
    assert ss2["at42"]["control"] == 2
    assert ss2["at42"]["candidate"] == 4
    assert ss2["J"]["control"] == 1
    assert ss2["J"]["candidate"] == 3
    assert ss2["J"]["losses"] == 0

    # Stage M (64/64 marginal V vs R2)
    sm = fresh["stage_m"]
    assert sm["n_cells_started"] == 64
    assert sm["complete_pairs"] == 32
    assert sm["safety_stops"] == 0
    assert sm["integrity_faults"] == 0
    assert sm["false_public_known"] == 0
    assert sm["at42"]["control"] == 18
    assert sm["at42"]["candidate"] == 17
    assert sm["delivered_exit42"]["control"] == 13
    assert sm["delivered_exit42"]["candidate"] == 16
    assert sm["J"]["control"] == 12
    assert sm["J"]["candidate"] == 16
    assert sm["J"]["wins"] == 6
    assert sm["J"]["losses"] == 2

    # Stage C (128/128 confirmatory B vs R2)
    sc = fresh["stage_c"]
    assert sc["n_cells_started"] == 128
    assert sc["complete_pairs"] == 64
    assert sc["safety_stops"] == 0
    assert sc["integrity_faults"] == 0
    assert sc["false_public_known"] == 0
    assert sc["at42"]["control"] == 21
    assert sc["at42"]["candidate"] == 36
    assert sc["at42"]["wins"] == 18
    assert sc["at42"]["losses"] == 3
    assert sc["at42"]["mcnemar_two_sided_p"] < 0.002
    assert sc["delivered_exit42"]["control"] == 16
    assert sc["delivered_exit42"]["candidate"] == 32
    assert sc["delivered_exit42"]["mcnemar_two_sided_p"] < 0.002
    assert sc["J"]["control"] == 8
    assert sc["J"]["candidate"] == 27
    assert sc["J"]["wins"] == 21
    assert sc["J"]["losses"] == 2
    assert sc["J"]["mcnemar_two_sided_p"] < 1e-4
    assert sc["at42_bounds"]["bounds_pairs"] == [15, 15]
    assert sc["J_bounds"]["bounds_pairs"] == [19, 19]

    # Stage X explicitly recorded as unstarted due to 264-cell cap
    assert committed["stage_x_unstarted"]["n_cells_planned"] == 40
    assert committed["stage_x_unstarted"]["n_cells_started"] == 0


def test_allocation_status_covers_all_280_rows_with_lf():
    p = REPORT / "allocation_status.csv"
    raw = p.read_bytes()
    assert b"\r\n" not in raw, "allocation_status.csv must use LF line endings"
    with p.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 280
    done = [r for r in rows if r["status"] == "completed_clean"]
    unstarted = [r for r in rows if r["status"] == "unstarted_budget_cap"]
    assert len(done) == 240
    assert len(unstarted) == 40
    assert all(r["stage"] == "X" for r in unstarted)


def test_sec4_audits_and_safety_and_rua_llm_handoff():
    sec4 = json.loads((REPORT / "sec4_byaw_and_yaw_audit.json").read_text(encoding="utf-8"))
    s41 = sec4["sec41_byaw_and_stop251"]
    assert s41["r42b_runs_audited"] == 251
    assert s41["reverse_omissions"] == 0
    assert s41["brute_force_any_diff_untriggered"] == 0
    assert s41["shadow_approach_guard_breakdown"]["reconciled_check"] is True
    assert s41["stop_251_forensic"]["propose_tick"] == 4194
    assert s41["stop_251_forensic"]["write_tick"] == 4199
    assert s41["stop_251_forensic"]["receive_tick"] == 4200

    s42 = sec4["sec42_stage_y"]
    assert s42["missing_apply_plus_425_segments"] == 0
    assert s42["section42_yaw_gate_passed"] is True
    assert s42["pos_sign_pairs_passing_gate"] == "4/4"
    assert s42["neg_sign_pairs_passing_gate"] == "4/4"
    assert s42["prefault0"]["states_bin_rows"] == 5888
    assert s42["prefault0"]["commands_accepted"] == 0

    safety = json.loads((REPORT / "safety_ab_all240.json").read_text(encoding="utf-8"))
    assert safety["total_r43_physical_cells"] == 240
    assert safety["total_safety_stops"] == 0
    assert safety["total_integrity_faults"] == 0
    assert safety["cumulative_r42b_plus_r43_zero_stop_streak"] == 491
    assert safety["min_nose_a_raw_mm"] > 15.0
    assert safety["min_nose_b_raw_mm"] > 20.0

    llm = json.loads((REPORT / "rua_llm_handoff_check.json").read_text(encoding="utf-8"))
    assert llm["no_motion_verified"] is True
    assert llm["external_api_used"] is False
    assert llm["extra_physics_runs"] == 0
    assert llm["r43_receipt_handoff"]["all_bindings_ok"] is True
    assert llm["r43_all224_archived_evidence_projection"]["counts"]["rows"] == 224
    assert llm["auto_settlement_binding_audit"]["all_auto_passed"] is True
    assert llm["auto_settlement_binding_audit"]["all_negatives_rejected"] is True


def test_pr3_errata_audits_and_raw_indices():
    err = json.loads((REPORT / "errata_r43_audit.json").read_text(encoding="utf-8"))
    e1 = err["erratum_1_timeline_and_allocation"]
    assert e1["pr2_merged_utc"] == "2026-12-31T07:38:23Z"
    assert e1["r2_commit_8e3a06e9_utc"] == "2026-12-31T07:49:19Z"
    assert e1["delta_after_pr2_merge_s"] == 656
    assert e1["executed_matched_initial_identity"] == 128
    assert e1["executed_changed_or_added"] == 112

    e2 = err["erratum_2_plant_and_raw_index"]
    assert e2["frozen_plant_binary_sha256_verified_on_host"].startswith("56174811")
    assert e2["matches_tail_BINARY_SHA"] is True
    assert e2["raw_archive_index_rows"] == 241

    dc = err["erratum_2_stage_decompositions"]
    assert dc["stage_c_21_J_wins"] == dict(
        total=21,
        r2_only_delivery=14,
        both_delivered_b_unexited=3,
        both_delivered_and_exited_b_unaccepted=4,
    )
    assert dc["stage_c_18_at42_wins"]["r2_only_b_relift"] == 9
    assert dc["stage_c_18_at42_wins"]["both_b_relift"] == 9
    assert dc["stage_c_r2_37_non_J"]["undelivered"] == 28
    assert dc["stage_c_r2_37_non_J"]["deadline_in_placement_already_relifted"] == 9
    assert dc["stage_m_m31_v_false_done_split"]["internal_false_done"] == 1
    assert dc["stage_m_m31_v_false_done_split"]["false_public"] == 0
    assert dc["stage_sv1_both_reached_b"]["both_reached_table_b_pairs"] == 6
    assert dc["stage_sv1_both_reached_b"]["v_cube_disp_range_mm"] == [16.61, 126.87]

    tv = err["erratum_3_tv43_strict_continuous_window"]
    assert tv["total_tv_fast_done"] == 43
    assert tv["all_J1"] == 43
    assert tv["all_false_public"] == 0
    assert tv["cases_with_any_bad_state"] == 0

    for fname, expected_rows in (("allocation_diff_map.csv", 280), ("raw_archive_index.csv", 241)):
        p = REPORT / fname
        raw = p.read_bytes()
        assert b"\r\n" not in raw, f"CRLF in {fname}"
        with p.open(encoding="utf-8", newline="") as fh:
            assert len(list(csv.DictReader(fh))) == expected_rows


def test_manifest_digests_and_zero_host_path_leaks():
    manifest = json.loads((REPORT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["host_path_leaks"] == 0
    assert manifest["accounting"]["started_completed_clean_cells"] == 240
    assert manifest["accounting"]["total_physical_starts_including_prefault0"] == 241
    assert manifest["accounting"]["safety_stops"] == 0
    assert manifest["accounting"]["integrity_faults"] == 0
    assert manifest["accounting"]["false_public_claims"] == 0
    assert manifest["accounting"]["unstarted_cells"] == 40
    for rel, meta in manifest["deliverables"].items():
        p = ROOT / rel
        assert p.is_file(), f"Missing deliverable: {rel}"
        raw = p.read_bytes()
        assert len(raw) == meta["bytes"], f"Byte mismatch: {rel}"
        assert _sha256(p) == meta["sha256"], f"SHA-256 mismatch: {rel}"
        if p.suffix in (".md", ".json", ".csv"):
            txt = raw.decode("utf-8")
            if p.suffix == ".csv":
                assert "\r\n" not in txt, f"CRLF in {rel}"
            for bad in ("/home/leon", "C:\\Users", "C:/Users"):
                assert bad not in txt, f"Host path leak ({bad}) in {rel}"
