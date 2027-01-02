"""Unit, boundary, negative, zero-pollution, and 3D geometry tests for R46-A6."""

from __future__ import annotations

import math
from copy import deepcopy

import numpy as np
import pytest

from research.r42b import docking_guard
from research.r44.policy import DEADLINE_CMD_CUTOFF_TICK
from research.r46a_relift.audit_a63_retract import (
    CUBE_HALF,
    EE_LOCAL_IN_LINK6,
    LINK6_CAP_LEN,
    LINK6_CAP_RAD,
    link6_capsule_to_cube_clearance_mm,
    segment_to_aabb_distance,
)
from research.r46a_relift.fork_audit import (
    PacketRecord,
    StreamExitStatus,
    verify_ordered_packet_stream,
)
from research.r46a_relift.policy_a62 import (
    LiftStep,
    R46A6ReliftPolicy,
    evaluate_lift_handoff_gate,
    evaluate_w_entry_gate,
    select,
)
from rua.harness.mobile import IDLE, MobileRequest


def _make_row(
    *,
    tick: int = 3800,
    sim_s: float = 38.0,
    auth: int = 2,
    epoch: int = 1,
    cid: int = 1130,
    arm_busy: float = 0.0,
    ee_x: float = 0.425,
    ee_y: float = 1.120,
    ee_z: float = 0.605,
    base_x: float = -0.02,
    base_y: float = 1.12,
    base_z: float = 0.328,
    feet: float = 15.0,
    protected: float = 0.0,
    vis_obj_z: float = 0.590,
    vis_pad: int = 3,
    vis_sup: int = 0,
    base_spd: float = 0.0,
    loco_settled: float = 60.0,
    tilt_deg: float = 1.0,
) -> tuple[float, ...]:
    row = [0.0] * 52
    row[0] = float(tick)
    row[1] = float(sim_s)
    row[2] = float(sim_s)
    row[3] = float(int(sim_s * 1e9))
    row[4] = float(auth)
    row[5] = float(epoch)
    row[6] = float(cid)
    row[7] = float(arm_busy)
    row[8] = float(ee_x)
    row[9] = float(ee_y)
    row[10] = float(ee_z)
    row[15] = float(base_x)
    row[16] = float(base_y)
    row[17] = float(base_z)
    row[28] = float(feet)
    row[29] = float(protected)
    row[30] = float(ee_x)
    row[31] = float(ee_y)
    row[32] = float(vis_obj_z)
    row[36] = float(vis_pad)
    row[37] = float(vis_sup)
    row[43] = float(base_spd)
    row[45] = float(loco_settled)
    row[47] = float(tilt_deg)
    return tuple(row)


def _arm_pkt(cid: int = 1131, dx: float = 0.0, dy: float = 0.0, dz: float = 0.02, dur: float = 0.5):
    return (1.0, float(cid), 1.0, dx, dy, dz, dur, 0.0)


def _completed_step(
    *,
    cid: int = 1130,
    epoch: int = 1,
    version: int = 1,
    scope: tuple = ("SL", 0),
    phase_enter_tick: int = 3700,
    dz: float = 0.09,
    seen_busy: bool = True,
    active_tick: int | None = 3710,
    completed_tick: int | None = 3790,
) -> LiftStep:
    return LiftStep(
        cid=cid,
        epoch=epoch,
        version=version,
        scope=scope,
        phase_enter_tick=phase_enter_tick,
        proposal_tick=phase_enter_tick + 1,
        write_tick=phase_enter_tick + 2,
        send_ns=1_000_000,
        dx=0.0,
        dy=0.0,
        dz=dz,
        dur=0.6,
        seen_busy=seen_busy,
        active_tick=active_tick,
        active_start_z=0.535,
        completed_tick=completed_tick,
    )


def test_select_registry_and_unknown_arm() -> None:
    req = MobileRequest(task_id="r46a6-unit-test", goal_xy=(0.425, 1.12), max_retries=3)
    for arm in ("V", "W_entry", "LIFT_handoff"):
        pol = select(req, arm)
        assert isinstance(pol, R46A6ReliftPolicy)
        assert pol.arm_r46a6 == arm
        assert pol._binding["effect"]["method"] == arm
    with pytest.raises((ValueError, RuntimeError)):
        select(req, "UNKNOWN_ARM")


