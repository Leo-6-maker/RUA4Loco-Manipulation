"""CPU unit tests for R47-A adapter, A1 carry posture prepare, A2 Table-B routes, and demo."""

from __future__ import annotations

from dataclasses import replace

import pytest

from research.r36b.vision import VisionStream
from research.r44.policy import R44Policy
from research.r47_contract import Estimate, Menu, Route, Selection
from research.r47a import adapter, demo, skills
from rua.harness.mobile import MobileRequest


def _prime_and_step(pol, sensor, row, goal_xy, ver, *, do_commit=True, do_sent=False):
    arr = int(row[3])
    vf = sensor.push(row, arr, arr)
    pol.ingest(vf, ver)
    prop = pol.propose(
        vf.row,
        goal_xy=goal_xy,
        goal_version=ver,
        vision_tick=vf.source_tick,
        vision_age_ms=vf.vision_age_ms,
    )
    if do_commit:
        pol.commit(prop)
        if do_sent and prop.cid is not None:
            pol.sent(
                prop,
                {
                    "latest_tick": prop.tick,
                    "send_ns": vf.arrival_ns + 100_000,
                    "end_ns": vf.arrival_ns + 200_000,
                },
            )
    return vf, prop


def _setup_at_lift(pol, tick: int = 880) -> VisionStream:
    pol._model.grasp_xy[:] = [0.435, -0.070]
    pol._model._go("LIFT", tick - 30)
    pol._model.sub_iters = 1
    pol._model.last_cmd_tick = tick - 20
    pol._last = (tick - 1, (tick - 1) * 0.01, 1)
    sensor = VisionStream(202)
    for tk in range(tick - 3, tick):
        r = demo.make_synth_row(
            tk,
            base_xy=(-0.015, -0.070),
            ee_xyz=(0.435, -0.070, 0.625),
            obj_xyz=(0.435, -0.070, 0.605),
            pad_proxy=3,
            support_proxy=0,
            grip_force=12.0,
            jaw_half=0.017,
        )
        sensor.push(r, int(r[3]), int(r[3]))
    return sensor


def test_mode_v_returns_exact_frozen_r44_v() -> None:
    req = MobileRequest(task_id="r47_test_v", goal_xy=(0.425, 0.970), max_retries=3)
    pol = adapter.make_policy(req, mode="V")
    assert type(pol) is R44Policy
    assert pol.arm_r44 == "V"
    with pytest.raises((ValueError, RuntimeError)):
        adapter.make_policy(req, mode="AC", selector=None)
    with pytest.raises((ValueError, RuntimeError)):
        adapter.make_policy(req, mode="D_FORCED")


def test_synthetic_two_node_mission_demo() -> None:
    out = demo.run_synthetic_mission()
    assert out["evidence_kind"] == "synthetic"
    assert out["menus_emitted"] == 2
    assert out["node_a"]["menu_baseline"] == "carry"
    assert out["node_a"]["menu_alternative"] == "prepare_then_carry"
    assert out["node_a"]["v_phase"] == "WALK_EXEC" and out["node_a"]["v_op"] == 0
    assert out["node_a"]["ac_op"] == 1 and out["node_a"]["ac_reason"] == "R47A_PREP_MOVE_INIT"
    assert out["node_a"]["ac_after_prepare_phase"] == "WALK_EXEC"
    assert out["node_b"]["menu_baseline"] == "arm_recovery"
    assert out["node_b"]["menu_alternative"] == "coupled_recovery"
    assert out["node_b"]["ac_phase"] == "WALK_EXEC"
    assert out["node_b"]["ac_next_op"] == 5  # genuine OP_WALK emitted!
    assert len(out["r47_decisions"]) == 2
    assert all(d["committed"] for d in out["r47_decisions"])
    fin = [e for e in out["r47_effects"] if e["kind"] == "prepare_finished"][0]
    assert fin["outcome"] == "reached" and fin["seen_active"] is True and fin["seen_busy"] is True


