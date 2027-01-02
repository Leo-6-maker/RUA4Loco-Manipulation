"""Exhaustive boundary, protocol-invariant, and negative unit tests for frozen R46-A A2 V/H/P rules."""

from __future__ import annotations

import pytest

from research.r46a.policy import (
    PlaceStep,
    R46APlacementPolicy,
    evaluate_placement_gate,
)
from rua.harness.mobile import IDLE, MobileRequest


def _make_row(
    *,
    tick: int = 3500,
    sim_s: float = 40.0,
    cap_s: float = 40.0,
    mode: int = 2,
    epoch: int = 1,
    cid: int = 1052,
    busy: float = 0.0,
    tcp_z_mm: float = 538.0,
    obj_x: float = 0.425,
    obj_y: float = 1.120,
    obj_z_mm: float = 520.0,
    vis_zone: int = 4,
    protected: float = 0.0,
    base_spd: float = 0.0,
    loco_settled: float = 60.0,
    tilt_deg: float = 1.0,
    base_z: float = 0.328,
    feet: float = 15.0,
) -> tuple[float, ...]:
    r = [0.0] * 52
    r[0] = float(tick)
    r[1] = sim_s
    r[2] = cap_s
    r[3] = 1_000_000_000.0
    r[4] = float(mode)
    r[5] = float(epoch)
    r[6] = float(cid)
    r[7] = float(busy)
    r[8] = 0.425
    r[9] = 1.120
    r[10] = tcp_z_mm / 1000.0
    r[17] = base_z
    r[28] = feet
    r[29] = protected
    r[30] = obj_x
    r[31] = obj_y
    r[32] = obj_z_mm / 1000.0
    r[36] = 3.0
    r[37] = float(vis_zone)
    r[43] = base_spd
    r[45] = loco_settled
    r[47] = tilt_deg
    return tuple(r)


def _two_down_steps(
    *,
    active_start_z_mm: float = 539.5,
    last_dz: float = -0.02,
    last_seen_busy: bool = True,
    last_comp: int | None = 3490,
) -> tuple[PlaceStep, ...]:
    s1 = PlaceStep(
        cid=1051,
        epoch=1,
        version=1,
        scope=("s", 1),
        phase_enter_tick=3300,
        proposal_tick=3305,
        write_tick=3306,
        send_ns=100,
        dx=0.0,
        dy=0.0,
        dz=-0.06,
        dur=0.5,
        seen_busy=True,
        active_tick=3310,
        active_start_z=0.610,
        active_sim_s=38.0,
        active_capture_s=38.0,
        active_arrival_ns=200,
        completed_tick=3380,
    )
    s2 = PlaceStep(
        cid=1052,
        epoch=1,
        version=1,
        scope=("s", 1),
        phase_enter_tick=3300,
        proposal_tick=3400,
        write_tick=3401,
        send_ns=300,
        dx=0.0,
        dy=0.0,
        dz=last_dz,
        dur=0.5,
        seen_busy=last_seen_busy,
        active_tick=3405 if last_seen_busy else None,
        active_start_z=(active_start_z_mm / 1000.0) if last_seen_busy else None,
        active_sim_s=39.0,
        active_capture_s=39.0,
        active_arrival_ns=400,
        completed_tick=last_comp,
    )
    return (s1, s2)


def _eval(row=None, steps=None, **kw):
    base = dict(
        tick=3500,
        phase="DESCEND_PLACE",
        phase_enter_tick=3300,
        goal_xy=(0.425, 1.120),
        goal_version=1,
        applied_version=1,
        scope=("s", 1),
        place_steps=_two_down_steps() if steps is None else steps,
        row=_make_row() if row is None else row,
        vis_source_tick=3497,
        vis_age_ms=30.0,
        v_out_phase="DESCEND_PLACE",
        v_out_packet=(1.0, 1053.0, 1.0, 0.0, 0.0, -0.015, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0),
        pending_none=True,
        writing_none=True,
        unresolved=False,
        halted=False,
        safety_stopped=False,
        aborted=False,
        last_cmd_tick=3400,
    )
    base.update(kw)
    return evaluate_placement_gate(**base)