def test_w_entry_gate_positive_and_boundaries() -> None:
    row = _make_row(ee_x=0.425, ee_y=1.120, ee_z=0.595, base_x=-0.02, vis_pad=3)
    base_kw = dict(
        tick=3800,
        before_phase="CHECK_ALIGN_B",
        after_phase="PRE_PLACE",
        is_post_relift_b=True,
        place_xy=(0.435, 1.120),  # 10 mm <= 22 mm
        goal_version=1,
        applied_version=1,
        row=row,
        vis_source_tick=3797,
        vis_age_ms=30.0,
        v_out_phase="PRE_PLACE",
        v_out_packet=_arm_pkt(dx=0.01, dz=0.01),
        v_out_reason="pre_place",
        pending_none=True,
        writing_none=True,
        unresolved=False,
        halted=False,
        safety_stopped=False,
        aborted=False,
    )
    ok_vote = evaluate_w_entry_gate(**base_kw)
    assert ok_vote.vote_handoff is True
    assert ok_vote.skip_reason == "ok_w_entry_handoff"

    # Negative: not post-relift
    v1 = evaluate_w_entry_gate(**{**base_kw, "is_post_relift_b": False})
    assert not v1.vote_handoff and v1.skip_reason == "not_post_relift_b"

    # Negative: V chose base walk (op==2), not PRE_PLACE arm move
    v2 = evaluate_w_entry_gate(
        **{**base_kw, "v_out_packet": (2.0, 1131.0, 1.0, 0.2, 0.0, 0.0, 0.5, 0.0)}
    )
    assert not v2.vote_handoff and v2.skip_reason == "v_not_pre_place_arm_move"

    # Negative: unrelaxed geometry tcp_z < 595 mm
    v3 = evaluate_w_entry_gate(**{**base_kw, "row": _make_row(ee_x=0.425, ee_y=1.12, ee_z=0.5949)})
    assert not v3.vote_handoff and v3.skip_reason == "tcp_z_lt_595mm"

    # Negative: unrelaxed geometry xy_err > 22 mm
    v4 = evaluate_w_entry_gate(**{**base_kw, "place_xy": (0.4471, 1.120)})
    assert not v4.vote_handoff and v4.skip_reason == "xy_err_gt_22mm"

    # Negative: nose-backoff guard blocks when base_x is too close to Table B
    close_bx = docking_guard.TABLE_FRONT_X_M - (
        docking_guard.NOSE_LOCAL_NORM_M + docking_guard.NOSE_RADIUS_M + 0.005
    )
    v5 = evaluate_w_entry_gate(
        **{**base_kw, "row": _make_row(ee_x=0.425, ee_y=1.12, ee_z=0.605, base_x=close_bx)}
    )
    assert not v5.vote_handoff and v5.skip_reason == "nose_margin_below_guard"

    # Negative: stance not clear (feet != 15)
    v5b = evaluate_w_entry_gate(**{**base_kw, "row": _make_row(feet=7.0)})
    assert not v5b.vote_handoff and v5b.skip_reason == "stance_not_clear"

    # Negative: pad_proxy == 0
    v6 = evaluate_w_entry_gate(
        **{**base_kw, "row": _make_row(ee_x=0.425, ee_y=1.12, ee_z=0.605, vis_pad=0)}
    )
    assert not v6.vote_handoff and v6.skip_reason == "pad_proxy_zero"

    # Negative: past deadline cutoff
    v7 = evaluate_w_entry_gate(**{**base_kw, "tick": DEADLINE_CMD_CUTOFF_TICK})
    assert not v7.vote_handoff and v7.skip_reason == "past_deadline_cutoff"

    # Negative: unapplied goal version / inflight
    v8 = evaluate_w_entry_gate(**{**base_kw, "applied_version": 0})
    assert not v8.vote_handoff and v8.skip_reason == "goal_version_unapplied"
    v9 = evaluate_w_entry_gate(**{**base_kw, "pending_none": False})
    assert not v9.vote_handoff and v9.skip_reason == "inflight_or_unresolved"


