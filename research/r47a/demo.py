"""Synthetic single-mission two-node R47-A walkthrough for immediate Codex integration.

Demonstrates (100% CPU, evidence_kind="synthetic", ZERO simulator/plant launches):
  1. Node A (LIFT -> carry_a_to_b): `offer()` emits Menu(CARRY, PREPARE); shows `V` vs `A` vs `AC`,
     executes bounded `PREPARE` OP_MOVE_ARM, verifies the next visible state, and enters `WALK_EXEC`.
  2. Environmental goal update (goal_version 1 -> 2): stale ticket from v1 is rejected by
     `Selection.resolve()` and safely falls back to V baseline.
  3. Node B (Table B disturbance in VERIFY_TERMINAL): `offer()` emits Menu(ARM, DOCK), executes
     chosen `DOCK` (`WALK_EXEC -> REGRASP_B_OPEN`) and displays the next visible state.

Run:
    uv run --locked python -m research.r47a.demo
"""

from __future__ import annotations

import json
from typing import Any

from research.r36b.vision import VisionStream
from research.r47_contract import Estimate, Menu, Route, Selection
from rua.harness.mobile import MobileRequest

from .adapter import make_policy


def make_synth_row(
    tick: int,
    *,
    base_xy: tuple[float, float],
    base_yaw: float = 0.0,
    ee_xyz: tuple[float, float, float],
    obj_xyz: tuple[float, float, float],
    pad_proxy: int,
    support_proxy: int,
    grip_force: float,
    jaw_half: float,
    arm_busy: float = 0.0,
    cid: int = 1000,
    epoch: int = 1,
    settled: float = 60.0,
) -> tuple[float, ...]:
    r = [0.0] * 52
    r[0] = float(tick)
    r[1] = tick * 0.01
    r[2] = tick * 0.01
    r[3] = float((tick + 1) * 10_000_000)
    r[4] = 2.0  # authorized mode=2
    r[5] = float(epoch)
    r[6] = float(cid)
    r[7] = float(arm_busy)
    r[8], r[9], r[10] = ee_xyz
    r[14] = 1.0  # identity TCP quat xyzw = (0, 0, 0, 1)
    r[15], r[16], r[17] = base_xy[0], base_xy[1], 0.328
    r[24], r[25] = jaw_half, jaw_half
    r[28] = 15.0  # 4-foot stance
    r[29] = 0.0  # not protected
    r[30], r[31], r[32] = obj_xyz
    r[36] = float(pad_proxy)
    r[37] = float(support_proxy)
    r[42] = float(base_yaw)
    r[44] = float(grip_force)
    r[45] = float(settled)
    r[47] = 1.0
    r[48] = 1.0  # identity obj quat w=1
    return tuple(r)


def _feed_one(
    pol: Any, sensor: VisionStream, row: tuple[float, ...], goal_xy: tuple[float, float], ver: int
):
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
    return vf, prop


