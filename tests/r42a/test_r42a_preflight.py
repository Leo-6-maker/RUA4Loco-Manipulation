"""Preflight, G.1 docking guard, G.2 strict WG v2 handoff, and Section 8 STOP tests."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import pytest

from research.r37 import authority
from research.r42a import design, docking_guard, policy


def test_blocks_sha256_and_all_152_blocks_balance():
    assert design.verify_blocks_file() == design.BLOCKS_SHA256
    all_rows = design.load_blocks()
    assert len(all_rows) == 152
    total_cells = 0
    for st, exp_n in design.STAGE_CELL_COUNTS.items():
        cells = design.expand_stage(st)
        assert len(cells) == exp_n
        total_cells += len(cells)
    assert total_cells == design.MAX_TOTAL_CELLS == 304

    # Stage C balance: 64 SL pairs -> 32 each of 0/40ms, 16 each of BV/VB per delay
    c_blocks = design.load_blocks("C")
    assert len(c_blocks) == 64
    assert all(b["template"] == "SL" for b in c_blocks)
    for dms in ("0", "40"):
        sub = [b for b in c_blocks if b["xr_added_ms"] == dms]
        assert len(sub) == 32
        assert sum(b["arm_1"] == "B" for b in sub) == 16
        assert sum(b["arm_1"] == "V" for b in sub) == 16


def test_scx_arm_identity_and_no_eo_rc_inheritance():
    s_cells = design.expand_stage("S")
    b_cell = next(c for c in s_cells if c["arm"] == "B")
    v_cell = next(c for c in s_cells if c["arm"] == "V")
    b_pol = policy.select(design.request_for(b_cell), "B")
    v_pol = policy.select(design.request_for(v_cell), "V")

    bi = b_pol.identity()["effect"]
    vi = v_pol.identity()["effect"]
    assert bi["method"] == "B" and vi["method"] == "V"
    assert bi["r42a_common_dock"] == vi["r42a_common_dock"] == "R42A_SAFE_DOCK_V1"
    assert bi["r42a_wg_handoff"] == vi["r42a_wg_handoff"] == "R42A_STRICT_WG_V2"
    assert bi["r42a_eo_rc"] is False and vi["r42a_eo_rc"] is False
    # Control B MUST NOT receive V's higher-level switches!
    assert b_pol.use_wg is True and b_pol.allow_rec is True
    assert b_pol.use_mv is False and b_pol.use_cd is False and b_pol.use_eo is False
    assert b_pol.use_pd is False and b_pol.use_w is False and b_pol.use_t is False
    # Candidate V keeps all H40_V2 switches ON without EO-RC
    assert v_pol.use_wg is True and v_pol.allow_rec is True
    assert v_pol.use_mv is True and v_pol.use_cd is True and v_pol.use_eo is True
    assert v_pol.use_pd is True and v_pol.use_w is True and v_pol.use_t is True


def test_g1_docking_guard_catches_c51_b_visible_prefix_and_preserves_reach():
    # Standard slot_b_x = 0.425 m -> dock_x = -6.0 mm (dx_b = 431 mm <= 445 mm B_SAFE_DX!)
    dock_x = docking_guard.safe_station_b_dock_x(0.425)
    assert abs(dock_x - (-0.006)) < 1e-9
    assert 0.375 <= (0.425 - dock_x) <= 0.445
    # Extreme nudged cube at 0.453 m stays reachable and <= +2.0 mm
    dock_far = docking_guard.safe_station_b_dock_x(0.453)
    assert dock_far <= 0.002 + 1e-9
    assert (0.453 - dock_far) <= 0.455

    # Exact C51 B visible state at t=2597 (bx=-23.31 mm, vx=+0.135 m/s, 1.51 s before alarm):
    # Forward lunge (+0.142 m/s, dur=0.28 s) MUST be tapered/stopped!
    g_2597 = docking_guard.evaluate_walk_approach_guard(
        base_x_m=-0.02331,
        base_y_m=1.1124,
        base_yaw=0.036,
        vx_world=0.135,
        tgt_xy=(dock_x, 1.12),
        tgt_yaw=0.0,
        is_last=True,
        proposed_vx_body=0.142,
        proposed_vy_body=0.031,
        proposed_wyaw=-0.012,
        proposed_dur=0.28,
    )
    assert g_2597["action"] in ("early_stop", "clamp_walk")
    if g_2597["action"] == "clamp_walk":
        assert g_2597["vx_body"] < 0.08
        assert g_2597["dur"] <= 0.20

    # Once inside early-stop band (bx=-14 mm, vx=+0.14 m/s, ey=5 mm): MUST early_stop!
    g_stop = docking_guard.evaluate_walk_approach_guard(
        base_x_m=-0.014,
        base_y_m=1.115,
        base_yaw=0.01,
        vx_world=0.14,
        tgt_xy=(dock_x, 1.12),
        tgt_yaw=0.0,
        is_last=True,
        proposed_vx_body=0.142,
        proposed_vy_body=0.01,
        proposed_wyaw=0.0,
        proposed_dur=0.28,
    )
    assert g_stop["action"] == "early_stop"


def _make_standing_row(
    tick: int,
    *,
    tcp_z: float,
    cid_active: int,
    arm_busy: float = 0.0,
    protected: float = 0.0,
    obs_age: float = 0.0,
) -> tuple[float, ...]:
    row = [0.0] * 52
    row[0] = float(tick)
    row[1] = 10.0 + 0.01 * tick
    row[2] = row[1] - obs_age
    row[4] = 2.0  # mode 2
    row[5] = 1.0  # epoch 1
    row[6] = float(cid_active)
    row[7] = arm_busy
    row[8], row[9], row[10] = 0.42, 0.0, tcp_z
    row[11], row[12], row[13], row[14] = 0.0, 0.0, 0.0, 1.0
    row[28] = 15.0  # 4 feet
    row[29] = protected
    row[38] = 0.0  # walk_busy=0
    row[41] = 0.0
    row[43] = 0.0
    row[45] = 80.0  # settled >= 55
    return tuple(row)


def test_g2_strict_wg_handoff_boundaries():
    s_cells = design.expand_stage("S")
    cell = next(c for c in s_cells if c["arm"] == "V")
    req = design.request_for(cell)

    # Boundary 1: After 2 lifts completed, wrist STILL < 70 mm -> NO OP_RELEASE, NO 3rd lift, fail closed!
    pol = policy.select(req, "V")
    pol._wg_retract_active = True
    pol._wg_retract_steps = 2
    pol._wg_retract_cid = 1009
    pol._wg_retract_seen_active = True
    row_low = _make_standing_row(720, tcp_z=0.560, cid_active=1009, arm_busy=0.0)
    _, pkt, _, reason = pol._safe_retract_step(deepcopy(pol._model), row_low, 717)
    assert pkt[0] == 0.0  # IDLE — NEVER OP_RELEASE (4) and NEVER 3rd lift (1)!
    assert reason == "R42A_WG_RETRACT_UNVERIFIED"
    assert pol._wg_retract_unverified_reason == "clearance_below_70mm_after_2_lifts"

    # Boundary 2: Active ID unseen after 120 ticks -> NO OP_RELEASE, fail closed!
    pol2 = policy.select(req, "V")
    pol2._wg_retract_active = True
    pol2._wg_retract_steps = 1
    pol2._wg_retract_cid = 1008
    pol2._wg_retract_sent_tick = 545
    pol2._wg_retract_seen_active = False
    row_unseen = _make_standing_row(665, tcp_z=0.650, cid_active=1007, arm_busy=0.0)
    _, pkt2, _, reason2 = pol2._safe_retract_step(deepcopy(pol2._model), row_unseen, 662)
    assert pkt2[0] == 0.0
    assert reason2 == "R42A_WG_RETRACT_UNVERIFIED"
    assert pol2._wg_retract_unverified_reason == "active_id_unseen"

    # Boundary 3: Revocation / protection takes immediate priority!
    pol3 = policy.select(req, "V")
    pol3._wg_retract_active = True
    pol3._wg_retract_steps = 2
    pol3._wg_retract_cid = 1009
    pol3._wg_retract_seen_active = True
    pol3._halted = True
    row_high = _make_standing_row(720, tcp_z=0.650, cid_active=1009, arm_busy=0.0)
    _, pkt3, _, reason3 = pol3._safe_retract_step(deepcopy(pol3._model), row_high, 717)
    assert pkt3[0] == 0.0
    assert reason3 == "R42A_WG_RETRACT_HALT"

    # Positive verified case: lift confirmed active + idle + fresh + wrist >= 70 mm -> clean OP_RELEASE!
    pol4 = policy.select(req, "V")
    pol4._wg_retract_active = True
    pol4._wg_retract_steps = 2
    pol4._wg_retract_cid = 1009
    pol4._wg_retract_seen_active = True
    _, pkt4, _, reason4 = pol4._safe_retract_step(deepcopy(pol4._model), row_high, 717)
    assert pkt4[0] == 4.0  # OP_RELEASE
    assert reason4 == "R41B_WG_SAFE_RELEASE"


def test_section8_three_mandatory_offline_stop_counterexamples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    now_ok = datetime(2026, 12, 30, 10, 0, 0, tzinfo=UTC)

    # Counterexample 1: Shared physics lock already held -> refuses launch!
    # Use isolated lock file in tmp_path so test works identically on clean CI runners.
    lock_file = tmp_path / "r35-physics.lock"
    lock_file.write_text("r42a-test-lock\n", encoding="utf-8")
    monkeypatch.setattr(authority, "LOCK", lock_file)
    monkeypatch.setattr(authority.old, "LOCK", lock_file)
    with authority.exclusive():
        with pytest.raises((BlockingIOError, OSError, RuntimeError, ValueError)):
            with authority.exclusive():
                pass

    # Counterexample 2: Global STOP present -> refuses launch from EVERY stage entry point (S, C, X, D, L, Y)!
    sm = design.stop_marker(base=tmp_path)
    sm.write_text(
        json.dumps(
            {"campaign": design.CAMPAIGN, "stage": "S", "reason": "native_safety_protection"}
        ),
        encoding="utf-8",
    )
    for st in design.STAGES:
        with pytest.raises(ValueError, match="R42-A global STOP active"):
            design.check_window_and_stop(st, now_utc=now_ok, base=tmp_path)

    # Counterexample 3: Parent batch stopped while sub-stage (D, L, Y) has NO local marker -> STILL refuses!
    for sub in ("D", "L", "Y"):
        sub_dir = design.target(sub, base=tmp_path)
        assert not sub_dir.exists()
        with pytest.raises(ValueError, match="R42-A global STOP active"):
            design.check_window_and_stop(sub, now_utc=now_ok, base=tmp_path)

    # Bonus: 45-minute cutoff guard refuses launch!
    sm.unlink()
    near_deadline = datetime(2026, 12, 30, 20, 30, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="cutoff"):
        design.check_window_and_stop("C", now_utc=near_deadline, base=tmp_path)


def test_r42a_execution_and_supervisor_binding_smoke(tmp_path: Path):
    import socket

    from research.r36b.g1 import grade as g1_grade
    from research.r42a import runner, runtime

    cell = design.expand_stage("S")[0]
    folder = tmp_path / cell["run_id"]
    folder.mkdir(parents=True)
    g1_grade._write(g1_grade._ticket(folder), dict(run_id=cell["run_id"], test=True))
    ch, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    try:
        ex = runtime.R42AExecution(cell, ch, 12345, folder, selector=policy.select)
        sup = runner._R42ASupervisor(folder, cell, ex.task, ex.s.session_id, 1000)
        assert sup.binding["run_id"] == cell["run_id"]
        assert (folder / "binding.json").is_file()
        b = ex.binding("owner-test")
        assert b["contract"] == "R42A/harness-v1"
        assert b["policy"]["effect"]["method"] == cell["arm"]
        ex.s.close()
    finally:
        ch.close()
        peer.close()