def test_lift_handoff_gate_positive_boundaries_and_g2_032_age() -> None:
    row = _make_row(tick=3800, ee_z=0.600, vis_obj_z=0.580, vis_pad=3, vis_sup=0)
    step = _completed_step(epoch=1, version=1, scope=("SL", 0), phase_enter_tick=3700)
    base_kw = dict(
        tick=3800,
        phase="REGRASP_B_LIFT",
        phase_enter_tick=3700,
        goal_version=1,
        applied_version=1,
        scope=("SL", 0),
        lift_steps=(step,),
        row=row,
        vis_source_tick=3795,
        vis_age_ms=50.0,
        v_out_phase="REGRASP_B_LIFT",
        v_out_packet=_arm_pkt(dz=0.025),
        v_out_reason="regrasp_b_lift",
        pending_none=True,
        writing_none=True,
        unresolved=False,
        halted=False,
        safety_stopped=False,
        aborted=False,
    )
    ok = evaluate_lift_handoff_gate(**base_kw)
    assert ok.vote_handoff is True
    assert ok.skip_reason == "ok_lift_handoff"
    assert ok.n_completed_lift == 1

    # Negative: 0 completed lift steps (or wrong epoch/version/scope/phase_enter_tick/uncompleted)
    assert (
        evaluate_lift_handoff_gate(**{**base_kw, "lift_steps": ()}).skip_reason
        == "lt_1_completed_lift:0"
    )
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "lift_steps": (_completed_step(completed_tick=None),)}
        ).skip_reason
        == "lt_1_completed_lift:0"
    )
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "lift_steps": (_completed_step(epoch=9),)}
        ).skip_reason
        == "lt_1_completed_lift:0"
    )
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "lift_steps": (_completed_step(version=2),)}
        ).skip_reason
        == "lt_1_completed_lift:0"
    )
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "lift_steps": (_completed_step(phase_enter_tick=3699),)}
        ).skip_reason
        == "lt_1_completed_lift:0"
    )

    # Exact G2_032 tick 2917 float-vs-int-tick 50 ms critical-age boundary
    v_float = evaluate_lift_handoff_gate(
        **{
            **base_kw,
            "tick": 2917,
            "phase_enter_tick": 2800,
            "lift_steps": (
                _completed_step(phase_enter_tick=2800, active_tick=2810, completed_tick=2890),
            ),
            "vis_source_tick": 2912,
            "vis_age_ms": 50.00000000006111,
            "use_int_tick_age": False,
        }
    )
    assert not v_float.vote_handoff and v_float.skip_reason == "vis_age_out_of_0_50ms"

    v_int = evaluate_lift_handoff_gate(
        **{
            **base_kw,
            "tick": 2917,
            "phase_enter_tick": 2800,
            "lift_steps": (
                _completed_step(phase_enter_tick=2800, active_tick=2810, completed_tick=2890),
            ),
            "vis_source_tick": 2912,
            "vis_age_ms": 50.00000000006111,
            "use_int_tick_age": True,
        }
    )
    assert v_int.vote_handoff is True and v_int.int_tick_age_ms == 50

    # Negative: deployable lift qualification gates
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "row": _make_row(ee_z=0.605, vis_obj_z=0.590, vis_pad=1)}
        ).skip_reason
        == "vis_pad_ne_3:1"
    )
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "row": _make_row(ee_z=0.605, vis_obj_z=0.590, vis_sup=4)}
        ).skip_reason
        == "vis_sup_ne_0:4"
    )
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "row": _make_row(ee_z=0.605, vis_obj_z=0.5799)}
        ).skip_reason
        == "vis_obj_z_lt_580mm"
    )
    assert (
        evaluate_lift_handoff_gate(
            **{**base_kw, "row": _make_row(ee_z=0.5999, vis_obj_z=0.590)}
        ).skip_reason
        == "tcp_z_lt_600mm"
    )

    # Negative: non-upward V command
    assert (
        evaluate_lift_handoff_gate(**{**base_kw, "v_out_packet": _arm_pkt(dz=-0.01)}).skip_reason
        == "v_not_upward_lift_move"
    )