def run_synthetic_mission() -> dict[str, Any]:
    """Run one bound MobileRequest through Node A -> goal update -> Node B on CPU."""
    goal_v1 = (0.425, 0.910)
    goal_v2 = (0.425, 1.030)
    req = MobileRequest(task_id="r47a_synth_mission_01", goal_xy=goal_v1, max_retries=3)

    seen_menus: list[Menu] = []

    def demo_selector(menu: Menu) -> Selection:
        seen_menus.append(menu)
        if menu.baseline is Route.CARRY and menu.alternative is Route.PREPARE:
            est = (
                Estimate(Route.CARRY, 0.62, 27.5, 4),
                Estimate(Route.PREPARE, 0.78, 28.4, 4),
            )
            return Selection(menu, Route.PREPARE, est, "synthetic_prefer_prepare")
        if menu.baseline is Route.ARM and menu.alternative is Route.DOCK:
            est = (
                Estimate(Route.ARM, 0.45, 11.2, 4),
                Estimate(Route.DOCK, 0.74, 12.1, 4),
            )
            return Selection(menu, Route.DOCK, est, "synthetic_prefer_coupled_dock")
        est = tuple(
            Estimate(r, 0.5, 10.0, 2) for r in (menu.baseline, menu.alternative) if r is not None
        )
        return Selection(menu, menu.baseline, est, "synthetic_keep_baseline")

    pol_v = make_policy(req, mode="V")
    pol_ac = make_policy(req, mode="AC", selector=demo_selector)

    # Align both policies cleanly at the end of LIFT on Station A (tick 880)
    for pol in (pol_v, pol_ac):
        pol._model.grasp_xy[:] = [0.435, -0.070]
        pol._model._go("LIFT", 850)
        pol._model.sub_iters = 1
        pol._model.last_cmd_tick = 860
        pol._last = (879, 8.79, 1)

    sensor_v = VisionStream(101)
    sensor_ac = VisionStream(101)

    # Prime VisionStream with 3 ticks so vision_tick = tick - 3 is strictly valid
    for tk in (877, 878, 879):
        row = make_synth_row(
            tk,
            base_xy=(-0.015, -0.070),
            ee_xyz=(0.435, -0.070, 0.625),
            obj_xyz=(0.435, -0.070, 0.605),
            pad_proxy=3,
            support_proxy=0,
            grip_force=12.0,
            jaw_half=0.017,
        )
        arr = int(row[3])
        sensor_v.push(row, arr, arr)
        sensor_ac.push(row, arr, arr)

    # --- NODE A (tick 880): LIFT -> carry_a_to_b ---
    row_a = make_synth_row(
        880,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.435, -0.070, 0.625),
        obj_xyz=(0.435, -0.070, 0.605),
        pad_proxy=3,
        support_proxy=0,
        grip_force=12.0,
        jaw_half=0.017,
    )
    _, prop_v_a = _feed_one(pol_v, sensor_v, row_a, goal_v1, 1)
    pol_v.commit(prop_v_a)

    vf_ac_a, prop_ac_a = _feed_one(pol_ac, sensor_ac, row_a, goal_v1, 1)
    pol_ac.commit(prop_ac_a)
    pol_ac.sent(
        prop_ac_a,
        {
            "latest_tick": 880,
            "send_ns": vf_ac_a.arrival_ns + 100_000,
            "end_ns": vf_ac_a.arrival_ns + 200_000,
        },
    )

    # Intermediate busy tick 885 confirming plant acceptance and busy->idle transition
    row_a_busy = make_synth_row(
        885,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.395, -0.070, 0.625),
        obj_xyz=(0.395, -0.070, 0.605),
        pad_proxy=3,
        support_proxy=0,
        grip_force=11.8,
        jaw_half=0.017,
        arm_busy=1.0,
        cid=int(prop_ac_a.cid or 1001),
    )
    _, prop_ac_a_busy = _feed_one(pol_ac, sensor_ac, row_a_busy, goal_v1, 1)
    pol_ac.commit(prop_ac_a_busy)

    # Next visible state after PREPARE retraction succeeds (tick 895, TCP retracted to x_body=0.365 m)
    row_a_next = make_synth_row(
        895,
        base_xy=(-0.015, -0.070),
        ee_xyz=(0.350, -0.070, 0.625),
        obj_xyz=(0.350, -0.070, 0.605),
        pad_proxy=3,
        support_proxy=0,
        grip_force=11.5,
        jaw_half=0.017,
        cid=int(prop_ac_a.cid or 1001),
    )
    _, prop_ac_a_done = _feed_one(pol_ac, sensor_ac, row_a_next, goal_v1, 1)
    pol_ac.commit(prop_ac_a_done)

    # --- Environmental goal update v1 -> v2 & B-table disturbance (tick 2870) ---
    pol_ac._model._go("VERIFY_TERMINAL", 2820)
    pol_ac._model.last_cmd_tick = 2810
    pol_ac._last = (2869, 28.69, 1)
    pol_ac._goal = goal_v2
    pol_ac._version = 2
    pol_ac._applied = 2
    pol_ac._model.active_slot_b_xy[:] = list(goal_v2)
    pol_ac._model.slot_shift_xy = pol_ac._model.active_slot_b_xy.copy()
    pol_ac._model.slot_shift_tick = 2000
    pol_ac._model.slot_shifted = True
    pol_ac._model.place_xy[:] = list(goal_v2)

    # Cube nudged to y=0.88 (body dy=-0.03 -> ARM reachable; goal_v2 y=1.03 -> coupled dock at y=0.955!)
    for tk in (2867, 2868, 2869):
        rb = make_synth_row(
            tk,
            base_xy=(-0.010, 0.910),
            ee_xyz=(0.420, 0.910, 0.610),
            obj_xyz=(0.425, 0.880, 0.522),
            pad_proxy=0,
            support_proxy=4,
            grip_force=0.0,
            jaw_half=0.044,
        )
        arr = int(rb[3])
        sensor_ac.push(rb, arr, arr)

    row_b = make_synth_row(
        2870,
        base_xy=(-0.010, 0.910),
        ee_xyz=(0.420, 0.910, 0.610),
        obj_xyz=(0.425, 0.880, 0.522),
        pad_proxy=0,
        support_proxy=4,
        grip_force=0.0,
        jaw_half=0.044,
    )
    _, prop_ac_b = _feed_one(pol_ac, sensor_ac, row_b, goal_v2, 2)
    pol_ac.commit(prop_ac_b)

    # Next visible tick after Node B selects DOCK -> emits OP_WALK toward coupled dock (y=0.955)
    row_b_next = make_synth_row(
        2871,
        base_xy=(-0.010, 0.910),
        ee_xyz=(0.420, 0.910, 0.610),
        obj_xyz=(0.425, 0.880, 0.522),
        pad_proxy=0,
        support_proxy=4,
        grip_force=0.0,
        jaw_half=0.044,
    )
    _, prop_ac_b_walk = _feed_one(pol_ac, sensor_ac, row_b_next, goal_v2, 2)
    pol_ac.commit(prop_ac_b_walk)

    return {
        "evidence_kind": "synthetic",
        "task_id": req.task_id,
        "goal_v1": list(goal_v1),
        "goal_v2": list(goal_v2),
        "menus_emitted": len(seen_menus),
        "node_a": {
            "menu_baseline": seen_menus[0].baseline.value,
            "menu_alternative": seen_menus[0].alternative.value
            if seen_menus[0].alternative
            else None,
            "v_phase": prop_v_a.phase,
            "v_op": int(prop_v_a.packet[0]),
            "ac_phase": prop_ac_a.phase,
            "ac_op": int(prop_ac_a.packet[0]),
            "ac_cid": prop_ac_a.cid,
            "ac_reason": prop_ac_a.reason,
            "ac_after_prepare_phase": prop_ac_a_done.phase,
            "ac_after_prepare_reason": prop_ac_a_done.reason,
        },
        "node_b": {
            "menu_baseline": seen_menus[1].baseline.value,
            "menu_alternative": seen_menus[1].alternative.value
            if seen_menus[1].alternative
            else None,
            "ac_phase": prop_ac_b.phase,
            "ac_reason": prop_ac_b.reason,
            "ac_next_op": int(prop_ac_b_walk.packet[0]),
            "ac_next_cid": prop_ac_b_walk.cid,
        },
        "r47_decisions": pol_ac.r47_decisions,
        "r47_effects": pol_ac.r47_effects,
    }


def main() -> int:
    print(json.dumps(run_synthetic_mission(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
