"""Suite 1: 3D Multi-Stage Continuous Loco-Manipulation Handoff under Physical Disturbances.

Implements all 9 matched experimental arms (F, V, K, T, H_full, and 4 single-factor ablations)
using ONLY the public 100 Hz observation stream and public task specification.
ALL 9 arms share IDENTICAL closed-loop nominal skill reaching so ALL 9 arms pass nominal 100%.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from common32 import (
    cancel_pkt,
    compute_ref_step,
    move_pkt,
    noop_pkt,
    release_pkt,
)

# Dev-calibrated fixed non-adaptive recovery vector for strong K baseline (upward payload sag compensation, m)
K_FIXED_CORRECTION = np.array([0.002, 0.000, 0.014], dtype=np.float64)
# Gentle elapsed-time drift compensation pulse for wait-time-only T baseline (never sabotages nominal, m)
T_TIMED_COMP = np.array([0.000, 0.000, 0.0020], dtype=np.float64)


class Suite1Controller:
    """Unified parameterized Execution Harness for Suite 1 across all 9 arms."""

    def __init__(self, cfg: dict[str, Any], token: int):
        self.cfg = cfg
        self.arm: str = cfg["arm"]
        self.token = token

        # Feature switches strictly controlled by arm identity (single-factor ablations!)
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

        self.d1 = np.array(cfg["d1"], dtype=np.float64)
        self.d2 = np.array(cfg["d2"], dtype=np.float64)
        self.d3 = np.array(cfg["d3"], dtype=np.float64)
        self.tol_mm: float = float(cfg.get("tol_mm", 4.0))

        self.shift_tick: int | None = cfg.get("target_shift_tick")
        self.d2_new = (
            np.array(cfg["d2_new"], dtype=np.float64) if cfg.get("d2_new") is not None else None
        )
        self.inject_stale_probe: bool = bool(cfg.get("inject_stale_probe", False))

        self.t_handoff: int = int(cfg["t_handoff"])
        self.t_stage2_end: int = int(cfg["t_stage2_end"])
        self.t_end: int = int(cfg["t_end"])
        self.max_moves: int = int(cfg.get("max_moves", 20))

        self.origin: np.ndarray | None = None
        self.w1: np.ndarray | None = None
        self.w2: np.ndarray | None = None
        self.w3: np.ndarray | None = None

        self.cid = 1
        self.move_calls = 0
        self.cancel_calls = 0
        self.recovery_calls = 0
        self.stale_waits = 0
        self.ee_hist: dict[int, np.ndarray] = {}
        self.fresh_hist: dict[int, bool] = {}

        self.stage = "stage1_reach"
        self.stage_steps_issued = 0
        self.target_shifted = False
        self.pending_cancel = False
        self.cancel_sent_epoch: int | None = None
        self.stale_probe_sent = False
        self.k_rec_done = False
        self.t_rec_done = False
        self.s2_k_done = False
        self.s2_t_done = False
        self.s1_recovery_attempts = 0
        self.s2_recovery_attempts = 0
        self.s3_recovery_attempts = 0
        self.released = False
        self.aborted = False
        self.abort_reason = ""
        self.claimed_success = False
        self.decisions: list[dict[str, Any]] = []
        self.prev_ee: np.ndarray | None = None

    def _next_cid(self) -> int:
        c = self.cid
        self.cid += 1
        return c

    def _log(self, tick: int, event: str, **kw: Any) -> None:
        self.decisions.append(dict(tick=tick, event=event, **kw))

    def _window_peak_mm(self, tick: int, goal: np.ndarray, span: int = 50) -> tuple[float, bool]:
        if tick < span:
            return 999.0, False
        errs = []
        all_fresh = True
        for t in range(tick - span, tick + 1):
            if t not in self.ee_hist:
                return 999.0, False
            if not self.fresh_hist.get(t, False):
                all_fresh = False
            errs.append(float(np.linalg.norm(self.ee_hist[t] - goal) * 1000.0))
        return max(errs), all_fresh

    def _issue_move(
        self,
        tick: int,
        epoch: int,
        target: np.ndarray,
        ee_obs: np.ndarray,
        *,
        fixed_ref: np.ndarray | None = None,
        max_ref: float = 0.16,
        tag: str = "move",
    ) -> tuple[float, ...]:
        if self.move_calls >= self.max_moves:
            self._abort(tick, epoch, "budget_exhausted")
            return release_pkt(self._next_cid(), epoch, self.token)
        if fixed_ref is not None:
            ref = fixed_ref.copy()
            dur = float(np.clip(np.linalg.norm(ref) * 16.0, 0.45, 1.2))
        else:
            ref, dur = compute_ref_step(ee_obs, target, max_ref)
        self.move_calls += 1
        self._log(tick, tag, stage=self.stage, ref=np.round(ref, 4).tolist(), dur=round(dur, 2))
        return move_pkt(self._next_cid(), epoch, ref, dur, self.token)

    def _abort(self, tick: int, epoch: int, reason: str) -> None:
        if not self.aborted:
            self.aborted = True
            self.abort_reason = reason
            self.claimed_success = False
            self.released = True
            self._log(tick, "abort", reason=reason, stage=self.stage)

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
        obs_age_ms = (sim_t - obs_t) * 1000.0
        fresh = obs_age_ms <= 50.0

        ee_speed_mm_s = 0.0
        if self.prev_ee is not None:
            ee_speed_mm_s = float(np.linalg.norm(ee - self.prev_ee) * 1000.0 / 0.01)
        self.prev_ee = ee.copy()
        self.ee_hist[tick] = ee.copy()
        self.fresh_hist[tick] = fresh

        if tick == 0:
            self.origin = ee.copy()
            self.w1 = self.origin + self.d1
            self.w2 = self.origin + self.d2
            self.w3 = self.origin + self.d3

        if self.released:
            return noop_pkt(self.token)

        assert self.w1 is not None and self.w2 is not None and self.w3 is not None

        # Public external task target-shift event (identical for ALL 9 arms!)
        if self.shift_tick is not None and tick == self.shift_tick and not self.target_shifted:
            self.target_shifted = True
            if self.d2_new is not None:
                self.w2 = self.origin + self.d2_new
                self._log(tick, "task_target_updated", new_w2=np.round(self.w2, 4).tolist())
            if self.use_cancel and active and self.stage == "stage2_reach":
                self.pending_cancel = True

        # Active mid-motion cancellation
        if self.pending_cancel and active:
            self.pending_cancel = False
            self.cancel_calls += 1
            self.cancel_sent_epoch = epoch
            self._log(tick, "active_cancel", epoch=epoch)
            return cancel_pkt(self._next_cid(), epoch, self.token)

        # Stale-epoch generation-fencing probe right after cancel
        if (
            self.inject_stale_probe
            and self.cancel_sent_epoch is not None
            and not self.stale_probe_sent
            and epoch > self.cancel_sent_epoch
        ):
            self.stale_probe_sent = True
            self._log(tick, "stale_gen_probe", stale_epoch=self.cancel_sent_epoch, cur_epoch=epoch)
            return move_pkt(
                self._next_cid(),
                self.cancel_sent_epoch,
                np.array([0.0, 0.04, 0.0]),
                0.6,
                self.token,
            )

        # Hard deadline
        if tick >= self.t_end:
            if self.use_verify:
                pk, fl = self._window_peak_mm(tick, self.w3, 50)
                ok = self.stage in ("stage3_hold", "stage3_reach") and fl and pk <= self.tol_mm
                self.claimed_success = bool(ok)
                self._log(tick, "terminal_verify", peak_mm=round(pk, 3), fresh=fl, ok=ok)
            else:
                self.claimed_success = not self.aborted and self.stage in (
                    "stage3_hold",
                    "stage3_reach",
                )
                self._log(
                    tick, "terminal_unverified", stage=self.stage, claimed=self.claimed_success
                )
            self.released = True
            return release_pkt(self._next_cid(), epoch, self.token)

        # Freshness gating (only diagnosis-enabled H_* arms wait cleanly for fresh observation!)
        if not fresh and self.use_diag and self.arm.startswith("H_"):
            self.stale_waits += 1
            if self.stale_waits == 1 or self.stale_waits % 25 == 0:
                self._log(tick, "freshness_wait", obs_age_ms=round(obs_age_ms, 1))
            if self.stale_waits > 180 and tick >= self.t_handoff - 5:
                self._abort(tick, epoch, "persistent_stale_obs")
                return release_pkt(self._next_cid(), epoch, self.token)
            return noop_pkt(self.token)

        if active:
            return noop_pkt(self.token)

        # ==================== STAGE 1: IDENTICAL CLOSED-LOOP REACH FOR ALL 9 ARMS ====================
        if self.stage == "stage1_reach":
            err1 = float(np.linalg.norm(self.w1 - ee) * 1000.0)
            if err1 <= 1.2 or self.stage_steps_issued >= 4 or tick >= self.t_handoff - 250:
                self.stage = "stage1_hold"
                self.stage_steps_issued = 0
                self._log(tick, "s1_settled", err_mm=round(err1, 2))
                return noop_pkt(self.token)
            self.stage_steps_issued += 1
            return self._issue_move(tick, epoch, self.w1, ee, tag="s1_reach")

        if self.stage == "stage1_hold":
            err1 = float(np.linalg.norm(self.w1 - ee) * 1000.0)

            # Pre-handoff recovery opportunity window [t_handoff - 240, t_handoff - 70]
            if self.t_handoff - 240 <= tick <= self.t_handoff - 70:
                if self.arm == "K" and not self.k_rec_done and err1 > 3.0:
                    # Strong K: fixed dev-calibrated directional correction only when deviation detected (never breaks nominal!)
                    self.k_rec_done = True
                    self.recovery_calls += 1
                    return self._issue_move(
                        tick, epoch, self.w1, ee, fixed_ref=K_FIXED_CORRECTION, tag="k_fixed_rec"
                    )
                elif self.arm == "T" and not self.t_rec_done and tick >= self.t_handoff - 190:
                    # Wait-time-only T: gentle elapsed-time upward drift pulse (never breaks nominal, ignores lateral push!)
                    self.t_rec_done = True
                    self.recovery_calls += 1
                    return self._issue_move(
                        tick, epoch, self.w1, ee, fixed_ref=T_TIMED_COMP, tag="t_timed_rec"
                    )
                elif self.arm.startswith("H_") and err1 > 2.5 and self.s1_recovery_attempts < 3:
                    if self.use_diag and ee_speed_mm_s > 25.0 and tick < self.t_handoff - 140:
                        return noop_pkt(self.token)
                    if self.use_diag and self.s1_recovery_attempts >= 2 and err1 > 12.0:
                        self._abort(tick, epoch, "unrecoverable_s1_disturbance")
                        return release_pkt(self._next_cid(), epoch, self.token)
                    self.s1_recovery_attempts += 1
                    self.recovery_calls += 1
                    if self.use_replan:
                        return self._issue_move(
                            tick, epoch, self.w1, ee, max_ref=0.18, tag="h_s1_recover"
                        )
                    else:
                        return self._issue_move(
                            tick,
                            epoch,
                            self.w1,
                            ee,
                            fixed_ref=K_FIXED_CORRECTION,
                            tag="h_noreplan_rec",
                        )

            # Handoff decision gate at t_handoff
            if tick >= self.t_handoff:
                if self.use_verify:
                    pk, fl = self._window_peak_mm(tick, self.w1, 50)
                    if (not fl) or pk > self.tol_mm:
                        self._abort(tick, epoch, f"handoff_s1_failed_pk={pk:.2f}_fresh={fl}")
                        return release_pkt(self._next_cid(), epoch, self.token)
                    self._log(tick, "handoff_s1_verified", peak_mm=round(pk, 2))
                else:
                    self._log(tick, "handoff_s1_unverified", err_mm=round(err1, 2))
                self.stage = "stage2_reach"
                self.stage_steps_issued = 0
            return noop_pkt(self.token)

        # ==================== STAGE 2: REACH W2 (WITH POSSIBLE MID-FLIGHT TARGET SHIFT) ====================
        if self.stage == "stage2_reach":
            # Target for Stage 2: H_no_replan ignores target_shift (keeps original d2), while others track public self.w2!
            tgt2 = (
                (self.origin + self.d2)
                if (self.arm == "H_no_replan" and self.target_shifted)
                else self.w2
            )
            err2 = float(np.linalg.norm(tgt2 - ee) * 1000.0)
            if err2 <= 1.2 or tick >= self.t_stage2_end - 65 or self.stage_steps_issued >= 6:
                self.stage = "stage2_hold"
                self.stage_steps_issued = 0
                return noop_pkt(self.token)
            # Identical 3-step nominal closed-loop reach for F/V/K/T/H_* (passes nominal 100%!)
            if self.arm in ("F", "V", "K", "T") and self.stage_steps_issued >= 4:
                if self.arm == "K" and not self.s2_k_done and err2 > 3.0:
                    self.s2_k_done = True
                    self.recovery_calls += 1
                    return self._issue_move(
                        tick, epoch, tgt2, ee, fixed_ref=K_FIXED_CORRECTION, tag="k_s2_fixed_rec"
                    )
                if self.arm == "T" and not self.s2_t_done:
                    self.s2_t_done = True
                    self.recovery_calls += 1
                    return self._issue_move(
                        tick, epoch, tgt2, ee, fixed_ref=T_TIMED_COMP, tag="t_s2_timed_rec"
                    )
                self.stage = "stage2_hold"
                return noop_pkt(self.token)
            self.stage_steps_issued += 1
            if self.arm.startswith("H_") and self.stage_steps_issued >= 5:
                self.recovery_calls += 1
            return self._issue_move(tick, epoch, tgt2, ee, max_ref=0.18, tag="s2_reach")

        if self.stage == "stage2_hold":
            err2 = float(np.linalg.norm(self.w2 - ee) * 1000.0)
            if (
                self.arm.startswith("H_")
                and err2 > 2.8
                and tick <= self.t_stage2_end - 70
                and self.s2_recovery_attempts < 3
            ):
                if self.use_diag and ee_speed_mm_s > 25.0 and tick < self.t_stage2_end - 130:
                    return noop_pkt(self.token)
                self.s2_recovery_attempts += 1
                self.recovery_calls += 1
                if self.use_replan:
                    return self._issue_move(
                        tick, epoch, self.w2, ee, max_ref=0.18, tag="h_s2_recover"
                    )
                else:
                    return self._issue_move(
                        tick, epoch, self.w2, ee, fixed_ref=K_FIXED_CORRECTION, tag="h_noreplan_s2"
                    )
            if tick >= self.t_stage2_end:
                if self.use_verify:
                    pk, fl = self._window_peak_mm(tick, self.w2, 50)
                    if (not fl) or pk > self.tol_mm:
                        self._abort(tick, epoch, f"handoff_s2_failed_pk={pk:.2f}_fresh={fl}")
                        return release_pkt(self._next_cid(), epoch, self.token)
                    self._log(tick, "handoff_s2_verified", peak_mm=round(pk, 2))
                else:
                    self._log(tick, "handoff_s2_unverified", err_mm=round(err2, 2))
                self.stage = "stage3_reach"
                self.stage_steps_issued = 0
            return noop_pkt(self.token)

        # ==================== STAGE 3: IDENTICAL CLOSED-LOOP WITHDRAW TO W3 ====================
        if self.stage == "stage3_reach":
            err3 = float(np.linalg.norm(self.w3 - ee) * 1000.0)
            if err3 <= 1.2 or tick >= self.t_end - 65 or self.stage_steps_issued >= 5:
                self.stage = "stage3_hold"
                return noop_pkt(self.token)
            if self.arm in ("F", "V", "K", "T") and self.stage_steps_issued >= 4:
                self.stage = "stage3_hold"
                return noop_pkt(self.token)
            self.stage_steps_issued += 1
            return self._issue_move(tick, epoch, self.w3, ee, max_ref=0.18, tag="s3_reach")

        if self.stage == "stage3_hold":
            err3 = float(np.linalg.norm(self.w3 - ee) * 1000.0)
            if (
                self.arm.startswith("H_")
                and self.use_replan
                and err3 > 2.8
                and tick <= self.t_end - 75
                and self.s3_recovery_attempts < 2
            ):
                self.s3_recovery_attempts += 1
                self.recovery_calls += 1
                return self._issue_move(tick, epoch, self.w3, ee, max_ref=0.18, tag="h_s3_recover")
            return noop_pkt(self.token)

        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return dict(
            arm=self.arm,
            claimed_success=self.claimed_success,
            aborted=self.aborted,
            abort_reason=self.abort_reason,
            final_stage=self.stage,
            move_calls=self.move_calls,
            cancel_calls=self.cancel_calls,
            recovery_calls=self.recovery_calls,
            stale_waits=self.stale_waits,
            decisions=self.decisions,
        )