def test_policy_choose_core_zero_pollution_on_handoff() -> None:
    req = MobileRequest(task_id="r46a6-unit-test", goal_xy=(0.425, 1.12), max_retries=3)
    pol = select(req, "LIFT_handoff")
    pol._version = 1
    pol._applied = 1
    before = pol._model
    before.phase = "REGRASP_B_LIFT"
    before.phase_enter_tick = 3700
    before.sub_iters = 7
    before.last_cmd_tick = 3740
    pol._lift_steps = (
        _completed_step(
            epoch=1, version=1, scope=pol.scope, phase_enter_tick=3700, completed_tick=3790
        ),
    )

    after = deepcopy(before)
    after.sub_iters = 8
    after.last_cmd_tick = 3800
    row = _make_row(tick=3800, ee_z=0.604, vis_obj_z=0.590, vis_pad=3, vis_sup=0)
    v_pkt = _arm_pkt(cid=1131, dz=0.025, dur=0.5)

    out_m, out_pkt, out_wait, out_reason = pol._choose_core(before, after, row, v_pkt, 3797, 30.0)
    assert out_pkt == IDLE
    assert out_wait == 0
    assert out_reason == "R46A6_LIFT_HANDOFF_CHECK_B"
    assert out_m.phase == "CHECK_ALIGN_B"
    # Critical zero-pollution invariants: skipped cmd did NOT consume a step or pollute pending
    assert out_m.sub_iters == 0
    assert out_m.phase_enter_tick == 3800
    assert before.sub_iters == 7
    assert out_m.last_cmd_tick == 3740
    assert pol._pending is None
    assert pol._writing is None
    assert pol._unresolved is False
    assert pol.shadow[-1]["skipped_cid"] == 1131

    # Also verify W_entry zero-pollution on CHECK_ALIGN_B -> PRE_PLACE same-tick handoff
    pol_w = select(req, "W_entry")
    pol_w._version = 1
    pol_w._applied = 1
    pol_w._b_close_confirmed_ver = 1
    pol_w._b_relift_entered_ver = 1
    wb = pol_w._model
    wb.phase = "CHECK_ALIGN_B"
    wb.phase_enter_tick = 3799
    wb.sub_iters = 3
    wb.last_cmd_tick = 3750
    wa = deepcopy(wb)
    wa.phase = "PRE_PLACE"
    wa.sub_iters = 4
    wa.last_cmd_tick = 3800
    px, py = float(wb.active_slot_b_xy[0]), float(wb.active_slot_b_xy[1])
    w_row = _make_row(tick=3800, ee_x=px + 0.005, ee_y=py, ee_z=0.605, base_x=-0.02, vis_pad=3)
    w_pkt = _arm_pkt(cid=1132, dx=-0.005, dz=0.005, dur=0.5)
    wm, wpkt, wwait, wreason = pol_w._choose_core(wb, wa, w_row, w_pkt, 3797, 30.0)
    assert wpkt == IDLE
    assert wwait == 0
    assert wreason == "R46A6_W_ENTRY_DESCEND"
    assert wm.phase == "DESCEND_PLACE"
    assert wm.sub_iters == 0
    assert wm.phase_enter_tick == 3800
    assert wb.sub_iters == 3
    assert wm.last_cmd_tick == 3750
    assert pol_w._pending is None
    assert pol_w._writing is None
    assert pol_w.shadow[-1]["skipped_cid"] == 1132


