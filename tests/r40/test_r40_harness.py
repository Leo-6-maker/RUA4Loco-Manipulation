"""Offline unit tests and historical counterexample checks for R40 Execution Harness."""

from __future__ import annotations

import csv
from collections import defaultdict

from research.r37.records import ROOT
from research.r40 import design, docking, grasp_verify, policy, recount, verify, windup


def test_windup_table_a_collision_vs_normal():
    """Exact R39 G0-05 & R37 V17 windup inputs must trigger CLOSE_GRIP; normal 4th must KEEP."""
    # R39 G0-05 5th proposal: start_z=0.610111, prev_z=0.540511, tcp_z=0.539006, 4 prior down
    m_crash = windup.evaluate_grasp_windup(
        tcp=(0.44023, -0.00319, 0.539006),
        xyzw=(0.0, 0.0, 0.0, 1.0),
        grasp_xy=(0.43531, -0.00007),
        grasp_z=0.530,
        table_box=windup.TABLE_A_BOX,
        start_z=0.610111,
        prev_z=0.540511,
        confirmed_down_dz=(-0.116161, -0.026136, -0.014910, -0.015241),
        proposed_dz=-0.013058,
    )
    assert m_crash.windup_debt_mm > 100.0
    assert m_crash.projected_debt_mm > 113.0
    assert m_crash.last_progress_mm < 2.0
    assert windup.decide_windup_action(m_crash) == "CLOSE_GRIP"

    # Normal 4th proposal (debt ~82 mm, projected ~95 mm) must KEEP!
    m_normal = windup.evaluate_grasp_windup(
        tcp=(0.438, 0.0, 0.5387),
        xyzw=(0.0, 0.0, 0.0, 1.0),
        grasp_xy=(0.435, 0.0),
        grasp_z=0.530,
        table_box=windup.TABLE_A_BOX,
        start_z=0.610,
        prev_z=0.538,
        confirmed_down_dz=(-0.115, -0.025, -0.0135),
        proposed_dz=-0.0125,
    )
    assert m_normal.windup_debt_mm < 90.0
    assert windup.decide_windup_action(m_normal) == "KEEP"

    # High windup but NOT aligned horizontally -> SAFE_ABORT (never blindly close or crash!)
    m_misaligned = windup.evaluate_grasp_windup(
        tcp=(0.480, 0.0, 0.539),
        xyzw=(0.0, 0.0, 0.0, 1.0),
        grasp_xy=(0.435, 0.0),
        grasp_z=0.530,
        table_box=windup.TABLE_A_BOX,
        start_z=0.610,
        prev_z=0.540,
        confirmed_down_dz=(-0.116, -0.026, -0.015, -0.015),
        proposed_dz=-0.013,
    )
    assert windup.decide_windup_action(m_misaligned) == "SAFE_ABORT"


def test_windup_separation_across_all_97_archived_runs():
    """Verify WG debt/progress trigger hits both R37/R39 alarms & 0 normal runs."""
    r39 = ROOT / "reports/r39"
    props = list(csv.DictReader((r39 / "history/proposals.csv").open(encoding="utf-8")))
    pickup = {
        r["run_id"]: r for r in csv.DictReader((r39 / "history/pickup.csv").open(encoding="utf-8"))
    }
    by_run: dict[str, list[dict]] = defaultdict(list)
    for p in props:
        by_run[p["run_id"]].append(p)

    triggered_stops = 0
    triggered_stalled_fifth = 0
    triggered_normal = 0
    for rid, plist in by_run.items():
        confirmed: list[float] = []
        start_z = prev_z = None
        hit = False
        for p in plist:
            if p["accepted"] != "1":
                continue
            dz = float(p["dz_mm"])
            z = float(p["z_mm"])
            if start_z is None:
                start_z = z
            if dz < 0.0 and len(confirmed) >= windup.MIN_CONFIRMED_DOWN:
                debt = -sum(confirmed) - (start_z - z)
                proj = debt - dz
                prog = (prev_z - z) if prev_z is not None else 999.0
                tgt_z = float(pickup[rid]["grasp_target_mm"])
                if (
                    debt >= windup.WINDUP_DEBT_TRIGGER_MM
                    and proj >= windup.PROJECTED_DEBT_TRIGGER_MM
                    and prog <= windup.STALL_PROGRESS_MM
                    and z - tgt_z <= windup.GRASPABLE_Z_ABOVE_TARGET_MM
                ):
                    hit = True
                    break
            if dz < 0.0:
                confirmed.append(dz)
                prev_z = z
        pk = pickup[rid]
        if hit:
            if pk["stop"] == "1":
                triggered_stops += 1
            elif pk["fifth_ms"] != "NA":
                triggered_stalled_fifth += 1
            else:
                triggered_normal += 1
    assert triggered_stops == 2  # Both R37 V17 and R39 G0-05 caught!
    assert (
        triggered_stalled_fifth == 6
    )  # All remaining stalled 5th-descent runs (min_wrist 3-17 mm)
    assert triggered_normal == 0  # Zero non-stalled normal runs touched!


