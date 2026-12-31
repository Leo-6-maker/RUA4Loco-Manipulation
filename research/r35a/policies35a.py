"""Same-State Counterfactual Recovery Controller for SYS0-R35-A.

Reproduces R34's frozen B1 & H1 controllers 100% identically up to the pre-registered Table-B
VERIFY_TERMINAL D3 time-veto decision point, then applies AT MOST ONE counterfactual intervention:
  - orig_B1: Unchanged historical B1 (anchor reference).
  - orig_H1: Unchanged historical H1 (anchor reference, 120-step HOLD).
  - HOLD:    Identical H1 refusal action (OP_RELEASE), extended plant observation through 44.0 s.
  - ARM:     Lifts ONLY this single D3 time-veto and chooses arm-only initial route (REGRASP_B_OPEN)
             after re-verifying physical eligibility (|dy_b| <= 0.165 m, dx_b in [0.360, 0.460] m,
             |dyaw| <= 0.35 rad, recovery_attempts < max_recoveries). Retains exact H1 downstream logic!
  - BASE:    Lifts ONLY this single D3 time-veto and chooses G1 base-reposition initial route
             (dock_b -> WALK_EXEC -> REGRASP_B_OPEN). Retains exact H1 downstream logic!

During the 42.0..44.0 s protective observation tail (tick > freeze_task_tick when freeze_task_tick > 0),
the controller stops issuing new task motions/claims and outputs strictly NOOP (protective stabilization only).
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import numpy as np
from common35a import (
    DeployableObsFilter35A,
    cancel_pkt,
    compute_ref_step,
    cube_pose_features,
    grip_pkt,
    move_pkt,
    noop_pkt,
    release_pkt,
    unpack_feed,
    walk_pkt,
    wrap_angle,
)

# Exact frozen R34 physical constants (ZERO tuning!)
GRIP_OPEN = 0.044
GRIP_CLOSE = 0.000
PREGRASP_Z = 0.610
LIFT_Z = 0.625
PLACE_Z = 0.530
X_TRANSIT = -0.075
BASE_DOCK_OFFSET = 0.415

B_SAFE_DY = 0.095
B_SAFE_DX = (0.375, 0.445)
H_ARM_BORDER_DY = 0.165
H_ARM_BORDER_DX = (0.360, 0.460)

T_RECOVER_TABLE_A_G0 = 24.0
T_RECOVER_TABLE_A_G1 = 21.0
T_RECOVER_TABLE_B_BASE_G0 = 17.5
T_RECOVER_TABLE_B_BASE_G1 = 15.5
T_RECOVER_TABLE_B_ARM_G0 = 12.5
T_RECOVER_TABLE_B_ARM_G1 = 10.8


def _damped_ref_step(
    ee_obs: np.ndarray,
    target_xyz: np.ndarray,
    base_yaw: float,
    skill: str,
    max_ref_norm: float = 0.14,
) -> tuple[np.ndarray, float]:
    if skill == "G0":
        return compute_ref_step(ee_obs, target_xyz, max_ref_norm=max_ref_norm)
    err_w = target_xyz - ee_obs
    c, s = math.cos(base_yaw), math.sin(base_yaw)
    ex_b = c * err_w[0] + s * err_w[1]
    ey_b = -s * err_w[0] + c * err_w[1]
    gx = 2.80 if ex_b >= 0.0 else 1.80
    gy = 2.65
    gz = 1.45
    rx_b = ex_b * gx
    ry_b = ey_b * gy
    rz = err_w[2] * gz
    ref_w = np.array([c * rx_b - s * ry_b, s * rx_b + c * ry_b, rz], dtype=np.float64)
    norm = float(np.linalg.norm(ref_w))
    if norm > max_ref_norm:
        ref_w = ref_w * (max_ref_norm / norm)
        norm = max_ref_norm
    dur = float(np.clip(norm / 0.11, 0.45, 2.5))
    return ref_w, dur


def _body_rel_xy(
    base_pos: np.ndarray, base_yaw: float, target_xy: np.ndarray
) -> tuple[float, float]:
    dx = float(target_xy[0] - base_pos[0])
    dy = float(target_xy[1] - base_pos[1])
    c, s = math.cos(base_yaw), math.sin(base_yaw)
    return (c * dx + s * dy, -s * dx + c * dy)


class CounterfactualR35AController:
    """R35-A same-state counterfactual recovery controller preserving exact R34 B1/H1 dynamics."""

    def __init__(self, public_cfg: dict[str, Any], token: int) -> None:
        self.arm = str(public_cfg["arm"])  # "B1" or "H1"
        self.branch = str(public_cfg["branch"])  # orig_B1, orig_H1, HOLD, ARM, BASE
        assert self.arm in ("B1", "H1")
        assert self.branch in ("orig_B1", "orig_H1", "HOLD", "ARM", "BASE")
        self.decision = "B" if self.arm == "B1" else "H"
        self.skill = "G1"
        self.token = token
        self.duration_ticks = int(public_cfg.get("duration_ticks", 4200))
        self.expected_fork_tick = int(public_cfg.get("expected_fork_tick", -1))
        self.freeze_task_tick = int(public_cfg.get("freeze_task_tick", 0))

        self.layout = str(public_cfg.get("layout", "two_station_parallel"))
        self.station_b_yaw = float(public_cfg.get("station_b_yaw", 0.0))
        self.slot_b_xy = np.array(public_cfg["slot_b_xy"], dtype=np.float64)
        self.active_slot_b_xy = self.slot_b_xy.copy()
        self.slot_shift_tick = int(public_cfg.get("slot_shift_tick", -1))
        self.slot_shift_xy = (
            np.array(public_cfg["slot_shift_xy"], dtype=np.float64)
            if public_cfg.get("slot_shift_xy") is not None
            else None
        )
        self.slot_shifted = False

        self.table_a_bounds = (0.37, 0.77, -0.38, 0.24)
        if self.layout == "l_station_90deg":
            self.table_b_bounds = (-0.46, 0.16, 0.62, 1.02)
        else:
            self.table_b_bounds = (0.37, 0.77, 0.66, 1.28)

        self.phase = "INIT_CHECK_A"
        self.phase_enter_tick = 0
        self.phase_cmd_sent = False
        self.sub_iters = 0
        self.cid = 1000
        self.last_cmd_tick = -100

        self.grasp_xy = np.array([0.435, 0.000], dtype=np.float64)
        self.grasp_z = 0.530
        self.place_xy = self.slot_b_xy.copy()

        self.walk_wps: list[tuple[np.ndarray, float]] = []
        self.walk_wp_idx = 0
        self.walk_dest_phase = "OPEN_GRIP"
        self.walk_is_carry = False
        self.walk_cancel_sent = False
        self.carry_lost_ticks = 0
        self.stale_wait_ticks = 0

        self.claimed_success = False
        self.aborted = False
        self.abort_reason = ""
        self.done_tick = -1
        self.safety_stopped = False
        self.cancel_count = 0
        self.base_reposition_count = 0
        self.inhand_polish_count = 0
        self.recovery_actions = 0
        self.recovery_attempts = 0
        self.max_recoveries = 3
        self.trace: list[tuple[int, str]] = [(0, self.phase)]
        self.decisions: list[dict[str, Any]] = []

        # R35-A single-intervention counterfactual audit fields
        self._obs_filter: DeployableObsFilter35A | None = None
        self.intervention_used = False
        self.fork_tick_actual: int | None = None
        self.fork_record: dict[str, Any] | None = None
        self.fork_checkpoint_agent: dict[str, Any] | None = None

    def attach_obs_filter(self, obs_filter: DeployableObsFilter35A | None) -> None:
        self._obs_filter = obs_filter

    def _capture_agent_checkpoint(self, f: dict[str, Any]) -> dict[str, Any]:
        """Pure read-only digest of controller FSM + perception filter state right before fork decision."""
        fsm_state = {
            "tick": f["tick"],
            "phase": self.phase,
            "phase_enter_tick": self.phase_enter_tick,
            "phase_cmd_sent": self.phase_cmd_sent,
            "sub_iters": self.sub_iters,
            "cid": self.cid,
            "last_cmd_tick": self.last_cmd_tick,
            "grasp_xy": self.grasp_xy.tolist(),
            "grasp_z": self.grasp_z,
            "place_xy": self.place_xy.tolist(),
            "active_slot_b_xy": self.active_slot_b_xy.tolist(),
            "slot_shifted": self.slot_shifted,
            "recovery_attempts": self.recovery_attempts,
            "recovery_actions": self.recovery_actions,
            "base_reposition_count": self.base_reposition_count,
            "inhand_polish_count": self.inhand_polish_count,
            "cancel_count": self.cancel_count,
            "carry_lost_ticks": self.carry_lost_ticks,
            "stale_wait_ticks": self.stale_wait_ticks,
            "trace": self.trace,
            "obs_obj_pos": f["obj_pos"].tolist(),
            "obs_base_pos": f["base_pos"].tolist(),
            "obs_base_yaw": float(f["base_yaw"]),
            "obs_epoch": int(f["epoch"]),
            "obs_pad_contacts": int(f["pad_contacts"]),
            "obs_obj_support": int(f["obj_support"]),
        }
        obs_digest = self._obs_filter.state_digest() if self._obs_filter is not None else None
        full_blob = {"fsm_state": fsm_state, "obs_filter": obs_digest}
        sha = hashlib.sha256(json.dumps(full_blob, sort_keys=True).encode("utf-8")).hexdigest()
        return {
            "tick": f["tick"],
            "fsm_sha256": hashlib.sha256(
                json.dumps(fsm_state, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "obs_filter": obs_digest,
            "agent_all_sha256": sha,
            "fsm_snapshot": fsm_state,
        }

    def _go(self, new_phase: str, tick: int) -> None:
        if new_phase != self.phase:
            self.phase = new_phase
            self.phase_enter_tick = tick
            self.phase_cmd_sent = False
            self.sub_iters = 0
            self.walk_cancel_sent = False
            self.trace.append((tick, new_phase))

    def _decide(self, tick: int, point: str, choice: str, **meta: Any) -> None:
        self.decisions.append(
            {"tick": tick, "point": point, "policy": self.branch, "choice": choice, **meta}
        )

    def _dock_for_target(self, target_xy: np.ndarray, station_yaw: float) -> np.ndarray:
        nx, ny = math.cos(station_yaw), math.sin(station_yaw)
        dock = np.array(
            [
                float(target_xy[0]) - BASE_DOCK_OFFSET * nx,
                float(target_xy[1]) - BASE_DOCK_OFFSET * ny,
            ],
            dtype=np.float64,
        )
        if abs(station_yaw) < 0.2:
            dock[0] = min(dock[0], 0.010)
        elif abs(wrap_angle(station_yaw - math.pi / 2.0)) < 0.2:
            dock[1] = min(dock[1], 0.260)
        return dock

    def _build_waypoints(
        self, base_pos: np.ndarray, base_yaw: float, dest_xy: np.ndarray, dest_yaw: float
    ) -> list[tuple[np.ndarray, float]]:
        cur = base_pos[:2].copy()
        dyaw = abs(wrap_angle(dest_yaw - base_yaw))
        if self.layout == "l_station_90deg" and dyaw > 0.35:
            pivot = np.array([float(dest_xy[0]), 0.050], dtype=np.float64)
            return [
                (np.array([-0.120, float(cur[1])], dtype=np.float64), base_yaw),
                (pivot, base_yaw),
                (pivot, dest_yaw),
                (dest_xy.copy(), dest_yaw),
            ]
        dist_y = abs(float(dest_xy[1] - cur[1]))
        if abs(dest_yaw) < 0.2 and (dist_y > 0.08 or cur[0] > 0.03):
            return [
                (np.array([X_TRANSIT, float(cur[1])], dtype=np.float64), dest_yaw),
                (np.array([X_TRANSIT, float(dest_xy[1])], dtype=np.float64), dest_yaw),
                (dest_xy.copy(), dest_yaw),
            ]
        return [(dest_xy.copy(), dest_yaw)]

    def _start_walk(
        self,
        f: dict[str, Any],
        dest_xy: np.ndarray,
        dest_yaw: float,
        next_phase: str,
        is_carry: bool,
        tag: str,
    ) -> None:
        self.walk_wps = self._build_waypoints(f["base_pos"], f["base_yaw"], dest_xy, dest_yaw)
        self.walk_wp_idx = 0
        self.walk_dest_phase = next_phase
        self.walk_is_carry = is_carry
        self.walk_cancel_sent = False
        self.carry_lost_ticks = 0
        self._decide(
            f["tick"],
            f"walk:{tag}",
            "execute_walk",
            dest=[round(float(dest_xy[0]), 4), round(float(dest_xy[1]), 4)],
            dest_yaw_deg=round(math.degrees(dest_yaw), 1),
            n_wps=len(self.walk_wps),
        )
        self._go("WALK_EXEC", f["tick"])

    def _on_table(
        self, obj: np.ndarray, support: int, mask: int, bounds: tuple[float, float, float, float]
    ) -> bool:
        x0, x1, y0, y1 = bounds
        return bool(
            (support & mask) != 0
            and x0 <= obj[0] <= x1
            and y0 <= obj[1] <= y1
            and 0.49 <= obj[2] <= 0.56
        )

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        f = unpack_feed(row)
        self.safety_stopped = True
        self.claimed_success = False
        self.done_tick = f["tick"]
        self.trace.append((f["tick"], "SAFETY_STOP"))

    def _abort_hold(self, tick: int, epoch: int, reason: str, **meta: Any) -> tuple[float, ...]:
        self.aborted = True
        self.abort_reason = reason
        self.claimed_success = False
        self.done_tick = tick
        self._decide(tick, "refusal", "abort_hold", reason=reason, **meta)
        self._go("ABORTED", tick)
        self.cid += 1
        return release_pkt(self.cid, epoch, self.token)

    def _move_toward(
        self,
        f: dict[str, Any],
        target: np.ndarray,
        tol: float,
        max_iters: int = 6,
        max_ref: float = 0.14,
    ) -> tuple[bool, tuple[float, ...]]:
        err = float(np.linalg.norm(f["ee"] - target))
        if not f["arm_busy"] and (f["tick"] - self.last_cmd_tick) >= 7:
            if err <= tol or self.sub_iters >= max_iters:
                return True, noop_pkt(self.token)
            ref, dur = _damped_ref_step(
                f["ee"], target, f["base_yaw"], self.skill, max_ref_norm=max_ref
            )
            self.cid += 1
            self.last_cmd_tick = f["tick"]
            self.sub_iters += 1
            return False, move_pkt(self.cid, f["epoch"], ref, dur, self.token)
        return False, noop_pkt(self.token)

    def _choose_grasp_z(self, f: dict[str, Any]) -> float:
        feat = cube_pose_features(f["obj_pos"], f["obj_quat_wxyz"])
        raw_z = float(f["obj_pos"][2]) + (0.009 if not feat["is_sideways"] else 0.011)
        return float(np.clip(raw_z, 0.530, 0.538))

    def _decide_base_vs_arm(
        self,
        f: dict[str, Any],
        target_xy: np.ndarray,
        station_yaw: float,
        stage: str,
        t_rem_s: float,
    ) -> bool:
        dx_b, dy_b = _body_rel_xy(f["base_pos"], f["base_yaw"], target_xy)
        ady = abs(dy_b)
        dyaw = abs(wrap_angle(station_yaw - f["base_yaw"]))
        if dyaw > 0.35:
            self._decide(
                f["tick"],
                f"D1_{stage}",
                "base_reposition",
                reason="heading_mismatch",
                dy_m=round(ady, 4),
                dx_m=round(dx_b, 4),
                t_rem_s=round(t_rem_s, 2),
            )
            return True
        b_needs = ady > B_SAFE_DY or dx_b < B_SAFE_DX[0] or dx_b > B_SAFE_DX[1]
        if self.decision == "B":
            self._decide(
                f["tick"],
                f"D1_{stage}",
                "base_reposition" if b_needs else "arm_only",
                dy_m=round(ady, 4),
                dx_m=round(dx_b, 4),
                t_rem_s=round(t_rem_s, 2),
            )
            return b_needs
        if not b_needs:
            self._decide(
                f["tick"],
                f"D1_{stage}",
                "arm_only",
                reason="core_workspace",
                dy_m=round(ady, 4),
                dx_m=round(dx_b, 4),
                t_rem_s=round(t_rem_s, 2),
            )
            return False
        borderline_reachable = (
            ady <= H_ARM_BORDER_DY and H_ARM_BORDER_DX[0] <= dx_b <= H_ARM_BORDER_DX[1]
        )
        if borderline_reachable and (stage == "station_a" or t_rem_s < 22.0):
            self._decide(
                f["tick"],
                f"D1_{stage}",
                "arm_only",
                reason="borderline_time_saving",
                dy_m=round(ady, 4),
                dx_m=round(dx_b, 4),
                t_rem_s=round(t_rem_s, 2),
            )
            return False
        self._decide(
            f["tick"],
            f"D1_{stage}",
            "base_reposition",
            reason="beyond_arm_envelope",
            dy_m=round(ady, 4),
            dx_m=round(dx_b, 4),
            t_rem_s=round(t_rem_s, 2),
        )
        return True

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        t_rem_s = max(0.0, (self.duration_ticks - t) * 0.01)
        epoch = f["epoch"]
        obj = f["obj_pos"]
        obj_spd = float(np.linalg.norm(f["obj_vel"]))
        stale = float(f["sim_t"] - f["obs_t"]) > 0.025

        # Capture read-only agent checkpoint right at expected_fork_tick (if not already captured at D3!)
        if (
            self.expected_fork_tick >= 0
            and t == self.expected_fork_tick
            and self.fork_checkpoint_agent is None
        ):
            self.fork_checkpoint_agent = self._capture_agent_checkpoint(f)

        # Protective observation tail after 42.0 s deadline (counterfactual branches ONLY!)
        if self.freeze_task_tick > 0 and t > self.freeze_task_tick:
            return noop_pkt(self.token)

        if self.phase in ("ABORTED", "DONE"):
            return noop_pkt(self.token)

        if stale:
            self.stale_wait_ticks += 1
            if f["walk_busy"] and self.stale_wait_ticks == 1:
                self.cancel_count += 1
                self.cid += 1
                return cancel_pkt(self.cid, epoch, self.token)
            return noop_pkt(self.token)
        self.stale_wait_ticks = 0

        if self.phase == "INIT_CHECK_A":
            self.grasp_xy = obj[:2].copy()
            self.grasp_z = self._choose_grasp_z(f)
            if self._decide_base_vs_arm(f, self.grasp_xy, 0.0, "station_a", t_rem_s):
                self.base_reposition_count += 1
                self.recovery_actions += 1
                dest_a = self._dock_for_target(self.grasp_xy, 0.0)
                self._start_walk(
                    f, dest_a, 0.0, next_phase="OPEN_GRIP", is_carry=False, tag="reposition_a"
                )
                return noop_pkt(self.token)
            self._go("OPEN_GRIP", t)

        if self.phase == "WALK_EXEC":
            if self.walk_is_carry:
                if f["pad_contacts"] == 0 and obj[2] < 0.560:
                    self.carry_lost_ticks += 1
                else:
                    self.carry_lost_ticks = 0
                if self.carry_lost_ticks >= 6:
                    self.cancel_count += 1
                    self._go("RECOVER_WAIT_DROP", t)
                    if f["walk_busy"]:
                        self.cid += 1
                        return cancel_pkt(self.cid, epoch, self.token)
                    return noop_pkt(self.token)

            if self.walk_wp_idx >= len(self.walk_wps):
                if f["walk_busy"] and not self.walk_cancel_sent:
                    self.walk_cancel_sent = True
                    self.cancel_count += 1
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)
                if not f["walk_busy"] and f["loco_settled_steps"] >= 55:
                    self._go(self.walk_dest_phase, t)
                return noop_pkt(self.token)

            tgt_xy, tgt_yaw = self.walk_wps[self.walk_wp_idx]
            ex = float(tgt_xy[0] - f["base_pos"][0])
            ey = float(tgt_xy[1] - f["base_pos"][1])
            dist = math.hypot(ex, ey)
            eyaw = wrap_angle(tgt_yaw - f["base_yaw"])
            is_last = self.walk_wp_idx == len(self.walk_wps) - 1
            pos_tol = 0.032 if is_last else 0.055
            yaw_tol = 0.09 if is_last else 0.14
            if dist <= pos_tol and abs(eyaw) <= yaw_tol:
                self.walk_wp_idx += 1
                return noop_pkt(self.token)

            if (t - self.last_cmd_tick) >= 10:
                c, s = math.cos(f["base_yaw"]), math.sin(f["base_yaw"])
                vx_b = c * ex + s * ey
                vy_b = -s * ex + c * ey
                if abs(eyaw) > 0.28:
                    vx = float(np.clip(0.8 * vx_b, -0.10, 0.10))
                    vy = float(np.clip(0.8 * vy_b, -0.10, 0.10))
                    wyaw = float(np.clip(1.5 * eyaw, -0.50, 0.50))
                    if abs(wyaw) < 0.24:
                        wyaw = float(math.copysign(0.24, wyaw))
                else:
                    if dist > pos_tol:
                        spd = float(np.clip(1.6 * dist, 0.145, 0.26))
                        vx = float(np.clip(spd * (vx_b / dist), -0.24, 0.24))
                        vy = float(np.clip(spd * (vy_b / dist), -0.26, 0.26))
                    else:
                        vx, vy = 0.0, 0.0
                    wyaw = float(np.clip(1.5 * eyaw, -0.45, 0.45))
                    if abs(eyaw) > yaw_tol and abs(wyaw) < 0.24:
                        wyaw = float(math.copysign(0.24, wyaw))
                self.cid += 1
                self.last_cmd_tick = t
                return walk_pkt(self.cid, epoch, vx, vy, wyaw, 0.28, self.token)
            return noop_pkt(self.token)

        if self.phase == "OPEN_GRIP":
            if f["loco_settled_steps"] < 55:
                return noop_pkt(self.token)
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.grasp_xy = obj[:2].copy()
                self.grasp_z = self._choose_grasp_z(f)
                self.cid += 1
                return grip_pkt(self.cid, epoch, GRIP_OPEN, self.token)
            if f["grip_q"].mean() >= 0.040 or (t - self.phase_enter_tick) >= 35:
                self._go("PRE_GRASP", t)
            return noop_pkt(self.token)

        if self.phase == "PRE_GRASP":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_GRASP", t)
            return pkt

        if self.phase == "DESCEND_GRASP":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], self.grasp_z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.006, max_iters=6)
            if done:
                self._go("CLOSE_GRIP", t)
            return pkt

        if self.phase == "CLOSE_GRIP":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, epoch, GRIP_CLOSE, self.token)
            if (t - self.phase_enter_tick) >= 42:
                self._go("LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "LIFT":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.014, max_iters=5)
            if done:
                if f["pad_contacts"] == 0 or obj[2] < 0.560:
                    self._go("RECOVER_WAIT_DROP", t)
                    return noop_pkt(self.token)
                self.place_xy = self.active_slot_b_xy.copy()
                dock_b = self._dock_for_target(self.place_xy, self.station_b_yaw)
                self._start_walk(
                    f,
                    dock_b,
                    self.station_b_yaw,
                    next_phase="CHECK_ALIGN_B",
                    is_carry=True,
                    tag="carry_a_to_b",
                )
                return noop_pkt(self.token)
            return pkt

        if self.phase == "CHECK_ALIGN_B":
            if f["loco_settled_steps"] < 55:
                return noop_pkt(self.token)
            self.place_xy = self.active_slot_b_xy.copy()
            if f["pad_contacts"] == 0 or obj[2] < 0.555:
                self._go("RECOVER_WAIT_DROP", t)
                return noop_pkt(self.token)
            if self._decide_base_vs_arm(f, self.place_xy, self.station_b_yaw, "station_b", t_rem_s):
                self.base_reposition_count += 1
                self.recovery_actions += 1
                dock_b = self._dock_for_target(self.place_xy, self.station_b_yaw)
                self._start_walk(
                    f,
                    dock_b,
                    self.station_b_yaw,
                    next_phase="CHECK_ALIGN_B",
                    is_carry=True,
                    tag="reposition_b",
                )
                return noop_pkt(self.token)
            self._go("PRE_PLACE", t)

        if self.phase == "PRE_PLACE":
            tgt = np.array([self.place_xy[0], self.place_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_PLACE", t)
            return pkt

        if self.phase == "DESCEND_PLACE":
            obj_err_mm = float(np.linalg.norm(obj[:2] - self.place_xy) * 1000.0)
            ee_z_err_mm = abs(float(f["ee"][2]) - PLACE_Z) * 1000.0
            if self.decision == "H":
                if not f["arm_busy"] and (t - self.last_cmd_tick) >= 7:
                    if obj_err_mm <= 9.0 and ee_z_err_mm <= 6.5:
                        self._decide(
                            t,
                            "D2_pre_release",
                            "release_now",
                            obj_err_mm=round(obj_err_mm, 2),
                            t_rem_s=round(t_rem_s, 2),
                        )
                        self._go("RELEASE", t)
                        return noop_pkt(self.token)
                    if self.sub_iters >= 8:
                        self._decide(
                            t,
                            "D2_pre_release",
                            "release_max_iter",
                            obj_err_mm=round(obj_err_mm, 2),
                            t_rem_s=round(t_rem_s, 2),
                        )
                        self._go("RELEASE", t)
                        return noop_pkt(self.token)
                    if self.sub_iters >= 2 and obj_err_mm > 10.5:
                        self.inhand_polish_count += 1
                        self._decide(
                            t,
                            "D2_pre_release",
                            "inhand_polish",
                            obj_err_mm=round(obj_err_mm, 2),
                            t_rem_s=round(t_rem_s, 2),
                        )
                    dxy = self.place_xy - obj[:2]
                    tgt = np.array(
                        [f["ee"][0] + dxy[0], f["ee"][1] + dxy[1], PLACE_Z], dtype=np.float64
                    )
                    ref, dur = _damped_ref_step(
                        f["ee"], tgt, f["base_yaw"], self.skill, max_ref_norm=0.14
                    )
                    self.cid += 1
                    self.last_cmd_tick = t
                    self.sub_iters += 1
                    return move_pkt(self.cid, epoch, ref, dur, self.token)
                return noop_pkt(self.token)
            else:
                dxy = self.place_xy - obj[:2]
                tgt = np.array(
                    [f["ee"][0] + dxy[0], f["ee"][1] + dxy[1], PLACE_Z], dtype=np.float64
                )
                done, pkt = self._move_toward(f, tgt, tol=0.007, max_iters=5)
                if done:
                    self._decide(
                        t,
                        "D2_pre_release",
                        "release_standard",
                        obj_err_mm=round(obj_err_mm, 2),
                        t_rem_s=round(t_rem_s, 2),
                    )
                    self._go("RELEASE", t)
                return pkt

        if self.phase == "RELEASE":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, epoch, GRIP_OPEN, self.token)
            if (t - self.phase_enter_tick) >= 35:
                self._go("RETRACT", t)
            return noop_pkt(self.token)

        if self.phase == "RETRACT":
            nx, ny = math.cos(self.station_b_yaw), math.sin(self.station_b_yaw)
            tgt = np.array(
                [self.place_xy[0] - 0.045 * nx, self.place_xy[1] - 0.045 * ny, LIFT_Z],
                dtype=np.float64,
            )
            done, pkt = self._move_toward(f, tgt, tol=0.015, max_iters=4)
            if done:
                self._go("VERIFY_TERMINAL", t)
            return pkt

        # ---- PHASE 6: Shared Terminal Verification & SINGLE-INTERVENTION R35-A FORK POINT ----
        if self.phase == "VERIFY_TERMINAL":
            if (t - self.phase_enter_tick) < 35 or (
                obj_spd > 0.015 and (t - self.phase_enter_tick) < 85
            ):
                return noop_pkt(self.token)

            xy_err_mm = float(np.linalg.norm(obj[:2] - self.active_slot_b_xy) * 1000.0)
            placed_ok = (
                (f["obj_support"] & 4) != 0
                and f["pad_contacts"] == 0
                and xy_err_mm <= 15.0
                and obj_spd < 0.015
            )
            if placed_ok:
                self.claimed_success = True
                self.done_tick = t
                self._decide(t, "verify", "pass", xy_err_mm=round(xy_err_mm, 2))
                self._go("DONE", t)
                return noop_pkt(self.token)

            if (f["obj_support"] & 2) != 0 or obj[2] < 0.45:
                return self._abort_hold(
                    t, epoch, "unrecoverable_floor_drop", t_rem_s=round(t_rem_s, 2)
                )

            if self._on_table(obj, f["obj_support"], 4, self.table_b_bounds):
                dx_b, dy_b = _body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
                ady = abs(dy_b)
                dyaw = abs(wrap_angle(self.station_b_yaw - f["base_yaw"]))
                needs_base_for_rec = (
                    ady > H_ARM_BORDER_DY or dx_b < H_ARM_BORDER_DX[0] or dx_b > H_ARM_BORDER_DX[1]
                )
                t_need = (
                    T_RECOVER_TABLE_B_BASE_G1 if needs_base_for_rec else T_RECOVER_TABLE_B_ARM_G1
                )

                if self.decision == "H" and t_rem_s < t_need:
                    # RECORD exact pre-fork H1 state & natural D1 route BEFORE single intervention!
                    arm_eligible = bool(
                        ady <= H_ARM_BORDER_DY
                        and H_ARM_BORDER_DX[0] <= dx_b <= H_ARM_BORDER_DX[1]
                        and dyaw <= 0.35
                        and self.recovery_attempts < self.max_recoveries
                    )
                    base_eligible = bool(self.recovery_attempts < self.max_recoveries)
                    natural_route = (
                        "arm_only"
                        if (
                            arm_eligible
                            and (
                                ady <= B_SAFE_DY
                                and B_SAFE_DX[0] <= dx_b <= B_SAFE_DX[1]
                                or t_rem_s < 22.0
                            )
                        )
                        else "base_reposition"
                    )
                    if not self.intervention_used:
                        self.fork_tick_actual = t
                        if self.fork_checkpoint_agent is None:
                            self.fork_checkpoint_agent = self._capture_agent_checkpoint(f)
                        self.fork_record = {
                            "tick": t,
                            "t_rem_s": round(t_rem_s, 3),
                            "t_need_s": t_need,
                            "dx_b_m": round(dx_b, 5),
                            "dy_b_m": round(ady, 5),
                            "dyaw_rad": round(dyaw, 5),
                            "xy_err_mm": round(xy_err_mm, 3),
                            "recovery_attempts_before": self.recovery_attempts,
                            "max_recoveries": self.max_recoveries,
                            "arm_eligible": arm_eligible,
                            "base_eligible": base_eligible,
                            "h1_original_decision": "abort_hold:unrecoverable_time_infeasible_b",
                            "d1_natural_route_if_lifted": natural_route,
                            "branch": self.branch,
                        }

                        if self.branch in ("ARM", "BASE"):
                            self.intervention_used = True
                            if self.branch == "ARM":
                                if not arm_eligible:
                                    self._decide(
                                        t,
                                        "R35A_fork",
                                        "ineligible_arm_abort",
                                        dy_m=round(ady, 4),
                                        dx_m=round(dx_b, 4),
                                        dyaw_rad=round(dyaw, 4),
                                    )
                                    return self._abort_hold(
                                        t,
                                        epoch,
                                        "ineligible_arm_envelope",
                                        dy_m=round(ady, 4),
                                        dx_m=round(dx_b, 4),
                                    )
                                self.recovery_attempts += 1
                                self.recovery_actions += 1
                                self.grasp_xy = obj[:2].copy()
                                self.grasp_z = self._choose_grasp_z(f)
                                self.place_xy = self.active_slot_b_xy.copy()
                                self._decide(
                                    t,
                                    "R35A_fork",
                                    "counterfactual_ARM",
                                    t_rem_s=round(t_rem_s, 3),
                                    t_need=t_need,
                                    dy_m=round(ady, 4),
                                    dx_m=round(dx_b, 4),
                                    natural_route=natural_route,
                                )
                                self._go("REGRASP_B_OPEN", t)
                                return noop_pkt(self.token)

                            if self.branch == "BASE":
                                if not base_eligible:
                                    return self._abort_hold(
                                        t, epoch, "ineligible_base_attempts_exhausted"
                                    )
                                self.recovery_attempts += 1
                                self.recovery_actions += 1
                                self.base_reposition_count += 1
                                self.grasp_xy = obj[:2].copy()
                                self.grasp_z = self._choose_grasp_z(f)
                                self.place_xy = self.active_slot_b_xy.copy()
                                dock_b = self._dock_for_target(self.grasp_xy, self.station_b_yaw)
                                self._decide(
                                    t,
                                    "R35A_fork",
                                    "counterfactual_BASE",
                                    t_rem_s=round(t_rem_s, 3),
                                    t_need=t_need,
                                    dy_m=round(ady, 4),
                                    dx_m=round(dx_b, 4),
                                    dock_b=[round(float(dock_b[0]), 4), round(float(dock_b[1]), 4)],
                                    natural_route=natural_route,
                                )
                                self._start_walk(
                                    f,
                                    dock_b,
                                    self.station_b_yaw,
                                    next_phase="REGRASP_B_OPEN",
                                    is_carry=False,
                                    tag="reposition_nudge_b",
                                )
                                return noop_pkt(self.token)

                    # orig_H1, HOLD, or any SUBSEQUENT D3 trigger after the single intervention: original H1 abort!
                    return self._abort_hold(
                        t,
                        epoch,
                        "unrecoverable_time_infeasible_b",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=t_need,
                        xy_err_mm=round(xy_err_mm, 2),
                    )

                # Standard B1 (or H1 when t_rem >= t_need) recovery path
                if self.recovery_attempts < self.max_recoveries:
                    self.recovery_attempts += 1
                    self.recovery_actions += 1
                    self.grasp_xy = obj[:2].copy()
                    self.grasp_z = self._choose_grasp_z(f)
                    self.place_xy = self.active_slot_b_xy.copy()
                    self._decide(
                        t,
                        "D3_recover_b",
                        "attempt_regrasp_b",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=t_need,
                    )
                    if self._decide_base_vs_arm(
                        f, self.grasp_xy, self.station_b_yaw, "recover_b", t_rem_s
                    ):
                        self.base_reposition_count += 1
                        dock_b = self._dock_for_target(self.grasp_xy, self.station_b_yaw)
                        self._start_walk(
                            f,
                            dock_b,
                            self.station_b_yaw,
                            next_phase="REGRASP_B_OPEN",
                            is_carry=False,
                            tag="reposition_nudge_b",
                        )
                    else:
                        self._go("REGRASP_B_OPEN", t)
                    return noop_pkt(self.token)

            return self._abort_hold(
                t, epoch, "unrecoverable_verify_exhausted", t_rem_s=round(t_rem_s, 2)
            )

        if self.phase == "REGRASP_B_OPEN":
            if f["loco_settled_steps"] < 55:
                return noop_pkt(self.token)
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.grasp_xy = obj[:2].copy()
                self.grasp_z = self._choose_grasp_z(f)
                self.cid += 1
                return grip_pkt(self.cid, epoch, GRIP_OPEN, self.token)
            if f["grip_q"].mean() >= 0.040 or (t - self.phase_enter_tick) >= 35:
                self._go("REGRASP_B_PRE", t)
            return noop_pkt(self.token)

        if self.phase == "REGRASP_B_PRE":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("REGRASP_B_DESCEND", t)
            return pkt

        if self.phase == "REGRASP_B_DESCEND":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], self.grasp_z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.006, max_iters=6)
            if done:
                self._go("REGRASP_B_CLOSE", t)
            return pkt

        if self.phase == "REGRASP_B_CLOSE":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, epoch, GRIP_CLOSE, self.token)
            if (t - self.phase_enter_tick) >= 42:
                self._go("REGRASP_B_LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "REGRASP_B_LIFT":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.014, max_iters=5)
            if done:
                self._go("CHECK_ALIGN_B", t)
            return pkt

        if self.phase == "RECOVER_WAIT_DROP":
            if f["walk_busy"]:
                return noop_pkt(self.token)
            if (t - self.phase_enter_tick) < 85 or (
                (obj_spd > 0.012 or f["obj_support"] == 0) and (t - self.phase_enter_tick) < 150
            ):
                return noop_pkt(self.token)
            if (f["obj_support"] & 2) != 0 or obj[2] < 0.45:
                return self._abort_hold(
                    t, epoch, "unrecoverable_midgap_floor_drop", t_rem_s=round(t_rem_s, 2)
                )
            if self._on_table(obj, f["obj_support"], 1, self.table_a_bounds):
                t_need = T_RECOVER_TABLE_A_G1
                if self.decision == "H" and t_rem_s < t_need:
                    return self._abort_hold(
                        t,
                        epoch,
                        "unrecoverable_time_infeasible_a",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=t_need,
                    )
                if self.recovery_attempts < self.max_recoveries:
                    self.recovery_attempts += 1
                    self.recovery_actions += 1
                    self.grasp_xy = obj[:2].copy()
                    self.grasp_z = self._choose_grasp_z(f)
                    self._decide(
                        t,
                        "D3_recover_a",
                        "return_and_regrasp_a",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=t_need,
                    )
                    dest_a = self._dock_for_target(self.grasp_xy, 0.0)
                    if float(np.linalg.norm(f["base_pos"][:2] - dest_a)) > 0.035:
                        self.base_reposition_count += 1
                        self._start_walk(
                            f,
                            dest_a,
                            0.0,
                            next_phase="OPEN_GRIP",
                            is_carry=False,
                            tag="return_to_table_a",
                        )
                    else:
                        self._go("OPEN_GRIP", t)
                    return noop_pkt(self.token)
            return self._abort_hold(
                t, epoch, "unrecoverable_drop_off_table", t_rem_s=round(t_rem_s, 2)
            )

        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return {
            "arm": self.arm,
            "branch": self.branch,
            "decision": self.decision,
            "skill": self.skill,
            "final_phase": self.phase,
            "claimed_success": self.claimed_success,
            "aborted": self.aborted,
            "abort_reason": self.abort_reason,
            "done_tick": self.done_tick,
            "safety_stopped": self.safety_stopped,
            "cancel_count": self.cancel_count,
            "base_reposition_count": self.base_reposition_count,
            "inhand_polish_count": self.inhand_polish_count,
            "recovery_actions": self.recovery_actions,
            "recovery_attempts": self.recovery_attempts,
            "intervention_used": self.intervention_used,
            "fork_tick_actual": self.fork_tick_actual,
            "fork_record": self.fork_record,
            "agent_checkpoint_sha256": None
            if self.fork_checkpoint_agent is None
            else self.fork_checkpoint_agent["agent_all_sha256"],
            "trace": self.trace,
            "decisions": self.decisions,
        }
