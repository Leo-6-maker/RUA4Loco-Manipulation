"""Sealed artifact integrity, stdlib recount parity, isolation, and hygiene tests for R46-A6."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "reports" / "r46a_relift"
CODE_DIR = ROOT / "research" / "r46a_relift"
TEST_DIR = ROOT / "tests" / "r46a_relift"


def test_stdlib_recount_matches_sealed_json() -> None:
    proc = subprocess.run(
        [sys.executable, "-S", "-B", "-m", "research.r46a_relift.recount"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    live = json.loads(proc.stdout)
    sealed = json.loads((REPORT_DIR / "recount.json").read_text(encoding="utf-8"))
    assert live == sealed


def test_sealed_counts_isolation_and_verdicts() -> None:
    rec = json.loads((REPORT_DIR / "recount.json").read_text(encoding="utf-8"))
    assert rec["new_physics_launches"] == 0
    assert all(v == 0 for v in rec["crlf_counts"].values())
    assert all(rec["summary_parity"].values())

    # Pre-decision isolation & deterministic 12x2 sync draft
    iso = rec["isolation_checks"]
    assert iso["forbidden_cols_in_visible_votes"] == []
    assert iso["forbidden_cols_in_sync_draft"] == []
    assert iso["forbidden_cols_in_sync_draft_24cells"] == []
    assert iso["sync_draft_exact_rederivation"] is True
    assert rec["csv_row_counts"]["sync_draft_candidates_csv"] == 12
    assert rec["csv_row_counts"]["sync_draft_24cells_csv"] == 24
    assert sum(iso["sync_draft_by_stratum"].values()) == 12

    # G2_032 tick 2917 critical age audit
    t2917 = rec["g2_032_tick_2917_critical_age"]
    assert t2917["source_tick"] == 2912
    assert t2917["int_source_tick_age_ms"] == 50
    assert t2917["passes_le_50_float"] is False
    assert t2917["passes_le_50_int_tick"] is True

    # A6.1 alignment with audit_r46 & strict cutoff
    g2 = rec["a61_by_split"]["dev_r44_g2"]
    m = rec["a61_by_split"]["retro_r45_m"]
    t = rec["a61_by_split"]["retro_r45_t"]
    assert g2["n_sources"] == 144 and g2["vision_exact"] == 144
    assert m["n_sources"] == 96 and m["vision_exact"] == 96
    assert t["n_sources"] == 20 and t["vision_exact"] == 20
    assert g2["relifted_no_last_open"] == 20
    assert g2["first_relift_ge_37s_posthoc"] == {"n": 31, "at42": 10, "J": 0}
    assert m["first_relift_ge_37s_posthoc"] == {"n": 17, "at42": 7, "J": 0}
    assert g2["all_relifted_2_cmds"] and m["all_relifted_2_cmds"] and t["all_relifted_2_cmds"]
    assert m["strict_vs_old_a1_down_diffs"] == [
        {"block_id": "R45_M_037", "strict_down": 1, "old_a1_down": 2}
    ]

    # A6.2 parity, W_entry falsification, LIFT_handoff bounds
    all260 = rec["a62_splits"]["all_260_v"]
    sl240 = rec["a62_splits"]["combined_sl_240"]
    assert all260["v_exact_parity"] == 260
    assert sl240["W_entry"]["accepted_cmds_changed"] == 10
    assert sl240["W_entry"]["potential_rescue_at42"] == 3
    assert sl240["LIFT_handoff"]["accepted_cmds_changed"] == 113
    assert sl240["LIFT_handoff"]["potential_rescue_at42"] == 15
    assert all260["LIFT_handoff"]["gt_lifted_ok_on_accepted"] == 123
    assert all260["LIFT_handoff"]["gt_not_lifted_on_accepted"] == 0
    assert all260["LIFT_handoff"]["min_gt_obj_z_mm"] >= 580.0

    # A6.3 retract-dip half-open counts & D_15 V counterexample
    rm = rec["a63_retract_cohorts"]["r45_m_all"]
    rg = rec["a63_retract_cohorts"]["r44_g2_v"]
    assert rm["n_last_b_releases"] == 246 and rm["n_with_up_before_42"] == 235
    assert rg["n_last_b_releases"] == 122 and rg["n_with_up_before_42"] == 119
    assert rm["nonpad_spike_500"] == 58 and rg["nonpad_spike_500"] == 29
    assert rm["max_ref_z_dip_500_mm"] == 0.0 and rg["max_ref_z_dip_500_mm"] == 0.0
    assert rm["frozen_v_late_up_gt41300"] == {"n": 5, "at42_pass": 5, "at42_fail": 0}
    d15_v = [
        x
        for x in rec["a63_focus_and_counterexample"]
        if x["block_id"] == "R45_D_15" and x["arm"] == "V"
    ]
    assert len(d15_v) == 1 and d15_v[0]["at42"] == 1 and d15_v[0]["dip_500_mm"] > 4.0

    # Deep 123-run physical margin & 22-uncovered-failure audit
    deep = rec["a64_deep_audit_recount"]
    assert deep["n_triggered_audited"] == 123
    assert deep["table_b_obb_clear_handoff_mm"]["min"] >= 60.0
    assert deep["pre_place_dz_inversion"]["handoff_upward_count"] == 123
    assert deep["pre_place_dz_inversion"]["orig_ca_downward_count"] == 123
    assert deep["cube_spd_mm_s"]["handoff_med"] < deep["cube_spd_mm_s"]["orig_ca_med"]
    assert deep["float_vs_int_50ms_borderline_on_217_evals"] == 0
    assert deep["uncovered_22_relifted_sl_fails"]["total"] == 22
    assert deep["uncovered_22_relifted_sl_fails"]["gt_not_lifted_at_cmd1_end"] == 19
    assert deep["uncovered_22_relifted_sl_fails"]["gt_lifted_conservatively_held"] == 3
    assert deep["codex_c7_block_overlap_count"] == 0

    # Packet-by-packet clipped-prefix & 24-cell counterbalanced sync draft verification
    fk = rec["a64_fork_audit_recount"]
    assert fk["n_candidates"] == 12 and fk["n_cells_24"] == 24
    assert fk["total_pre_fork_packets_verified"] == 38609
    assert fk["pre_fork_v_vs_sealed_all_ok"] is True
    assert fk["pre_fork_v_vs_lh_all_ok"] is True
    assert fk["triggered_10_distinct_zero_pollution_events_ok"] is True
    assert fk["neg_ctrl_2_full_episode_bit_exact"] is True
    assert fk["all_real_eof_no_exc"] is True
    assert fk["cells_24_all_not_run_zero_launches"] is True
    assert fk["cells_24_arm_position_balance"] == {
        "LIFT_handoff_pos1": 6,
        "LIFT_handoff_pos2": 6,
        "V_pos1": 6,
        "V_pos2": 6,
    }


def test_pure_lf_and_no_private_host_paths() -> None:
    forbidden = [
        "/" + "home" + "/" + "leon",
        "C:" + "\\" + "Users",
        "C:" + "/" + "Users",
        "/" + "mnt" + "/" + "c",
    ]
    text_exts = {".py", ".csv", ".json", ".md"}
    for base in (CODE_DIR, TEST_DIR, REPORT_DIR):
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.suffix not in text_exts:
                continue
            raw = p.read_bytes()
            assert b"\r\n" not in raw, f"CRLF detected in {p}"
            txt = raw.decode("utf-8")
            for tok in forbidden:
                assert tok not in txt, f"Private path token {tok!r} leaked in {p}"
