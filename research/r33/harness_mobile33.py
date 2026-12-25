"""Unified 10-arm Execution Harness for SYS0-R33 Two-Station Mobile Loco-Manipulation.

ALL 10 arms execute the EXACT same nominal closed-loop mobile loco-manipulation pipeline:
  Align@A (nominal already aligned) -> Open -> PreGrasp -> Descend -> Close -> Lift ->
  Carry-Trot (+0.90 m across 0.46 m gap) -> Stand-Settle -> PrePlace -> Descend -> Release -> Retract

Arms (4 baselines + full harness + 5 single-factor ablations):
  F:                Fire-and-forget (no verify, no cancel, no diag, no arm replan, no base reposition)
  V:                Verify-only (post-execution truth verification -> prevents false success, no recovery)
  K:                Kinematic/blind retry (fixed-coordinate retry on failure, no diagnosis/cancel/base)
  T:                Timed/periodic re-check (blind timed reclose/retry without semantic diagnosis/base)
  H_full:           Full Execution Harness (all 5 primitives ON)
  H_no_verify:      Ablation: enable_verification = False
  H_no_cancel:      Ablation: enable_active_cancel = False
  H_no_diag:        Ablation: enable_diagnosis = False
  H_no_replan:      Ablation: enable_arm_replan = False
  H_no_base_replan: Ablation: enable_base_reposition = False (NEW R33 base-vs-arm arbitration ablation!)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from common33 import (
    cancel_pkt,
    compute_ref_step,
    grip_pkt,
    move_pkt,
    noop_pkt,
    release_pkt,
    unpack_feed,
    walk_pkt,
)

GRIP_OPEN = 0.044
GRIP_CLOSE = 0.000
PREGRASP_Z = 0.610
GRASP_Z = 0.530
LIFT_Z = 0.625
PLACE_Z = 0.530
X_TRANSIT = -0.075
TABLE_A_X = (0.390, 0.750)
TABLE_A_Y = (-0.360, 0.220)
TABLE_B_X = (0.390, 0.750)
TABLE_B_Y = (0.680, 1.260)
BASE_DOCK_OFFSET_X = 0.415  # desired base_x = target_x - 0.410 (~+0.025 for x=0.435)
ARM_SAFE_DY = 0.095  # max safe lateral offset |target_y - base_y| for arm-only reach
ARM_SAFE_DX = (0.375, 0.445)  # safe forward offset target_x - base_x for arm-only reach


@dataclass(frozen=True)
class ArmConfig:
    arm: str
    use_verify: bool
    use_cancel: bool
    use_diag: bool
    use_arm_replan: bool
    use_base_reposition: bool
    blind_retry: bool = False
    timed_reclose: bool = False


ARM_CONFIGS: dict[str, ArmConfig] = {
    "F": ArmConfig("F", False, False, False, False, False),
    "V": ArmConfig("V", True, False, False, False, False),
    "K": ArmConfig("K", True, False, False, False, False, blind_retry=True),
    "T": ArmConfig("T", True, False, False, False, False, blind_retry=True, timed_reclose=True),
    "H_full": ArmConfig("H_full", True, True, True, True, True),
    "H_no_verify": ArmConfig("H_no_verify", False, True, True, True, True),
    "H_no_cancel": ArmConfig("H_no_cancel", True, False, True, True, True),
    "H_no_diag": ArmConfig("H_no_diag", True, True, False, True, True),
    "H_no_replan": ArmConfig("H_no_replan", True, True, True, False, True),
    "H_no_base_replan": ArmConfig("H_no_base_replan", True, True, True, True, False),
}


def _walk_vel_to(
    base_pos: np.ndarray,
    base_yaw: float,
    target_xy: np.ndarray,
    max_vx: float = 0.24,
    max_vy: float = 0.28,
    min_speed: float = 0.145,
) -> tuple[float, float, float]:
    dx = float(target_xy[0] - base_pos[0])
    dy = float(target_xy[1] - base_pos[1])
    cy, sy = float(np.cos(base_yaw)), float(np.sin(base_yaw))
    ex_b = cy * dx + sy * dy
    ey_b = -sy * dx + cy * dy
    dist = float(np.hypot(ex_b, ey_b))
    if dist > 1e-6:
        spd = float(np.clip(1.65 * dist, min_speed, max_vy))
        vx = float(np.clip(spd * (ex_b / dist), -max_vx, max_vx))
        vy = float(np.clip(spd * (ey_b / dist), -max_vy, max_vy))
    else:
        vx, vy = 0.0, 0.0
    wy = float(np.clip(-1.8 * base_yaw, -0.45, 0.45))
    if abs(base_yaw) > 0.06 and abs(wy) < 0.16:
        wy = float(np.copysign(0.16, wy))
    return vx, vy, wy


def _on_table_a(obj_pos: np.ndarray, obj_sup: int) -> bool:
    return (
        (obj_sup & 1) != 0
        and TABLE_A_X[0] + 0.008 <= obj_pos[0] <= TABLE_A_X[1] - 0.02
        and TABLE_A_Y[0] + 0.02 <= obj_pos[1] <= TABLE_A_Y[1] - 0.02
        and obj_pos[2] >= 0.495
    )


def _on_table_b(obj_pos: np.ndarray, obj_sup: int) -> bool:
    return (
        (obj_sup & 4) != 0
        and TABLE_B_X[0] + 0.008 <= obj_pos[0] <= TABLE_B_X[1] - 0.02
        and TABLE_B_Y[0] + 0.02 <= obj_pos[1] <= TABLE_B_Y[1] - 0.02
        and obj_pos[2] >= 0.495
    )


def _needs_base_reposition(base_pos: np.ndarray, target_xy: np.ndarray) -> bool:
    dx = float(target_xy[0] - base_pos[0])
    dy = float(abs(target_xy[1] - base_pos[1]))
    return dy > ARM_SAFE_DY or dx < ARM_SAFE_DX[0] or dx > ARM_SAFE_DX[1]


def _build_safe_waypoints(base_xy: np.ndarray, dest_xy: np.ndarray) -> list[np.ndarray]:
    """Build collision-free corridor waypoints backing off to X_TRANSIT whenever lateral move > 4.5 cm."""
    if abs(float(dest_xy[1] - base_xy[1])) <= 0.045:
        return [dest_xy.copy()]
    wps: list[np.ndarray] = []
    if float(base_xy[0]) > X_TRANSIT + 0.03:
        wps.append(np.array([X_TRANSIT, float(base_xy[1])], dtype=np.float64))
    wps.append(np.array([X_TRANSIT, float(dest_xy[1])], dtype=np.float64))
    wps.append(dest_xy.copy())
    return wps


class MobileHarnessController:
    """Parameterized 10-arm Execution Harness for Two-Station Mobile Loco-Manipulation."""

    def __init__(self, public_cfg: dict[str, Any], token: int) -> None:
        self.cfg = ARM_CONFIGS[public_cfg["arm"]]
        self.arm = self.cfg.arm
        self.token = token
        self.init_slot_b_xy = np.array(
            public_cfg.get("slot_b_xy", [0.425, 0.900]), dtype=np.float64
        )
        self.active_slot_b_xy = self.init_slot_b_xy.copy()
        self.slot_shift_tick = int(public_cfg.get("slot_shift_tick", -1))
        self.slot_shift_xy = (
            np.array(public_cfg["slot_shift_xy"], dtype=np.float64)
            if public_cfg.get("slot_shift_xy") is not None
            else None
        )
        self.nominal_dock_b_xy = np.array(
            public_cfg.get(
                "nominal_dock_b_xy",
                [self.init_slot_b_xy[0] - BASE_DOCK_OFFSET_X, self.init_slot_b_xy[1]],
            ),
            dtype=np.float64,
        )
        self.nominal_grasp_xy = np.array(
            public_cfg.get("nominal_grasp_xy", [0.435, 0.000]), dtype=np.float64
        )

        self.cid = 1000
        self.phase = "INIT_CHECK_A"
        self.phase_enter_tick = 0
        self.phase_cmd_sent = False
        self.last_cmd_tick = -999
        self.sub_iters = 0
        self.walk_wps: list[np.ndarray] = []
        self.walk_wp_idx = 0
        self.walk_dest_phase = "OPEN_GRIP"
        self.walk_is_carry = False
        self.grasp_xy = self.nominal_grasp_xy.copy()
        self.place_xy = self.init_slot_b_xy.copy()
        self.slot_shifted = False

        self.carry_lost_ticks = 0
        self.stale_wait_ticks = 0
        self.recovery_attempts = 0
        self.max_recoveries = 2
        self.retries = 0
        self.aborted = False
        self.abort_reason = ""
        self.claimed_success = False
        self.safety_stopped = False
        self.trace: list[str] = []
        self.events: list[dict[str, Any]] = []
        self.cancel_count = 0
        self.base_reposition_count = 0
        self.replan_count = 0

    def _go(self, new_phase: str, tick: int) -> None:
        if new_phase != self.phase:
            self.trace.append(f"{tick}:{self.phase}->{new_phase}")
            self.phase = new_phase
            self.phase_enter_tick = tick
            self.phase_cmd_sent = False
            self.sub_iters = 0

    def _log(self, tick: int, kind: str, **kw: Any) -> None:
        self.events.append({"tick": tick, "kind": kind, **kw})

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        self.safety_stopped = True
        self.claimed_success = False

    def _start_walk(
        self,
        f: dict[str, Any],
        dest_xy: np.ndarray,
        next_phase: str,
        is_carry: bool = False,
        tag: str = "walk",
    ) -> None:
        self.walk_wps = _build_safe_waypoints(f["base_pos"][:2], dest_xy)
        self.walk_wp_idx = 0
        self.walk_dest_phase = next_phase
        self.walk_is_carry = is_carry
        self.carry_lost_ticks = 0
        self._log(
            f["tick"],
            "start_walk",
            tag=tag,
            dest=[round(float(v), 4) for v in dest_xy],
            n_wps=len(self.walk_wps),
            is_carry=is_carry,
        )
        self._go("WALK_EXEC", f["tick"])

    def _abort_hold(self, tick: int, epoch: int, reason: str) -> tuple[float, ...]:
        self.aborted = True
        self.abort_reason = reason
        self.claimed_success = False
        self._log(tick, "refusal_hold", reason=reason)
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
            ref, dur = compute_ref_step(f["ee"], target, max_ref_norm=max_ref)
            self.cid += 1
            self.last_cmd_tick = f["tick"]
            self.sub_iters += 1
            return False, move_pkt(self.cid, f["epoch"], ref, dur, self.token)
        return False, noop_pkt(self.token)

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        epoch = f["epoch"]
        obj = f["obj_pos"]
        obj_spd = float(np.linalg.norm(f["obj_vel"]))
        obs_age = float(f["sim_t"] - f["obs_t"])
        stale = obs_age > 0.025

        if self.phase in ("ABORTED", "DONE"):
            return noop_pkt(self.token)

        # Public task stream update: mid-walk target slot change on Station B
        if (
            self.slot_shift_tick >= 0
            and not self.slot_shifted
            and t >= self.slot_shift_tick
            and self.slot_shift_xy is not None
        ):
            self.slot_shifted = True
            self.active_slot_b_xy = self.slot_shift_xy.copy()
            self._log(t, "public_slot_shift", new_slot=self.active_slot_b_xy.tolist())
            if self.phase == "WALK_EXEC" and self.walk_is_carry and self.cfg.use_arm_replan:
                self.place_xy = self.active_slot_b_xy.copy()
                self.replan_count += 1
                if self.cfg.use_cancel:
                    self.cancel_count += 1
                    new_dock = (
                        np.array(
                            [self.place_xy[0] - BASE_DOCK_OFFSET_X, self.place_xy[1]],
                            dtype=np.float64,
                        )
                        if self.cfg.use_base_reposition
                        else self.nominal_dock_b_xy.copy()
                    )
                    if self.cfg.use_base_reposition:
                        self.base_reposition_count += 1
                    self.walk_wps = _build_safe_waypoints(f["base_pos"][:2], new_dock)
                    self.walk_wp_idx = 0
                    self.last_cmd_tick = t
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)
            elif self.phase in ("PRE_PLACE", "DESCEND_PLACE") and self.cfg.use_arm_replan:
                self.place_xy = self.active_slot_b_xy.copy()
                self.replan_count += 1
                if self.cfg.use_cancel and f["arm_busy"]:
                    self.cancel_count += 1
                    self._go("CHECK_ALIGN_B", t)
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)

        # Freshness gate (use_diag=True): wait cleanly while telemetry is frozen/stale
        if stale and self.cfg.use_diag:
            self.stale_wait_ticks += 1
            if f["walk_busy"] and self.cfg.use_cancel and self.stale_wait_ticks == 1:
                self.cancel_count += 1
                self.cid += 1
                return cancel_pkt(self.cid, epoch, self.token)
            return noop_pkt(self.token)
        self.stale_wait_ticks = 0

        # ---- PHASE 1: Station A workspace alignment & base-vs-arm arbitration ----
        if self.phase == "INIT_CHECK_A":
            self.grasp_xy = obj[:2].copy()
            if _needs_base_reposition(f["base_pos"], self.grasp_xy):
                if self.cfg.use_base_reposition:
                    self.base_reposition_count += 1
                    dest_a = np.array(
                        [
                            min(float(self.grasp_xy[0]) - BASE_DOCK_OFFSET_X, 0.010),
                            float(self.grasp_xy[1]),
                        ],
                        dtype=np.float64,
                    )
                    self._start_walk(
                        f, dest_a, next_phase="OPEN_GRIP", is_carry=False, tag="reposition_a"
                    )
                    return noop_pkt(self.token)
            self._go("OPEN_GRIP", t)

        # ---- PHASE 2: Generic collision-free waypoint walk + gait settle ----
        if self.phase == "WALK_EXEC":
            if self.walk_is_carry and self.cfg.use_verify and self.cfg.use_cancel:
                if f["pad_contacts"] == 0 and f["obj_pos"][2] < 0.560:
                    self.carry_lost_ticks += 1
                else:
                    self.carry_lost_ticks = 0
                if self.carry_lost_ticks >= 6:
                    return self._handle_carry_drop(f)

            if self.walk_wp_idx >= len(self.walk_wps):
                if f["walk_busy"]:
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)
                settle_req = 55 if self.cfg.use_diag else 0
                if f["loco_settled_steps"] >= settle_req:
                    self._go(self.walk_dest_phase, t)
                return noop_pkt(self.token)

            tgt_wp = self.walk_wps[self.walk_wp_idx]
            is_last = self.walk_wp_idx == len(self.walk_wps) - 1
            tol = 0.025 if is_last else 0.042
            err_xy = float(np.linalg.norm(f["base_pos"][:2] - tgt_wp))
            if err_xy <= tol and (not is_last or abs(f["base_yaw"]) <= 0.06):
                self.walk_wp_idx += 1
                if self.walk_wp_idx >= len(self.walk_wps):
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)
                return noop_pkt(self.token)

            if (t - self.last_cmd_tick) >= 10:
                vx, vy, wy = _walk_vel_to(f["base_pos"], f["base_yaw"], tgt_wp)
                self.cid += 1
                self.last_cmd_tick = t
                return walk_pkt(self.cid, epoch, vx, vy, wy, 0.28, self.token)
            return noop_pkt(self.token)

        # ---- PHASE 3: Open -> Pre-grasp -> Descend -> Close -> Lift ----
        if self.phase == "OPEN_GRIP":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, epoch, GRIP_OPEN, self.token)
            if f["grip_q"].mean() >= 0.040 or (t - self.phase_enter_tick) >= 38:
                self._go("PRE_GRASP", t)
            return noop_pkt(self.token)

        if self.phase == "PRE_GRASP":
            if self.cfg.use_arm_replan and _on_table_a(obj, f["obj_support"]):
                self.grasp_xy = obj[:2].copy()
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_GRASP", t)
            return pkt

        if self.phase == "DESCEND_GRASP":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], GRASP_Z], dtype=np.float64)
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
                if self.cfg.timed_reclose and (t - self.phase_enter_tick) < 65:
                    return noop_pkt(self.token)
                self._go("LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "LIFT":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.014, max_iters=5)
            if done:
                if self.cfg.use_verify and (f["pad_contacts"] == 0 or obj[2] < 0.560):
                    return self._handle_carry_drop(f)
                if self.slot_shifted and self.cfg.use_arm_replan:
                    self.place_xy = self.active_slot_b_xy.copy()
                else:
                    self.place_xy = self.init_slot_b_xy.copy()
                dock_b = (
                    np.array(
                        [self.place_xy[0] - BASE_DOCK_OFFSET_X, self.place_xy[1]],
                        dtype=np.float64,
                    )
                    if self.cfg.use_base_reposition
                    else self.nominal_dock_b_xy.copy()
                )
                self._start_walk(
                    f, dock_b, next_phase="CHECK_ALIGN_B", is_carry=True, tag="carry_a_to_b"
                )
                return noop_pkt(self.token)
            return pkt

        # ---- PHASE 4: Station B arrival check ----
        if self.phase == "CHECK_ALIGN_B":
            if self.cfg.use_diag and f["loco_settled_steps"] < 55:
                return noop_pkt(self.token)

            if self.slot_shifted and self.cfg.use_arm_replan:
                if not np.allclose(self.place_xy, self.active_slot_b_xy):
                    self.place_xy = self.active_slot_b_xy.copy()
                    self.replan_count += 1

            if self.cfg.use_verify and (f["pad_contacts"] == 0 or obj[2] < 0.555):
                return self._handle_carry_drop(f)

            if _needs_base_reposition(f["base_pos"], self.place_xy):
                if self.cfg.use_base_reposition:
                    self.base_reposition_count += 1
                    dock_b = np.array(
                        [
                            min(float(self.place_xy[0]) - BASE_DOCK_OFFSET_X, 0.010),
                            float(self.place_xy[1]),
                        ],
                        dtype=np.float64,
                    )
                    self._start_walk(
                        f, dock_b, next_phase="CHECK_ALIGN_B", is_carry=True, tag="reposition_b"
                    )
                    return noop_pkt(self.token)
            self._go("PRE_PLACE", t)

        # ---- PHASE 5: Pre-place -> Descend -> Release -> Retract -> Terminal Verify ----
        if self.phase == "PRE_PLACE":
            tgt = np.array([self.place_xy[0], self.place_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_PLACE", t)
            return pkt

        if self.phase == "DESCEND_PLACE":
            tgt = np.array([self.place_xy[0], self.place_xy[1], PLACE_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.006, max_iters=6)
            if done:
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
            tgt = np.array([self.place_xy[0] - 0.045, self.place_xy[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.015, max_iters=4)
            if done:
                self._go("VERIFY_TERMINAL", t)
            return pkt

        if self.phase == "VERIFY_TERMINAL":
            if not self.cfg.use_verify:
                self.claimed_success = True
                self._go("DONE", t)
                return noop_pkt(self.token)

            if (t - self.phase_enter_tick) < 35 or (
                obj_spd > 0.015 and (t - self.phase_enter_tick) < 80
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
                self._log(t, "verify_pass", xy_err_mm=round(xy_err_mm, 2))
                self._go("DONE", t)
                return noop_pkt(self.token)

            self._log(
                t,
                "verify_fail",
                xy_err_mm=round(xy_err_mm, 2),
                obj_sup=f["obj_support"],
                obj=[round(float(v), 4) for v in obj],
            )
            if self.cfg.blind_retry and self.retries < 1:
                self.retries += 1
                self._go("DESCEND_PLACE", t)
                return noop_pkt(self.token)

            if not self.cfg.use_diag:
                if self.recovery_attempts < 1:
                    self.recovery_attempts += 1
                    self._go("DESCEND_PLACE", t)
                    return noop_pkt(self.token)
                self.claimed_success = False
                self._go("DONE", t)
                return noop_pkt(self.token)

            if (f["obj_support"] & 2) != 0 or obj[2] < 0.45:
                return self._abort_hold(t, epoch, "unrecoverable_floor_drop")

            if self.recovery_attempts < self.max_recoveries and _on_table_b(obj, f["obj_support"]):
                self.recovery_attempts += 1
                if self.cfg.use_arm_replan:
                    self.grasp_xy = obj[:2].copy()
                    self.place_xy = self.active_slot_b_xy.copy()
                    self.replan_count += 1
                else:
                    self.grasp_xy = self.place_xy.copy()
                self._log(t, "recover_nudge_b", grasp_xy=self.grasp_xy.tolist())
                if (
                    _needs_base_reposition(f["base_pos"], self.grasp_xy)
                    and self.cfg.use_base_reposition
                ):
                    self.base_reposition_count += 1
                    dock_b = np.array(
                        [
                            min(float(self.grasp_xy[0]) - BASE_DOCK_OFFSET_X, 0.010),
                            float(self.grasp_xy[1]),
                        ],
                        dtype=np.float64,
                    )
                    self._start_walk(
                        f,
                        dock_b,
                        next_phase="REGRASP_B_OPEN",
                        is_carry=False,
                        tag="reposition_nudge_b",
                    )
                else:
                    self._go("REGRASP_B_OPEN", t)
                return noop_pkt(self.token)

            self.claimed_success = False
            self._go("DONE", t)
            return noop_pkt(self.token)

        # ---- PHASE 6: Recovery sub-machine for Table B post-release nudge ----
        if self.phase == "REGRASP_B_OPEN":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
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
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], GRASP_Z], dtype=np.float64)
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

        # ---- PHASE 7: Recovery sub-machine for mid-walk grasp slip back onto Table A ----
        if self.phase == "RECOVER_WAIT_DROP":
            if f["walk_busy"]:
                return noop_pkt(self.token)
            if (t - self.phase_enter_tick) < 85 or (
                (obj_spd > 0.012 or f["obj_support"] == 0) and (t - self.phase_enter_tick) < 150
            ):
                return noop_pkt(self.token)

            if not self.cfg.use_diag:
                self._go("CLOSE_GRIP", t)
                return noop_pkt(self.token)

            if (f["obj_support"] & 2) != 0 or obj[2] < 0.45:
                return self._abort_hold(t, epoch, "unrecoverable_midgap_floor_drop")

            if _on_table_a(obj, f["obj_support"]) and self.recovery_attempts < self.max_recoveries:
                self.recovery_attempts += 1
                if self.cfg.use_arm_replan:
                    self.grasp_xy = obj[:2].copy()
                    self.replan_count += 1
                else:
                    self.grasp_xy = self.nominal_grasp_xy.copy()
                self._log(t, "recover_slip_table_a", grasp_xy=self.grasp_xy.tolist())
                dest_a = np.array(
                    [
                        min(float(self.grasp_xy[0]) - BASE_DOCK_OFFSET_X, 0.010),
                        float(self.grasp_xy[1]),
                    ],
                    dtype=np.float64,
                )
                if (
                    float(np.linalg.norm(f["base_pos"][:2] - dest_a)) > 0.035
                    and self.cfg.use_base_reposition
                ):
                    self.base_reposition_count += 1
                    self._start_walk(
                        f, dest_a, next_phase="OPEN_GRIP", is_carry=False, tag="return_to_table_a"
                    )
                else:
                    self._go("OPEN_GRIP", t)
                return noop_pkt(self.token)

            return self._abort_hold(t, epoch, "unrecoverable_drop_off_table")

        return noop_pkt(self.token)

    def _handle_carry_drop(self, f: dict[str, Any]) -> tuple[float, ...]:
        t = f["tick"]
        epoch = f["epoch"]
        self._log(
            t,
            "carry_drop_detected",
            obj=[round(float(v), 4) for v in f["obj_pos"]],
            obj_sup=f["obj_support"],
            walk_busy=f["walk_busy"],
        )
        if not self.cfg.use_diag:
            if self.cfg.timed_reclose or self.cfg.blind_retry:
                if self.retries < 1:
                    self.retries += 1
                    self.cid += 1
                    return grip_pkt(self.cid, epoch, GRIP_CLOSE, self.token)
            if self.arm == "H_no_diag":
                self._go("RECOVER_WAIT_DROP", t)
                if f["walk_busy"] and self.cfg.use_cancel:
                    self.cancel_count += 1
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)
                return noop_pkt(self.token)
            return noop_pkt(self.token)

        if (f["walk_busy"] or self.walk_wp_idx < len(self.walk_wps)) and not self.cfg.use_cancel:
            return noop_pkt(self.token)

        self._go("RECOVER_WAIT_DROP", t)
        if f["walk_busy"] and self.cfg.use_cancel:
            self.cancel_count += 1
            self.cid += 1
            return cancel_pkt(self.cid, epoch, self.token)
        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return {
            "arm": self.arm,
            "final_phase": self.phase,
            "claimed_success": self.claimed_success,
            "aborted": self.aborted,
            "abort_reason": self.abort_reason,
            "safety_stopped": self.safety_stopped,
            "cancel_count": self.cancel_count,
            "base_reposition_count": self.base_reposition_count,
            "replan_count": self.replan_count,
            "recovery_attempts": self.recovery_attempts,
            "trace": self.trace,
            "events": self.events,
        }