def test_3d_segment_to_aabb_and_link6_capsule_geometry() -> None:
    h = np.array([0.018, 0.018, 0.022], dtype=np.float64)

    # 1. Segment entirely inside box -> 0.0
    assert (
        segment_to_aabb_distance(np.array([0.0, 0.0, 0.0]), np.array([0.01, 0.01, 0.01]), h) == 0.0
    )

    # 2. Segment piercing box -> 0.0
    assert segment_to_aabb_distance(np.array([-0.1, 0.0, 0.0]), np.array([0.1, 0.0, 0.0]), h) == 0.0

    # 3. Parallel exterior segment above +Z face at z=0.052 -> exact distance 0.030
    d_par = segment_to_aabb_distance(np.array([-0.05, 0.0, 0.052]), np.array([0.05, 0.0, 0.052]), h)
    assert math.isclose(d_par, 0.030, abs_tol=1e-12)

    # 4. Skew diagonal segment verified against dense numerical sampling
    a = np.array([-0.04, 0.035, 0.040], dtype=np.float64)
    b = np.array([0.05, -0.025, 0.015], dtype=np.float64)
    d_exact = segment_to_aabb_distance(a, b, h)
    ts = np.linspace(0.0, 1.0, 20001)
    pts = a[None, :] + ts[:, None] * (b - a)[None, :]
    ex = np.maximum(0.0, np.abs(pts) - h[None, :])
    d_num = float(np.sqrt(np.min(np.sum(ex * ex, axis=1))))
    assert abs(d_exact - d_num) < 1e-6

    # 5. link6_capsule_to_cube_clearance_mm exact analytical check (identity orientation)
    # Place link6 origin at (0, 0, z0), so capsule segment is [0..0.090, 0, z0], EE at EE_LOCAL_IN_LINK6 + (0,0,z0)
    # Cube centered at (0.045, 0, 0) with half_z=0.022 -> surface at z=0.022.
    # Capsule radius = 0.030 -> exact touching at z0 = 0.052 -> clearance = 0.0 mm!
    z0_touch = float(CUBE_HALF[2] + LINK6_CAP_RAD)
    ee_pos = EE_LOCAL_IN_LINK6 + np.array([0.0, 0.0, z0_touch], dtype=np.float64)
    ee_rmat = np.eye(3, dtype=np.float64).reshape(-1)
    cube_pos = np.array([0.5 * LINK6_CAP_LEN, 0.0, 0.0], dtype=np.float64)
    cube_q_id = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64)
    clr_touch = link6_capsule_to_cube_clearance_mm(ee_pos, ee_rmat, cube_pos, cube_q_id)
    assert math.isclose(clr_touch, 0.0, abs_tol=1e-9)

    # Shift EE down by 2.5 mm -> signed clearance == -2.5 mm
    clr_pen = link6_capsule_to_cube_clearance_mm(
        ee_pos - np.array([0.0, 0.0, 0.0025]), ee_rmat, cube_pos, cube_q_id
    )
    assert math.isclose(clr_pen, -2.5, abs_tol=1e-9)

    # Rotate cube 90 deg about Y so half-extent along Z becomes CUBE_HALF[0]=0.018 (4 mm shorter!)
    q_y90 = np.array([math.sqrt(0.5), 0.0, math.sqrt(0.5), 0.0], dtype=np.float64)
    clr_rot = link6_capsule_to_cube_clearance_mm(ee_pos, ee_rmat, cube_pos, q_y90)
    assert math.isclose(clr_rot, 4.0, abs_tol=1e-9)


def test_ordered_packet_stream_verifier_real_eof_and_faults() -> None:
    p1 = PacketRecord(
        10, "REGRASP_B_LIFT", 1, 100, (1.0, 100.0, 1.0, 0.0, 0.0, 0.08, 0.6, 0.0), "sent"
    )
    p2 = PacketRecord(75, "REGRASP_B_LIFT", 0, None, tuple(IDLE), "idle")
    ref = [p1, p2]

    # 1. Exact ordered match with clean EOF & no exception
    ok = verify_ordered_packet_stream(
        ref, [p1, p2], StreamExitStatus(eof_seen=True, expected_min_packets=2)
    )
    assert ok.ok is True and ok.reason == "ok_exact_ordered_stream" and ok.first_diff_index is None

    # 2. Real exception propagated (never ignored or masked by constant)
    exc = verify_ordered_packet_stream(
        ref, [p1, p2], StreamExitStatus(eof_seen=True, exc_type="RuntimeError", exc_message="boom")
    )
    assert exc.ok is False and exc.reason == "exception:RuntimeError"

    # 3. Missing EOF (truncated stream) rejected
    no_eof = verify_ordered_packet_stream(ref, [p1, p2], StreamExitStatus(eof_seen=False))
    assert no_eof.ok is False and no_eof.reason == "truncated_no_eof"

    # 4. Reordered packets rejected (even with identical CID set!)
    reord = verify_ordered_packet_stream(ref, [p2, p1], StreamExitStatus(eof_seen=True))
    assert reord.ok is False and reord.first_diff_index == 0

    # 5. Single payload modification rejected (even with identical CID & op!)
    p1_mod = PacketRecord(
        10, "REGRASP_B_LIFT", 1, 100, (1.0, 100.0, 1.0, 0.0, 0.0, 0.079, 0.6, 0.0), "sent"
    )
    mod = verify_ordered_packet_stream(ref, [p1_mod, p2], StreamExitStatus(eof_seen=True))
    assert mod.ok is False and mod.first_diff_index == 0

    # 6. Extra trailing packet rejected
    extra = verify_ordered_packet_stream(ref, [p1, p2, p2], StreamExitStatus(eof_seen=True))
    assert extra.ok is False and extra.first_diff_index == 2