def test_stale_ticket_goal_version_change_and_withdraw_zero_pollution() -> None:
    goal_v1 = (0.425, 0.910)
    req = MobileRequest(task_id="r47_test_stale", goal_xy=goal_v1, max_retries=3)
    cached: list[Selection] = []

    def stale_selector(menu: Menu) -> Selection:
        # Deliberately return a Selection with wrong goal_version (stale ticket!)
        bad_menu = replace(menu, view=replace(menu.view, goal_version=2))
        est = (
            Estimate(Route.CARRY, 0.5, 25.0, 3),
            Estimate(Route.PREPARE, 0.8, 26.0, 3),
        )
        sel = Selection(bad_menu, Route.PREPARE, est, "stale_cached_v2")
        cached.append(sel)
        return sel

    pol = adapter.make_policy(req, mode="AC", selector=stale_selector)
    sensor = _setup_at_lift(pol, tick=880)
    row = demo.make_synth_row(
        880,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.435, -0.070, 0.625),
        obj_xyz=(0.435, -0.070, 0.605),
        pad_proxy=3,
        support_proxy=0,
        grip_force=12.0,
        jaw_half=0.017,
    )
    _, prop = _prime_and_step(pol, sensor, row, goal_v1, 1, do_commit=True)
    # Stale selection MUST be rejected and fall back strictly to frozen V baseline (`CARRY` -> WALK_EXEC)
    assert prop.phase == "WALK_EXEC"
    assert pol.r47_decisions[-1]["verdict"] == "fallback_stale_or_invalid_selection"
    assert pol.r47_decisions[-1]["chosen"] == "carry"

    # Now test in-flight withdraw on PREPARE: withdrawing BEFORE commit/write MUST leave zero pollution!
    pol_w = adapter.make_policy(req, mode="A")
    sensor_w = _setup_at_lift(pol_w, tick=880)
    _, prop_w = _prime_and_step(pol_w, sensor_w, row, goal_v1, 1, do_commit=False)
    assert prop_w.reason == "R47A_PREP_MOVE_INIT"
    pol_w.withdraw(prop_w, "goal_updated_before_write")
    assert pol_w._prep_active is False
    assert pol_w._a_node_committed is False
    assert any(e["kind"] == "staged_withdrawn" for e in pol_w.r47_effects)


def test_prepare_incomplete_cap_and_lost_hold_never_fake_reached() -> None:
    goal_v1 = (0.425, 0.910)
    req = MobileRequest(task_id="r47_test_prep_fail", goal_xy=goal_v1, max_retries=3)

    # Case 1: Lost hold after PREPARE move -> MUST enter RECOVER_WAIT_DROP, NEVER carry_a_to_b!
    pol1 = adapter.make_policy(req, mode="A")
    s1 = _setup_at_lift(pol1, tick=880)
    r0 = demo.make_synth_row(
        880,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.435, -0.070, 0.625),
        obj_xyz=(0.435, -0.070, 0.605),
        pad_proxy=3,
        support_proxy=0,
        grip_force=12.0,
        jaw_half=0.017,
    )
    _, p0 = _prime_and_step(pol1, s1, r0, goal_v1, 1, do_commit=True, do_sent=True)
    assert p0.reason == "R47A_PREP_MOVE_INIT"
    r_drop = demo.make_synth_row(
        895,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.380, -0.070, 0.625),
        obj_xyz=(0.435, -0.070, 0.522),
        pad_proxy=0,
        support_proxy=1,
        grip_force=0.0,
        jaw_half=0.002,
        cid=int(p0.cid),
    )
    _, p_drop = _prime_and_step(pol1, s1, r_drop, goal_v1, 1, do_commit=True)
    assert p_drop.phase == "RECOVER_WAIT_DROP"
    assert pol1.r47_effects[-1]["outcome"] == "lost_hold_during_prepare"

    # Case 2: Arm fails to actually retract after 2 G1 commands -> NEVER labeled reached!
    pol2 = adapter.make_policy(req, mode="A")
    s2 = _setup_at_lift(pol2, tick=880)
    _, q0 = _prime_and_step(pol2, s2, r0, goal_v1, 1, do_commit=True, do_sent=True)
    r_stuck1 = demo.make_synth_row(
        895,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.430, -0.070, 0.625),
        obj_xyz=(0.430, -0.070, 0.605),
        pad_proxy=3,
        support_proxy=0,
        grip_force=12.0,
        jaw_half=0.017,
        cid=int(q0.cid),
    )
    _, q1 = _prime_and_step(pol2, s2, r_stuck1, goal_v1, 1, do_commit=True, do_sent=True)
    assert q1.reason == "R47A_PREP_MOVE_STEP"
    r_stuck2 = demo.make_synth_row(
        910,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.428, -0.070, 0.625),
        obj_xyz=(0.428, -0.070, 0.605),
        pad_proxy=3,
        support_proxy=0,
        grip_force=12.0,
        jaw_half=0.017,
        cid=int(q1.cid),
    )
    _, q2 = _prime_and_step(pol2, s2, r_stuck2, goal_v1, 1, do_commit=True)
    assert q2.phase == "WALK_EXEC"
    assert pol2.r47_effects[-1]["outcome"] == "incomplete_iter_cap"