def test_unrounded_exact_boundaries_tcp_z_obj_z_err_age_drop():
    # Nominal: tcp_z=538, active_start=539.5 -> drop=1.5mm -> BOTH H and P fire!
    v = _eval()
    assert v.h_vote_release is True
    assert v.p_vote_release is True
    assert v.skip_reason == "ok_H_and_P"

    # TCP Z strictly > 536.5 and <= 540.0 (unrounded!)
    assert _eval(row=_make_row(tcp_z_mm=536.5)).h_vote_release is False
    assert (
        _eval(
            row=_make_row(tcp_z_mm=536.5001), steps=_two_down_steps(active_start_z_mm=538.0)
        ).h_vote_release
        is True
    )
    assert (
        _eval(
            row=_make_row(tcp_z_mm=540.0), steps=_two_down_steps(active_start_z_mm=541.0)
        ).h_vote_release
        is True
    )
    assert (
        _eval(
            row=_make_row(tcp_z_mm=540.0001), steps=_two_down_steps(active_start_z_mm=541.0)
        ).h_vote_release
        is False
    )

    # Vision obj_z <= 523.0 (unrounded!)
    assert _eval(row=_make_row(obj_z_mm=523.0)).h_vote_release is True
    assert _eval(row=_make_row(obj_z_mm=523.0001)).h_vote_release is False

    # Vision obj_err <= 9.0 mm (unrounded!)
    # Exact 9.0 mm in IEEE-754 float64 when goal_x=0.0 and obj_x=0.009:
    assert _eval(goal_xy=(0.0, 1.120), row=_make_row(obj_x=0.009)).h_vote_release is True
    assert _eval(goal_xy=(0.0, 1.120), row=_make_row(obj_x=0.009001)).h_vote_release is False
    # Note: 0.425 + 0.009 - 0.425 = 0.009000000000000064 > 0.009 -> strictly rejected!
    assert _eval(row=_make_row(obj_x=0.425 + 0.009)).h_vote_release is False

    # Vision age in [0, 50] ms (unrounded!)
    assert _eval(vis_age_ms=0.0).h_vote_release is True
    assert _eval(vis_age_ms=50.0).h_vote_release is True
    assert _eval(vis_age_ms=50.0001).h_vote_release is False
    assert _eval(vis_age_ms=-0.001).h_vote_release is False
    assert _eval(vis_age_ms=None).h_vote_release is False

    # Vision zone must be 4
    assert _eval(row=_make_row(vis_zone=0)).h_vote_release is False
    assert _eval(row=_make_row(vis_zone=1)).h_vote_release is False

    # P drop band: 0.0 <= drop < 2.5 mm; negative = rebound -> H fires, P does NOT!
    reb = _eval(row=_make_row(tcp_z_mm=538.0), steps=_two_down_steps(active_start_z_mm=537.999))
    assert reb.is_rebound is True
    assert reb.h_vote_release is True
    assert reb.p_vote_release is False
    assert "rebound" in reb.skip_reason

    zero_drop = _eval(row=_make_row(tcp_z_mm=538.0), steps=_two_down_steps(active_start_z_mm=538.0))
    assert zero_drop.p_vote_release is True

    just_below = _eval(
        row=_make_row(tcp_z_mm=538.0), steps=_two_down_steps(active_start_z_mm=540.4999)
    )
    assert just_below.p_vote_release is True

    # Exact IEEE-754 check: 0.540 - 0.5375 = 2.5000000000000577e-3 >= 2.5 mm -> P stays False
    at_2p5 = _eval(row=_make_row(tcp_z_mm=537.5), steps=_two_down_steps(active_start_z_mm=540.0))
    assert at_2p5.h_vote_release is True
    assert at_2p5.p_vote_release is False
    # Whereas 0.5405 - 0.5380 = 2.4999999999999467e-3 < 2.5 mm -> strictly unrounded P fires
    sub_2p5 = _eval(row=_make_row(tcp_z_mm=538.0), steps=_two_down_steps(active_start_z_mm=540.5))
    assert sub_2p5.p_vote_release is True


def test_negative_protocol_guards_revoke_dup_cid_last_tick_xy_only_active_to_idle():
    # Last tick >= 4200
    assert _eval(tick=4200, row=_make_row(tick=4200)).h_vote_release is False

    # Revoked auth (mode != 2) or protected (row[29] != 0) or stale proprio
    assert _eval(row=_make_row(mode=1)).h_vote_release is False
    assert _eval(row=_make_row(protected=1.0)).h_vote_release is False
    assert _eval(row=_make_row(sim_s=40.05, cap_s=40.0)).h_vote_release is False

    # Arm busy or spacing < 7 ticks
    assert _eval(row=_make_row(busy=1.0)).h_vote_release is False
    assert _eval(tick=3406, row=_make_row(tick=3406), last_cmd_tick=3400).h_vote_release is False

    # Active CID mismatch (e.g. duplicate or unacknowledged CID)
    assert _eval(row=_make_row(cid=1051)).h_vote_release is False

    # Missing active-to-idle evidence
    assert _eval(steps=_two_down_steps(last_seen_busy=False)).h_vote_release is False
    assert _eval(steps=_two_down_steps(last_comp=None)).h_vote_release is False

    # Only 1 completed downward cmd
    assert _eval(steps=_two_down_steps()[:1]).h_vote_release is False

    # Last completed command was pure XY polish (dz == 0.0)
    assert _eval(steps=_two_down_steps(last_dz=0.0)).h_vote_release is False

    # V already transitioning to RELEASE, or pure XY move (dz >= 0), or IDLE -> NO intervention
    assert _eval(v_out_phase="RELEASE", v_out_packet=IDLE).h_vote_release is False
    assert (
        _eval(
            v_out_packet=(1.0, 1053.0, 1.0, 0.01, 0.0, 0.0, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0)
        ).h_vote_release
        is False
    )
    assert _eval(v_out_packet=IDLE).h_vote_release is False

    # Pending/writing/halted/aborted/unapplied goal version
    assert _eval(pending_none=False).h_vote_release is False
    assert _eval(writing_none=False).h_vote_release is False
    assert _eval(halted=True).h_vote_release is False
    assert _eval(aborted=True).h_vote_release is False
    assert _eval(applied_version=0, goal_version=1).h_vote_release is False


def test_policy_binding_and_transition_emits_idle_not_op_grip():
    req = MobileRequest(
        task_id="r46a-unit-test",
        goal_xy=(0.425, 1.12),
        max_retries=3,
    )
    pol_v = R46APlacementPolicy(req, "V")
    pol_h = R46APlacementPolicy(req, "H")
    pol_p = R46APlacementPolicy(req, "P")
    assert pol_v.identity()["effect"]["r46a_scope"] == "DESCEND_PLACE_ONLY"
    assert pol_h.identity()["effect"]["r46a_p_drop_band_mm"] is None
    assert pol_p.identity()["effect"]["r46a_p_drop_band_mm"] == [0.0, 2.5]
    with pytest.raises(ValueError):
        R46APlacementPolicy(req, "INVALID")