def test_coupled_dual_envelope_docking_geometry():
    """Verify CD finds valid shared-envelope single docks for historical BASE failures."""
    # R39 G0-02/G0-03 regime: slot_b=(0.425, 0.900), cube displaced +190 mm in Y
    d = docking.coupled_table_b_dock((0.415, 1.090), (0.425, 0.900), 0.0)
    assert d is not None
    assert abs(d.dy_grasp_mm) <= 135.0
    assert abs(d.dy_place_mm) <= 135.0
    assert 380.0 <= d.dx_grasp_mm <= 445.0
    assert 380.0 <= d.dx_place_mm <= 445.0

    # Extreme displacement (> 270 mm) must cleanly fall back to None (two-walk H1)
    assert docking.coupled_table_b_dock((0.425, 1.250), (0.425, 0.900), 0.0) is None
    # Non-parallel L-station (yaw=pi/2) must safely return None
    assert docking.coupled_table_b_dock((0.0, 0.85), (-0.1, 0.85), 1.5708) is None


def test_multiframe_verify_guard():
    """MV holds single-frame noise spikes & dropped frames, releases after 2 confirmed >15 mm."""
    # Dropped frame (NA07 C2 pattern) -> HOLD
    hold, d1 = verify.should_hold_time_refusal(((3937, 3934, 7.48),), 3938, 0, current_fresh=False)
    assert hold and d1["reason"] == "current_frame_not_fresh"

    # Single fresh spike > 15 mm among settled frames -> HOLD
    views_spike = ((3930, 3927, 8.2), (3933, 3930, 9.1), (3936, 3933, 15.6))
    hold2, d2 = verify.should_hold_time_refusal(views_spike, 3936, 0, current_fresh=True)
    assert hold2 and d2["reason"] == "need_two_fresh_over_15mm"

    # Two distinct fresh frames clearly > 15 mm (median > 15 mm) -> ALLOW refusal
    views_bad = ((3930, 3927, 62.1), (3933, 3930, 64.8))
    hold3, d3 = verify.should_hold_time_refusal(views_bad, 3933, 0, current_fresh=True)
    assert not hold3 and d3["reason"] == "confirmed_outside_15mm"

    # Deadline cutoff -> never hold past tick 4170
    hold4, _ = verify.should_hold_time_refusal(views_spike, 4170, 0, current_fresh=True)
    assert not hold4