def test_node_b_reverse_dock_to_arm_and_out_of_support_serial_dock() -> None:
    goal_b = (0.425, 1.030)
    req = MobileRequest(task_id="r47_test_b_cases", goal_xy=goal_b, max_retries=3)

    # 1. Reverse case: t_rem > 22 s & borderline dy (130 mm > 95 mm B_SAFE_DY, <= 165 mm H_ARM_BORDER_DY):
    # V chooses coupled DOCK (baseline=DOCK), alternative=ARM! Selector picks ARM!
    def pick_arm(menu: Menu) -> Selection:
        assert menu.baseline is Route.DOCK and menu.alternative is Route.ARM
        est = (
            Estimate(Route.DOCK, 0.55, 12.0, 4),
            Estimate(Route.ARM, 0.72, 9.8, 4),
        )
        return Selection(menu, Route.ARM, est, "prefer_arm_reverse")

    pol = adapter.make_policy(req, mode="AC", selector=pick_arm)
    pol._model._go("VERIFY_TERMINAL", 1800)
    pol._model.last_cmd_tick = 1790
    pol._last = (1849, 18.49, 1)
    s = VisionStream(303)
    for tk in (1847, 1848, 1849):
        rb = demo.make_synth_row(
            tk,
            base_xy=(-0.010, 1.030),
            ee_xyz=(0.420, 1.030, 0.610),
            obj_xyz=(0.425, 0.900, 0.522),
            pad_proxy=0,
            support_proxy=4,
            grip_force=0.0,
            jaw_half=0.044,
        )
        s.push(rb, int(rb[3]), int(rb[3]))
    rb_now = demo.make_synth_row(
        1850,
        base_xy=(-0.010, 1.030),
        ee_xyz=(0.420, 1.030, 0.610),
        obj_xyz=(0.425, 0.900, 0.522),
        pad_proxy=0,
        support_proxy=4,
        grip_force=0.0,
        jaw_half=0.044,
    )
    _, pb = _prime_and_step(pol, s, rb_now, goal_b, 1, do_commit=True)
    assert pb.phase == "REGRASP_B_OPEN" and pb.reason == "R47A_B_ARM"
    assert pol.r47_decisions[-1]["baseline"] == "coupled_recovery"
    assert pol.r47_decisions[-1]["chosen"] == "arm_recovery"

    # 2. Out-of-support serial uncoupled dock (obj y=0.70, goal y=1.12 -> |dy_mid|=210 mm > 135 mm):
    # coupled_table_b_dock is None -> V does serial uncoupled dock -> offer() MUST return None!
    row_far = demo.make_synth_row(
        2000,
        base_xy=(-0.010, 1.120),
        ee_xyz=(0.420, 1.120, 0.610),
        obj_xyz=(0.425, 0.700, 0.522),
        pad_proxy=0,
        support_proxy=4,
        grip_force=0.0,
        jaw_half=0.044,
    )
    snap_serial = adapter.DecisionSnapshot(
        node="B",
        tick=2000,
        vision_tick=1997,
        goal_xy=(0.425, 1.120),
        goal_version=1,
        retries_left=3,
        station_b_yaw=0.0,
        row=row_far,
        before_phase="VERIFY_TERMINAL",
        v_after_phase="WALK_EXEC",
        v_packet_op=0,
        v_reason="H1",
        v_walk_dest_phase="REGRASP_B_OPEN",
        v_walk_is_carry=False,
        v_walk_tag="walk:reposition_nudge_b",
        v_recovery_delta=1,
        v_reposition_delta=1,
        source_branch="verify",
        shared_guards_ok=True,
        on_table_b=True,
        allow_rec_band=True,
        timely_dual_fresh=True,
        node_already_used=False,
        a_carry_already_started=True,
    )
    audit = adapter.evaluate_offer(snap_serial)
    assert audit.menu is None and audit.status == "out_of_support"
    assert audit.reason == "serial_uncoupled_dock"

    # 3. Non-parallel yaw (L-station 90 deg) MUST reject DOCK alternative cleanly!
    v_nonpar = skills.build_view(
        rb_now,
        vision_tick=1847,
        goal_xy=goal_b,
        goal_version=1,
        retries_left=3,
        station_yaw=1.5708,
    )
    assert v_nonpar is not None
    chk = skills.check_b_alternative_eligibility(
        baseline=Route.ARM,
        row=rb_now,
        view=v_nonpar,
        goal_xy=goal_b,
        station_b_yaw=1.5708,
        source_branch="verify",
        allow_rec_band=True,
        timely_dual_fresh=True,
    )
    assert chk.alternative is None and chk.reason == "unsupported_nonparallel_yaw"
