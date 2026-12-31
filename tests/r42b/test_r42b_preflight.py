"""Zero-physics preflight regression tests for R42-B S/C/X code freeze."""

from __future__ import annotations

import json
import socket
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from research.r36b.g1 import grade as g1_grade
from research.r37 import authority
from research.r40 import windup
from research.r42a import design as r42a_design
from research.r42b import design, docking_guard, policy, runner, runtime

ROOT = Path(__file__).resolve().parents[2]


def test_r42b_blocks_disjoint_from_r42a_and_locked():
    assert design.verify_blocks_file() == design.BLOCKS_SHA256
    r42a_seeds = {int(r["vision_seed"]) for r in r42a_design.load_blocks()}
    r42b_rows = design.load_blocks()
    r42b_seeds = {int(r["vision_seed"]) for r in r42b_rows}
    assert len(r42b_rows) == 152
    assert len(r42b_seeds) == 152
    assert len(r42b_seeds & r42a_seeds) == 0
    for st, exp_n in design.STAGE_CELL_COUNTS.items():
        assert len(design.expand_stage(st)) == exp_n
    # Confirm Stage S embeds C51 (S01), A03 (S02), and C40 Table A crash (S03)
    s03 = [r for r in r42b_rows if r["block_id"] == "R42B_S03"][0]
    assert (s03["xr_added_ms"], s03["phase"], s03["shift"], s03["relative_rl_phase"]) == (
        "0",
        "1",
        "0",
        "1",
    )


def test_symmetric_ab_docking_guard_stops_both_c51_table_b_and_c40_table_a():
    # 1. Table B (R41-B C51 B historical crash prefix: tick 2583 taper, tick 2597 early_stop)
    dock_b = docking_guard.safe_station_dock_x(0.425)
    assert dock_b == pytest.approx(-0.006)
    g_b_2583 = docking_guard.evaluate_walk_approach_guard(
        base_x_m=-0.036,
        base_y_m=1.12,
        base_yaw=0.0,
        vx_world=0.11,
        tgt_xy=(dock_b, 1.12),
        tgt_yaw=0.0,
        is_last=True,
        proposed_vx_body=0.142,
        proposed_vy_body=0.0,
        proposed_wyaw=0.0,
        proposed_dur=0.28,
    )
    assert g_b_2583["action"] == "clamp_walk"
    assert g_b_2583["station"] == "B"
    assert g_b_2583["dur"] == pytest.approx(0.20)
    assert g_b_2583["vx_body"] < 0.142

    g_b_2597 = docking_guard.evaluate_walk_approach_guard(
        base_x_m=-0.014,
        base_y_m=1.12,
        base_yaw=0.0,
        vx_world=0.14,
        tgt_xy=(dock_b, 1.12),
        tgt_yaw=0.0,
        is_last=True,
        proposed_vx_body=0.142,
        proposed_vy_body=0.0,
        proposed_wyaw=0.0,
        proposed_dur=0.28,
    )
    assert g_b_2597["action"] == "early_stop"
    assert g_b_2597["station"] == "B"

    # 2. Table A (R42-A STOP #80 C40 V exact re-approach states: tick 931 taper+0.20s, tick 957 early_stop!)
    dock_a = docking_guard.safe_station_dock_x(0.435)
    assert dock_a == pytest.approx(-0.004)
    g_a_931 = docking_guard.evaluate_walk_approach_guard(
        base_x_m=-0.03961,
        base_y_m=-0.002,
        base_yaw=0.0,
        vx_world=0.0856,
        tgt_xy=(dock_a, 0.0),
        tgt_yaw=0.0,
        is_last=True,
        proposed_vx_body=0.145,
        proposed_vy_body=-0.0023,
        proposed_wyaw=-0.24,
        proposed_dur=0.28,
    )
    assert g_a_931["action"] == "clamp_walk"
    assert g_a_931["station"] == "A"
    assert g_a_931["dur"] == pytest.approx(0.20)  # Jitter-hardened: 0.20 s already at -39.6 mm!
    assert g_a_931["vx_body"] < 0.11

    g_a_957 = docking_guard.evaluate_walk_approach_guard(
        base_x_m=-0.00487,
        base_y_m=-0.003,
        base_yaw=0.0,
        vx_world=0.1348,
        tgt_xy=(dock_a, 0.0),
        tgt_yaw=0.0,
        is_last=True,
        proposed_vx_body=0.1449,
        proposed_vy_body=-0.0065,
        proposed_wyaw=-0.24,
        proposed_dur=0.28,
    )
    assert g_a_957["action"] == "early_stop"
    assert g_a_957["station"] == "A"

    # 3. Waypoint clamping works symmetrically for BOTH Table A and Table B
    wps_a = [(np.array([0.020, 0.0], dtype=np.float64), 0.0)]
    new_a, info_a = docking_guard.clamp_station_waypoints(wps_a, 0.435)
    assert (
        info_a is not None and info_a["station"] == "A" and new_a[-1][0][0] == pytest.approx(-0.004)
    )
    wps_b = [(np.array([0.010, 0.90], dtype=np.float64), 0.0)]
    new_b, info_b = docking_guard.clamp_station_waypoints(wps_b, 0.425)
    assert (
        info_b is not None and info_b["station"] == "B" and new_b[-1][0][0] == pytest.approx(-0.006)
    )