def test_r40_design_disjointness_and_balance():
    """All held-out 40H1 & 40A1 blocks must be disjoint from R36-R39 and from each other."""
    m1 = design.matrix("40M1")
    m2 = design.matrix("40M2")
    h1 = design.matrix("40H1")
    h2 = design.matrix("40H2")
    a1 = design.matrix("40A1")
    assert len(m1) == 12
    assert len(m2) == 6
    assert len(h1) == 40
    assert len(h2) == 40
    assert len(a1) == 32

    exec_ps, hist_seeds = design._historical_exclusions()
    h1_ps = {(c["phase"], c["shift"]) for c in h1}
    h2_ps = {(c["phase"], c["shift"]) for c in h2}
    a1_ps = {(c["phase"], c["shift"]) for c in a1}
    assert len(h1_ps) == 20
    assert len(h2_ps) == 20
    assert len(a1_ps) == 8
    assert h1_ps.isdisjoint(exec_ps) and h2_ps.isdisjoint(exec_ps) and a1_ps.isdisjoint(exec_ps)
    assert h1_ps.isdisjoint(a1_ps) and h1_ps.isdisjoint(h2_ps) and h2_ps.isdisjoint(a1_ps)

    h1_seeds = {c["vision_seed"] for c in h1}
    h2_seeds = {c["vision_seed"] for c in h2}
    a1_seeds = {c["vision_seed"] for c in a1}
    assert len(h1_seeds) == 20
    assert len(h2_seeds) == 20
    assert len(a1_seeds) == 8
    assert h1_seeds.isdisjoint(hist_seeds) and h2_seeds.isdisjoint(hist_seeds)
    assert a1_seeds.isdisjoint(hist_seeds)
    assert h1_seeds.isdisjoint(a1_seeds) and h1_seeds.isdisjoint(h2_seeds)
    assert h2_seeds.isdisjoint(a1_seeds)

    # All R40 arms instantiate cleanly and have distinct identities
    identities = set()
    for arm in policy.ARM_CONFIGS:
        req = design.request_for(h1[0])
        p = policy.select(req, arm)
        ident = p.identity()
        assert ident["effect"]["method"] == arm
        identities.add(ident["effect"]["method"])
    assert len(identities) == len(policy.ARM_CONFIGS)


def test_multimodal_grasp_verify_and_waypoint_handoff():
    """PD must catch R40H1_07/12 26.047-26.918 mm sideways grips & reject empty/dropped grips."""
    row = [0.0] * 52
    row[8:11] = [0.433, 1.063, 0.621]
    row[24:26] = [0.02692, 0.02692]  # R40H1_07 exact jaw width (over frozen 26.0 mm proxy!)
    row[30:33] = [0.432, 1.066, 0.604]
    row[44] = 16.0
    held, _ = grasp_verify.verify_multimodal_grasp_hold(tuple(row))
    assert held is True

    # Empty closed jaw (0 N force, cube on table at 522 mm) must NOT be verified held!
    row_drop = list(row)
    row_drop[24:26] = [0.001, 0.001]
    row_drop[32] = 0.522
    row_drop[44] = 0.0
    held_drop, _ = grasp_verify.verify_multimodal_grasp_hold(tuple(row_drop))
    assert held_drop is False

    # Waypoint handoff: safe above 595 mm and within 22 mm XY -> True; too low -> False
    ok, _ = grasp_verify.should_handoff_waypoint("PRE_PLACE", (0.425, 1.101, 0.616), (0.425, 1.120))
    assert ok is True
    too_low, _ = grasp_verify.should_handoff_waypoint(
        "PRE_PLACE", (0.425, 1.120, 0.570), (0.425, 1.120)
    )
    assert too_low is False


def test_r40_independent_recount_matches_sealed_json():
    """Verify zero-dep recount matches sealed reports/r40/recount.json and has no private paths."""
    import json

    computed = recount.recount()
    sealed_path = ROOT / "reports/r40/recount.json"
    sealed = json.loads(sealed_path.read_text(encoding="utf-8"))
    assert computed == sealed
    assert computed["total_cells"] == 130
    assert computed["integrity_faults"] == 0
    assert computed["false_public"] == 0
    assert computed["heldout_disjoint_verified"] is True
    assert computed["campaign_safety_wg"]["unguarded_stops"] == 4
    assert computed["campaign_safety_wg"]["guarded_stops"] == 0
    assert computed["heldout_pooled_28pairs_v2"]["metrics"]["at42"]["cand"] == 26
    assert computed["heldout_pooled_28pairs_v2"]["metrics"]["at42"]["ctrl"] == 21
    assert computed["ablation_40A1"]["H40_V2"]["at42"] == 8

    # Ensure committed R40 public docs contain no host-specific paths
    for rel in ("reports/r40/REPORT.md", "reports/r40/recount.json", "research/r40/PROTOCOL.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "/home/leon" not in text
        assert "C:\\Users" not in text
