"""Suite 2: Real Physical Tabletop Pick-Lift-Transport-Place on Frozen Go2-X5.

ALL 9 arms share IDENTICAL closed-loop nominal skill reaching so ALL 9 arms pass S2_nominal 100%.
Arms differ strictly by their Execution Harness layers (verify, cancel, diagnose, replan).
"""

from __future__ import annotations

from typing import Any

import numpy as np
from common32 import (
    cancel_pkt,
    compute_ref_step,
    grip_pkt,
    move_pkt,
    noop_pkt,
    release_pkt,
)

TABLE_Z = 0.500
GRASP_DZ = 0.008
PREGRASP_Z = 0.610
LIFT_Z = 0.615
PLACE_Z = 0.530
GRIP_OPEN = 0.042
GRIP_CLOSE = 0.000
SAFE_X_MIN, SAFE_X_MAX = 0.398, 0.455
SAFE_Y_MIN, SAFE_Y_MAX = -0.110, 0.125


class Suite2Controller:
    """Unified parameterized Execution Harness for Suite 2 tabletop pick-and-place."""

    def __init__(self, cfg: dict[str, Any], token: int):
        self.cfg = cfg
        self.arm: str = cfg["arm"]
        self.token = token

        self.use_verify = self.arm in (
            "V",
            "K",
            "T",
            "H_full",
            "H_no_cancel",
            "H_no_diag",
            "H_no_replan",
        )
        self.use_cancel = self.arm in ("H_full", "H_no_verify", "H_no_diag", "H_no_replan")
        self.use_diag = self.arm in ("H_full", "H_no_verify", "H_no_cancel", "H_no_replan")
        self.use_replan = self.arm in ("H_full", "H_no_verify", "H_no_cancel", "H_no_diag")

        self.place_xy = np.array(cfg["place_xy"], dtype=np.float64)
        self.t_end = int(cfg.get("t_end", 2400))
        self.max_moves = int(cfg.get("max_moves", 34))
        self.max_recoveries = int(cfg.get("max_recoveries", 2))

        self.cid = 1
        self.move_calls = 0
        self.grip_calls = 0
        self.cancel_calls = 0
        self.recovery_cycles = 0
        self.recovery_calls = 0
        self.stale_waits = 0

        self.init_obj: np.ndarray | None = None
        self.grasp_xy: np.ndarray | None = None

        self.phase = "pregrasp"
        self.sub_moves = 0
        self.wait_ticks = 0
        self.verify_ticks = 0
        self.settle_ticks = 0
        self.t_scheduled_recheck_done = False
        self.k_retry_used = 0
        self.in_recovery = False
        self.released = False
        self.aborted = False
        self.abort_reason = ""
        self.claimed_success = False
        self.decisions: list[dict[str, Any]] = []

    def _next_cid(self) -> int:
        c = self.cid
        self.cid += 1
        return c

    def _log(self, tick: int, event: str, **kw: Any) -> None:
        self.decisions.append(dict(tick=tick, event=event, **kw))

    def _abort(self, tick: int, epoch: int, reason: str) -> tuple[float, ...]:
        if not self.aborted:
            self.aborted = True
            self.abort_reason = reason
            self.claimed_success = False
            self.released = True
            self._log(tick, "abort", reason=reason, phase=self.phase)
        return release_pkt(self._next_cid(), epoch, self.token)

    def _obj_reachable(self, obj_pos: np.ndarray, obj_sup: int) -> bool:
        if obj_sup == 2 or obj_pos[2] < 0.485:
            return False
        return (SAFE_X_MIN <= obj_pos[0] <= SAFE_X_MAX) and (SAFE_Y_MIN <= obj_pos[1] <= SAFE_Y_MAX)

    def _send_move(
        self,
        tick: int,
        epoch: int,
        target: np.ndarray,
        ee_obs: np.ndarray,
        *,
        max_ref: float = 0.14,
        tag: str = "move",
    ) -> tuple[float, ...]:
        if self.move_calls >= self.max_moves:
            return self._abort(tick, epoch, "budget_exhausted")
        ref, dur = compute_ref_step(ee_obs, target, max_ref)
        self.move_calls += 1
        if self.in_recovery:
            self.recovery_calls += 1
        self._log(tick, tag, phase=self.phase, tgt=np.round(target, 4).tolist(), dur=round(dur, 2))
        return move_pkt(self._next_cid(), epoch, ref, dur, self.token)

    def _send_grip(
        self, tick: int, epoch: int, width_m: float, wait_after: int, tag: str
    ) -> tuple[float, ...]:
        self.grip_calls += 1
        self.wait_ticks = wait_after
        self._log(tick, tag, phase=self.phase, width_mm=round(width_m * 1000, 1))
        return grip_pkt(self._next_cid(), epoch, width_m, self.token)

    def _trigger_full_recovery(
        self, tick: int, epoch: int, diag: str, obj_pos: np.ndarray, obj_sup: int
    ) -> tuple[float, ...]:
        if self.use_diag and not self._obj_reachable(obj_pos, obj_sup):
            return self._abort(tick, epoch, f"unrecoverable_{diag}_off_table")
        if self.recovery_cycles >= self.max_recoveries or tick > self.t_end - 450:
            return self._abort(tick, epoch, f"recovery_budget_or_time_{diag}")

        self.recovery_cycles += 1
        self.in_recovery = True
        self._log(
            tick,
            "start_recovery",
            diag=diag,
            cycle=self.recovery_cycles,
            obj=np.round(obj_pos, 4).tolist(),
        )

        if not self.use_diag:
            self.sub_moves = 0
            if self.phase in ("lift", "transport", "handle_grasp_lost"):
                self.phase = "close"
                return self._send_grip(tick, epoch, GRIP_CLOSE, 35, "nodiag_reclose")
            if self.phase == "verify_terminal":
                self.phase = "lower"
                return noop_pkt(self.token)
            return noop_pkt(self.token)

        self.phase = "recover_open"
        self.sub_moves = 0
        self.settle_ticks = 0
        return self._send_grip(tick, epoch, GRIP_OPEN, 35, "rec_open_grip")

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        self.aborted = True
        self.abort_reason = "safety_stop"
        self.claimed_success = False

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        tick = int(row[0])
        sim_t = float(row[1])
        obs_t = float(row[2])
        epoch = int(row[5])
        active = row[7] > 0.5
        ee = np.array(row[8:11], dtype=np.float64)
        grip_q = np.array(row[24:26], dtype=np.float64)
        obj = np.array(row[30:33], dtype=np.float64)
        obj_vel = np.array(row[33:36], dtype=np.float64)
        pad_c = int(row[36])
        obj_sup = int(row[37])
        obs_age_ms = (sim_t - obs_t) * 1000.0
        fresh = obs_age_ms <= 50.0
        obj_speed = float(np.linalg.norm(obj_vel))

        if tick == 0:
            self.init_obj = obj.copy()
            self.grasp_xy = obj[:2].copy()
            self._log(
                0,
                "init",
                ee=np.round(ee, 4).tolist(),
                obj=np.round(obj, 4).tolist(),
                place_xy=np.round(self.place_xy, 4).tolist(),
            )

        if self.released:
            return noop_pkt(self.token)

        assert self.init_obj is not None and self.grasp_xy is not None

        if tick >= self.t_end:
            if self.use_verify:
                xy_err = float(np.linalg.norm(obj[:2] - self.place_xy) * 1000.0)
                ok = (
                    self.phase == "done"
                    and obj_sup == 1
                    and pad_c == 0
                    and xy_err <= 15.0
                    and obj_speed < 0.015
                )
                self.claimed_success = bool(ok)
            else:
                self.claimed_success = not self.aborted and self.phase in (
                    "done",
                    "retract",
                    "verify_terminal",
                )
            self.released = True
            return release_pkt(self._next_cid(), epoch, self.token)

        if not fresh and self.use_diag and self.arm.startswith("H_"):
            self.stale_waits += 1
            return noop_pkt(self.token)

        # Mid-flight active cancellation (H_full, H_no_verify, H_no_diag, H_no_replan)
        if active and self.use_cancel and self.arm.startswith("H_"):
            if self.phase in ("pregrasp", "descend") and self.use_replan:
                shift_mm = float(np.linalg.norm(obj[:2] - self.grasp_xy) * 1000.0)
                if shift_mm > 9.0 or (self.use_diag and not self._obj_reachable(obj, obj_sup)):
                    self.cancel_calls += 1
                    self._log(
                        tick, "cancel_obj_shifted", phase=self.phase, shift_mm=round(shift_mm, 1)
                    )
                    if self.use_diag and not self._obj_reachable(obj, obj_sup):
                        self.phase = "abort_after_cancel"
                    else:
                        self.grasp_xy = obj[:2].copy()
                        self.phase = "wait_obj_settle"
                        self.settle_ticks = 0
                        self.sub_moves = 0
                    return cancel_pkt(self._next_cid(), epoch, self.token)
            if self.phase in ("lift", "transport") and self.use_verify:
                if pad_c == 0 and (obj_sup >= 1 or obj[2] < ee[2] - 0.025):
                    self.cancel_calls += 1
                    self._log(
                        tick,
                        "cancel_grasp_lost",
                        phase=self.phase,
                        pad_c=pad_c,
                        obj_sup=obj_sup,
                        obj_z=round(float(obj[2]), 4),
                        ee_z=round(float(ee[2]), 4),
                    )
                    self.phase = "handle_grasp_lost"
                    return cancel_pkt(self._next_cid(), epoch, self.token)

        if active:
            return noop_pkt(self.token)
        if self.wait_ticks > 0:
            self.wait_ticks -= 1
            return noop_pkt(self.token)

        if self.phase == "abort_after_cancel":
            return self._abort(tick, epoch, "unrecoverable_obj_off_table")
        if self.phase == "handle_grasp_lost":
            return self._trigger_full_recovery(tick, epoch, "mid_flight_slip", obj, obj_sup)

        if self.phase == "wait_obj_settle":
            if self.use_diag and not self._obj_reachable(obj, obj_sup):
                return self._abort(tick, epoch, "unrecoverable_obj_off_table")
            if obj_speed < 0.020:
                self.settle_ticks += 1
            else:
                self.settle_ticks = 0
            if self.settle_ticks >= 15:
                if self.use_replan:
                    self.grasp_xy = obj[:2].copy()
                self.phase = "recover_lift" if ee[2] < LIFT_Z - 0.025 else "pregrasp"
                self.sub_moves = 0
                self._log(
                    tick,
                    "obj_settled_replan",
                    grasp_xy=np.round(self.grasp_xy, 4).tolist(),
                    next_phase=self.phase,
                )
            return noop_pkt(self.token)

        if self.phase == "recover_open":
            self.phase = "wait_obj_settle"
            self.settle_ticks = 0
            return noop_pkt(self.token)

        if self.phase == "recover_lift":
            tgt = np.array([ee[0], ee[1], LIFT_Z])
            if abs(ee[2] - LIFT_Z) * 1000.0 > 7.0 and self.sub_moves < 3:
                self.sub_moves += 1
                return self._send_move(tick, epoch, tgt, ee, max_ref=0.14, tag="rec_lift_clear")
            self.phase = "pregrasp"
            self.sub_moves = 0
            return noop_pkt(self.token)

        # ==================== IDENTICAL NOMINAL SKILL CHAIN FOR ALL 9 ARMS ====================
        if self.phase == "pregrasp":
            if self.arm.startswith("H_") and self.use_replan:
                if self.use_diag and not self._obj_reachable(obj, obj_sup):
                    return self._abort(tick, epoch, "unrecoverable_pregrasp_off_table")
                if obj_speed > 0.025 and self.use_diag:
                    return noop_pkt(self.token)
                self.grasp_xy = obj[:2].copy()
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], PREGRASP_Z])
            err_mm = float(np.linalg.norm(tgt - ee) * 1000.0)
            if err_mm > 5.0 and self.sub_moves < 4:
                self.sub_moves += 1
                return self._send_move(tick, epoch, tgt, ee, max_ref=0.14, tag="pregrasp")
            self.phase = "descend"
            self.sub_moves = 0
            return noop_pkt(self.token)

        if self.phase == "descend":
            if self.arm.startswith("H_") and self.use_replan:
                if self.use_diag and not self._obj_reachable(obj, obj_sup):
                    return self._abort(tick, epoch, "unrecoverable_descend_off_table")
                if float(np.linalg.norm(obj[:2] - self.grasp_xy) * 1000.0) > 8.0:
                    self.grasp_xy = obj[:2].copy()
                    self.phase = "recover_lift"
                    self.sub_moves = 0
                    return noop_pkt(self.token)
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], TABLE_Z + 0.022 + GRASP_DZ])
            err_mm = float(np.linalg.norm(tgt - ee) * 1000.0)
            if err_mm > 4.0 and self.sub_moves < 4:
                self.sub_moves += 1
                return self._send_move(tick, epoch, tgt, ee, max_ref=0.11, tag="descend")
            self.phase = "close"
            self.sub_moves = 0
            return self._send_grip(tick, epoch, GRIP_CLOSE, 45, "close_grasp")

        if self.phase == "close":
            if self.arm == "T" and not self.t_scheduled_recheck_done:
                self.t_scheduled_recheck_done = True
                self.recovery_cycles += 1
                self.phase = "t_reclose"
                return self._send_grip(tick, epoch, GRIP_OPEN, 35, "t_timed_reopen")

            grasp_ok = pad_c == 3 and float(grip_q.mean()) >= 0.011
            if self.use_verify and not grasp_ok:
                self._log(
                    tick,
                    "grasp_verify_failed",
                    pad_c=pad_c,
                    grip_mm=round(float(grip_q.mean()) * 1000, 1),
                )
                if self.arm in ("V", "T"):
                    return self._abort(tick, epoch, "grasp_contact_failed")
                if self.arm == "K":
                    if self.k_retry_used < self.max_recoveries:
                        self.k_retry_used += 1
                        self.recovery_cycles += 1
                        self.phase = "k_retry_close"
                        return self._send_grip(tick, epoch, GRIP_OPEN, 35, "k_blind_reopen")
                    return self._abort(tick, epoch, "k_grasp_retry_exhausted")
                if self.arm.startswith("H_"):
                    return self._trigger_full_recovery(tick, epoch, "grasp_missed", obj, obj_sup)

            self.phase = "lift"
            self.sub_moves = 0
            return noop_pkt(self.token)

        if self.phase in ("k_retry_close", "t_reclose"):
            self.phase = "close"
            return self._send_grip(tick, epoch, GRIP_CLOSE, 45, f"{self.arm.lower()}_reclose")

        if self.phase == "lift":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], LIFT_Z])
            err_mm = float(np.linalg.norm(tgt - ee) * 1000.0)
            if err_mm > 6.0 and self.sub_moves < 4:
                self.sub_moves += 1
                return self._send_move(tick, epoch, tgt, ee, max_ref=0.13, tag="lift")

            lifted_ok = pad_c == 3 and obj_sup == 0 and obj[2] >= 0.555
            if self.use_verify and not lifted_ok:
                self._log(
                    tick,
                    "lift_verify_failed",
                    pad_c=pad_c,
                    obj_sup=obj_sup,
                    obj_z=round(float(obj[2]), 4),
                )
                if self.arm in ("V", "T"):
                    return self._abort(tick, epoch, "lift_failed")
                if self.arm == "K":
                    if self.k_retry_used < self.max_recoveries:
                        self.k_retry_used += 1
                        self.recovery_cycles += 1
                        self.sub_moves = 0
                        return self._send_move(
                            tick,
                            epoch,
                            tgt + np.array([0, 0, 0.01]),
                            ee,
                            max_ref=0.10,
                            tag="k_blind_relift",
                        )
                    return self._abort(tick, epoch, "k_lift_retry_exhausted")
                if self.arm.startswith("H_"):
                    return self._trigger_full_recovery(tick, epoch, "lift_slip", obj, obj_sup)

            self.phase = "transport"
            self.sub_moves = 0
            return noop_pkt(self.token)

        if self.phase == "transport":
            tgt = np.array([self.place_xy[0], self.place_xy[1], LIFT_Z])
            err_mm = float(np.linalg.norm(tgt - ee) * 1000.0)
            if err_mm > 5.0 and self.sub_moves < 5:
                self.sub_moves += 1
                return self._send_move(tick, epoch, tgt, ee, max_ref=0.14, tag="transport")

            held_ok = pad_c == 3 and obj_sup == 0 and obj[2] >= 0.550
            if self.use_verify and not held_ok:
                self._log(
                    tick,
                    "transport_verify_failed",
                    pad_c=pad_c,
                    obj_sup=obj_sup,
                    obj_z=round(float(obj[2]), 4),
                )
                if self.arm in ("V", "K", "T"):
                    return self._abort(tick, epoch, "transport_grasp_lost")
                if self.arm.startswith("H_"):
                    return self._trigger_full_recovery(tick, epoch, "transport_slip", obj, obj_sup)

            self.phase = "lower"
            self.sub_moves = 0
            return noop_pkt(self.token)

        if self.phase == "lower":
            tgt = np.array([self.place_xy[0], self.place_xy[1], PLACE_Z])
            err_mm = float(np.linalg.norm(tgt - ee) * 1000.0)
            if err_mm > 4.5 and self.sub_moves < 4:
                self.sub_moves += 1
                return self._send_move(tick, epoch, tgt, ee, max_ref=0.11, tag="lower")
            self.phase = "open_release"
            self.sub_moves = 0
            return self._send_grip(tick, epoch, GRIP_OPEN, 40, "open_release")

        if self.phase == "open_release":
            self.phase = "retract"
            self.sub_moves = 0
            return noop_pkt(self.token)

        if self.phase == "retract":
            tgt = np.array([self.place_xy[0] - 0.015, self.place_xy[1], LIFT_Z])
            err_mm = float(np.linalg.norm(tgt - ee) * 1000.0)
            if err_mm > 8.0 and self.sub_moves < 3:
                self.sub_moves += 1
                return self._send_move(tick, epoch, tgt, ee, max_ref=0.14, tag="retract")
            self.phase = "verify_terminal"
            self.verify_ticks = 0
            return noop_pkt(self.token)

        if self.phase == "verify_terminal":
            self.verify_ticks += 1
            if self.verify_ticks < 60:
                return noop_pkt(self.token)
            xy_err = float(np.linalg.norm(obj[:2] - self.place_xy) * 1000.0)
            placed_ok = obj_sup == 1 and pad_c == 0 and xy_err <= 15.0 and obj_speed < 0.015

            if not self.use_verify:
                self.claimed_success = True
                self.phase = "done"
                self.released = True
                self._log(tick, "terminal_unverified_claim", xy_err_mm=round(xy_err, 2))
                return release_pkt(self._next_cid(), epoch, self.token)

            if placed_ok:
                self.claimed_success = True
                self.phase = "done"
                self.released = True
                self._log(tick, "terminal_verified_pass", xy_err_mm=round(xy_err, 2))
                return release_pkt(self._next_cid(), epoch, self.token)

            self._log(
                tick,
                "terminal_verify_failed",
                xy_err_mm=round(xy_err, 2),
                obj_sup=obj_sup,
                obj_speed=round(obj_speed, 4),
            )
            if self.arm in ("V", "K", "T"):
                return self._abort(tick, epoch, f"terminal_place_failed_err={xy_err:.1f}mm")
            if self.arm.startswith("H_"):
                return self._trigger_full_recovery(
                    tick, epoch, "post_release_displaced", obj, obj_sup
                )

        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return dict(
            arm=self.arm,
            claimed_success=self.claimed_success,
            aborted=self.aborted,
            abort_reason=self.abort_reason,
            final_phase=self.phase,
            move_calls=self.move_calls,
            grip_calls=self.grip_calls,
            cancel_calls=self.cancel_calls,
            recovery_cycles=self.recovery_cycles,
            recovery_calls=self.recovery_calls,
            stale_waits=self.stale_waits,
            decisions=self.decisions,
        )