def test_r42b_policy_arm_identities_and_fairness_switches():
    c = design.expand_stage("C")[0]
    req = design.request_for(c)
    pb = policy.select(req, "B")
    pv = policy.select(req, "V")
    id_b = pb.identity()
    id_v = pv.identity()
    assert id_b["effect"]["r42b_common_dock"] == "R42B_SAFE_DOCK_V2_SYMMETRIC_AB"
    assert id_v["effect"]["r42b_common_dock"] == "R42B_SAFE_DOCK_V2_SYMMETRIC_AB"
    assert id_b["effect"]["r42b_wg_handoff"] == "R42A_STRICT_WG_V2"
    assert id_v["effect"]["r42b_wg_handoff"] == "R42A_STRICT_WG_V2"
    assert id_b["effect"]["r42b_eo_rc"] is False
    assert id_v["effect"]["r42b_eo_rc"] is False
    assert id_b["effect"]["r42b_lift_w"] is False
    assert id_v["effect"]["r42b_lift_w"] is False


def test_strict_wg_v2_three_mandatory_handoff_boundaries():
    c = design.expand_stage("S")[0]
    req = design.request_for(c)

    def _row(tick: int, ee_z: float, active_cid: int, *, protected: int = 0) -> tuple[float, ...]:
        r = [0.0] * 52
        r[0], r[1], r[2], r[4], r[5] = float(tick), 10.0, 9.99, 2.0, 1.0
        r[6], r[7] = float(active_cid), 0.0
        r[8], r[9], r[10] = 0.43, 0.0, ee_z
        r[14] = 1.0
        r[28], r[29], r[43], r[45], r[51] = 15.0, float(protected), 0.005, 60.0, 1.0
        return tuple(r)

    # Boundary 1: 2 lifts completed and wrist STILL < 70 mm -> fail closed (NO OP_RELEASE, NO 3rd lift)
    m = policy.select(req, "B")
    m._wg_retract_active = True
    m._wg_retract_box = windup.TABLE_A_BOX
    m._wg_retract_steps = 2
    m._wg_retract_cid = 1050
    m._wg_retract_seen_active = True
    _, pkt1, _, reason1 = m._safe_retract_step(m._model, _row(500, 0.54, 1050), 499)
    assert reason1 == "R42A_WG_RETRACT_UNVERIFIED"
    assert pkt1[0] == 0.0

    # Boundary 2: Active ID never seen after 120 ticks -> fail closed (NO OP_RELEASE)
    m2 = policy.select(req, "V")
    m2._wg_retract_active = True
    m2._wg_retract_box = windup.TABLE_A_BOX
    m2._wg_retract_steps = 1
    m2._wg_retract_cid = 1051
    m2._wg_retract_seen_active = False
    m2._wg_retract_sent_tick = 400
    _, pkt2, _, reason2 = m2._safe_retract_step(m2._model, _row(520, 0.68, 1049), 519)
    assert reason2 == "R42A_WG_RETRACT_UNVERIFIED"
    assert pkt2[0] == 0.0

    # Boundary 3: Protection/revocation priority
    m3 = policy.select(req, "V")
    m3._wg_retract_active = True
    m3._wg_retract_box = windup.TABLE_A_BOX
    _, pkt3, _, reason3 = m3._safe_retract_step(m3._model, _row(520, 0.68, 1051, protected=1), 519)
    assert reason3 == "R42A_WG_RETRACT_HALT"
    assert pkt3[0] == 0.0


def test_section8_three_mandatory_offline_stop_counterexamples(tmp_path: Path, monkeypatch):
    # 1. Shared lock already held -> authority.exclusive refuses nested/concurrent launch
    lock_file = tmp_path / "r35-physics.lock"
    lock_file.write_text("r42b-test-lock\n", encoding="utf-8")
    monkeypatch.setattr(authority, "LOCK", lock_file)
    monkeypatch.setattr(authority.old, "LOCK", lock_file)
    with authority.exclusive():
        with pytest.raises((BlockingIOError, RuntimeError, OSError, ValueError)):
            with authority.exclusive():
                pass

    # 2. Global STOP active -> ALL stages blocked from any entry point
    now_ok = datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)
    w_ok = design.check_window_and_stop("S", now_utc=now_ok, base=tmp_path)
    assert w_ok["remaining_cells"] == 304
    design.stop_marker(base=tmp_path).write_text(
        json.dumps({"campaign": design.CAMPAIGN, "reason": "test_stop"}), encoding="utf-8"
    )
    for st in design.STAGES:
        with pytest.raises(ValueError, match="R42-B global STOP active"):
            design.check_window_and_stop(st, now_utc=now_ok, base=tmp_path)

    # 3. Parent batch stopped with NO local stage directory/marker -> child stage STILL blocked!
    assert not design.target("X", base=tmp_path).exists()
    with pytest.raises(ValueError, match="R42-B global STOP active"):
        design.check_window_and_stop("X", now_utc=now_ok, base=tmp_path)


def test_r42b_execution_and_supervisor_socketpair_binding_smoke(tmp_path: Path):
    """Verify full R42BExecution + _R42BSupervisor binding before first physics launch."""
    cell = design.expand_stage("S")[0]
    root = tmp_path / "r42b-smoke"
    root.mkdir()
    (root / "assigned.json").write_text(json.dumps([cell]), encoding="utf-8")
    folder = root / cell["run_id"]
    g1_grade._write(
        g1_grade._ticket(folder),
        dict(matrix="abc", run_id=folder.name, cell=g1_grade._hash(cell)),
    )
    folder.mkdir()
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    try:
        ex = runtime.R42BExecution(cell, a, 424242, folder, selector=policy.select)
        sup = runner._R42BSupervisor(folder, cell, ex.task, ex.s.session_id, 123456)
        assert (folder / "binding.json").is_file()
        assert sup.binding["run_id"] == cell["run_id"]
        assert sup.binding["assignment_sha256"] == g1_grade._hash(cell)
        ex.s.close()
    finally:
        a.close()
        b.close()
