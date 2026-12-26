"""Same-State Counterfactual Controller for R35-A2-CF (Single Intervention at First Table-B D3 Decision).

Strictly inherits frozen R34 `H1` (`A2PrefixScreenController`, ZERO parameter/threshold changes):
  - Pre-fork (`tick < fork_tick`, before first Table-B D3 decision): 100% bit-for-bit identical
    to `A2PrefixScreenController` and frozen `research/r34/policies34.py` (`H1`).
  - Shared immutable pre-decision FSM snapshot captured BEFORE any branch intervention (serialized
    to canonical UTF-8 JSON bytes and hashed immediately; zero mutable references retained!).
  - Single intervention at the FIRST Table-B D3 decision ONLY (`intervention_applied == False`):
      * `orig_H1`: ZERO intervention — executes unmodified frozen `H1` (`permit_ARM` on in-domain,
        natural `refuse_HOLD` on out-of-domain with original 120-step short HOLD).
      * `HOLD`: forces refusal `OP_RELEASE` (paired with plant `R35A_EXTEND_HOLD=1` -> 44 s window).
      * `ARM`: ONLY permitted on `in_domain` (`03, 04, 13, 21`; raises `ValueError` if attempted on
        `out_of_domain`!). Forces initial `REGRASP_B_OPEN` (arm-only), increments `recovery_attempts`,
        then returns 100% to frozen `H1`. Matches `orig_H1` bit-for-bit on `in_domain`!
      * `BASE`: forces initial `base_reposition` walk to `_dock_for_target(obj_xy, station_b_yaw)` ->
        `REGRASP_B_OPEN`, bypassing ONLY that single D3 time veto on `out_of_domain`, increments
        `recovery_attempts` and `base_reposition_count`, then returns 100% to frozen `H1`.
  - Records post-fork `CHECK_ALIGN_B` re-entry, secondary base repositioning, and distinguishes
    `initial_arm_choice` from `arm_only_throughout`!
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np

R35A_DIR = Path(__file__).resolve().parents[1]
A2_DIR = R35A_DIR / "a2"
for _p in (R35A_DIR, A2_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from common35a import noop_pkt, unpack_feed  # noqa: E402
from policy_a2 import (  # noqa: E402
    H_ARM_BORDER_DX,
    H_ARM_BORDER_DY,
    T_RECOVER_TABLE_B_ARM_G1,
    T_RECOVER_TABLE_B_BASE_G1,
    A2PrefixScreenController,
    _body_rel_xy,
)


class A2CounterfactualController(A2PrefixScreenController):
    """Frozen R34 H1 controller with strictly one same-state counterfactual intervention at Table-B D3."""

    def __init__(self, public_cfg: dict[str, Any], token: int) -> None:
        branch = str(public_cfg["branch"])
        if branch not in ("orig_H1", "HOLD", "ARM", "BASE"):
            raise ValueError(f"Unsupported R35-A2-CF branch: {branch}")
        super().__init__({**public_cfg, "arm": "H1", "prefix_screen_mode": False}, token)
        self.branch = branch
        self.intervention_applied = False
        self.intervention_tick: int | None = None
        self.intervention_action: str | None = None

        # Post-fork behavioral telemetry (for reporting secondary CHECK_ALIGN_B walks & arm-only distinction)
        self.reentered_check_align_b = False
        self.post_fork_check_align_b_choices: list[str] = []
        self.post_fork_walk_tags: list[str] = []
        self.secondary_base_reposition = False

    def _start_walk(
        self,
        f: dict[str, Any],
        dest_xy: np.ndarray,
        dest_yaw: float,
        next_phase: str,
        is_carry: bool,
        tag: str,
    ) -> None:
        if self.decision_point_reached:
            self.post_fork_walk_tags.append(tag)
            if tag == "reposition_b":
                self.secondary_base_reposition = True
        super()._start_walk(f, dest_xy, dest_yaw, next_phase, is_carry, tag)

    def _decide(self, tick: int, point: str, choice: str, **meta: Any) -> None:
        if self.decision_point_reached and point == "D1_station_b":
            self.reentered_check_align_b = True
            self.post_fork_check_align_b_choices.append(choice)
        super()._decide(tick, point, choice, **meta)

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        t_rem_s = max(0.0, (self.duration_ticks - t) * 0.01)
        epoch = f["epoch"]
        obj = f["obj_pos"]
        obj_spd = float(np.linalg.norm(f["obj_vel"]))
        stale = float(f["sim_t"] - f["obs_t"]) > 0.025

        # Delegate EVERYTHING except the exact first Table-B D3 decision in VERIFY_TERMINAL!
        if (
            self.phase == "VERIFY_TERMINAL"
            and not self.decision_point_reached
            and not stale
            and not (self.freeze_task_tick > 0 and t > self.freeze_task_tick)
        ):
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
                return super().step(row)

            if (f["obj_support"] & 2) != 0 or obj[2] < 0.45:
                return super().step(row)

            if self._on_table(obj, f["obj_support"], 4, self.table_b_bounds):
                # SHARED IMMUTABLE PRE-DECISION HOOK (identical across orig_H1 / HOLD / ARM / BASE!)
                self.decision_point_reached = True
                self.fork_tick_actual = int(t)
                self.fork_snapshot_bytes, self.fork_snapshot_sha256 = (
                    self._capture_immutable_pre_decision_snapshot(f)
                )
                self.fork_record = self._evaluate_frozen_h1_on_shadow_copy(f, t_rem_s)
                self.fork_record["fsm_snapshot_sha256"] = self.fork_snapshot_sha256
                self.fork_record["fsm_snapshot_bytes_len"] = len(self.fork_snapshot_bytes)

                if self.freeze_task_tick > 0 and t >= self.freeze_task_tick:
                    return noop_pkt(self.token)

                # ---- Branch 1: orig_H1 (ZERO intervention — verbatim frozen H1!) ----
                if self.branch == "orig_H1":
                    self.intervention_tick = int(t)
                    self.intervention_action = str(self.fork_record["h1_natural_action"])
                    dx_b, dy_b = _body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
                    needs_base = (
                        abs(dy_b) > H_ARM_BORDER_DY
                        or dx_b < H_ARM_BORDER_DX[0]
                        or dx_b > H_ARM_BORDER_DX[1]
                    )
                    t_need = T_RECOVER_TABLE_B_BASE_G1 if needs_base else T_RECOVER_TABLE_B_ARM_G1
                    if t_rem_s < t_need:
                        return self._abort_hold(
                            t,
                            epoch,
                            "unrecoverable_time_infeasible_b",
                            t_rem_s=round(t_rem_s, 2),
                            t_need=t_need,
                            xy_err_mm=round(xy_err_mm, 2),
                        )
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

                # ---- Branch 2: HOLD (single refusal intervention; paired with plant R35A_EXTEND_HOLD=1) ----
                if self.branch == "HOLD":
                    self.intervention_applied = True
                    self.intervention_tick = int(t)
                    self.intervention_action = "HOLD"
                    return self._abort_hold(
                        t,
                        epoch,
                        "counterfactual_forced_hold",
                        t_rem_s=round(t_rem_s, 2),
                        xy_err_mm=round(xy_err_mm, 2),
                    )

                # ---- Branch 3: ARM (HARD PROHIBITION on out_of_domain!) ----
                if self.branch == "ARM":
                    if self.fork_record["domain_class"] != "in_domain":
                        raise ValueError(
                            f"HARD PROHIBITION: ARM requested on non-in_domain state "
                            f"(domain_class={self.fork_record['domain_class']}, tick={t})"
                        )
                    self.intervention_applied = True
                    self.intervention_tick = int(t)
                    self.intervention_action = "ARM"
                    if self.recovery_attempts < self.max_recoveries:
                        self.recovery_attempts += 1
                        self.recovery_actions += 1
                        self.grasp_xy = obj[:2].copy()
                        self.grasp_z = self._choose_grasp_z(f)
                        self.place_xy = self.active_slot_b_xy.copy()
                        self._decide(
                            t,
                            "D3_cf_intervention",
                            "forced_arm",
                            t_rem_s=round(t_rem_s, 2),
                        )
                        self._go("REGRASP_B_OPEN", t)
                        return noop_pkt(self.token)
                    return self._abort_hold(
                        t, epoch, "unrecoverable_verify_exhausted", t_rem_s=round(t_rem_s, 2)
                    )

                # ---- Branch 4: BASE (single intervention bypassing ONLY this D3 time veto if out_of_domain) ----
                if self.branch == "BASE":
                    self.intervention_applied = True
                    self.intervention_tick = int(t)
                    self.intervention_action = "BASE"
                    if self.recovery_attempts < self.max_recoveries:
                        self.recovery_attempts += 1
                        self.recovery_actions += 1
                        self.base_reposition_count += 1
                        self.grasp_xy = obj[:2].copy()
                        self.grasp_z = self._choose_grasp_z(f)
                        self.place_xy = self.active_slot_b_xy.copy()
                        self._decide(
                            t,
                            "D3_cf_intervention",
                            "forced_base",
                            t_rem_s=round(t_rem_s, 2),
                            domain_class=self.fork_record["domain_class"],
                        )
                        dock_b = self._dock_for_target(self.grasp_xy, self.station_b_yaw)
                        self._start_walk(
                            f,
                            dock_b,
                            self.station_b_yaw,
                            next_phase="REGRASP_B_OPEN",
                            is_carry=False,
                            tag="reposition_nudge_b",
                        )
                        return noop_pkt(self.token)
                    return self._abort_hold(
                        t, epoch, "unrecoverable_verify_exhausted", t_rem_s=round(t_rem_s, 2)
                    )

        return super().step(row)

    def summary(self) -> dict[str, Any]:
        base = super().summary()
        initial_was_arm = self.branch == "ARM" or (
            self.branch == "orig_H1"
            and self.fork_record is not None
            and self.fork_record.get("h1_natural_action") == "permit_ARM"
        )
        base.update(
            {
                "branch": self.branch,
                "intervention_applied": self.intervention_applied,
                "intervention_tick": self.intervention_tick,
                "intervention_action": self.intervention_action,
                "reentered_check_align_b": self.reentered_check_align_b,
                "post_fork_check_align_b_choices": self.post_fork_check_align_b_choices,
                "post_fork_walk_tags": self.post_fork_walk_tags,
                "post_fork_walk_count": len(self.post_fork_walk_tags),
                "secondary_base_reposition": self.secondary_base_reposition,
                "arm_only_throughout": bool(initial_was_arm and len(self.post_fork_walk_tags) == 0),
            }
        )
        return base
