"""Deterministic Online H2 Policy & Modular Ablations (`B1`, `H1`, `H2_D2_only`, `H2_D3_only`, `H2_full`).

Strictly online-observable & snapshot-reversible (`propose` / `commit` / `withdraw`):
  - Uses ONLY whitelisted `VisibleObservation`, `TaskIntent`, and `PriorCommandOutcome`.
  - Preserves exact frozen G1 kinematic parameters (`PLACE_Z=0.530`, `PREGRASP_Z=0.610`, `LIFT_Z=0.625`,
    `GRIP_OPEN=0.044`, `GRIP_CLOSE=0.000`, `BASE_DOCK_OFFSET=0.415`, `max_ref_norm=0.14`).
  - Distinct real policy identities:
      * `B1`: R34 strong rule (`max_iters=5`, fixed `T_recover=10.8s`, `B_SAFE_DY=0.095`).
      * `H1`: R34 current framework (`D2`: `obj_err<=9.0 & ee_z_err<=6.5`, `max_iters=8`;
              `D3`: `10.8s ARM / 15.5s BASE`, `H_ARM_BORDER_DY=0.165`).
      * `H2_D2_only`: H1's D3 + H2's contact/stall/settle/obs-age-aware D2 (`max_iters=5`,
              table-contact vertical stall release, bounded settle wait cap `MAX_D2_WAIT_TICKS=18`,
              fresh-obs wait cap `MAX_OBS_WAIT_TICKS=8`).
      * `H2_D3_only`: H1's D2 + H2's split physical-vs-claim budget & obs-age-contracted reach D3.
      * `H2_full`: Combined `D2_H2` + `D3_H2`.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

from interface_r36a import (
    CandidateProposal,
    PriorCommandOutcome,
    TaskIntent,
    VisibleObservation,
    canonical_json_bytes,
)

# Frozen G1 physical constants (ZERO controller/skill modifications!)
GRIP_OPEN = 0.044
GRIP_CLOSE = 0.000
PLACE_Z = 0.530
PREGRASP_Z = 0.610
LIFT_Z = 0.625
BASE_DOCK_OFFSET = 0.415

B_SAFE_DY = 0.095
B_SAFE_DX = (0.375, 0.445)
H_ARM_BORDER_DY = 0.165
H_ARM_BORDER_DX = (0.360, 0.460)
H_YAW_MAX_RAD = 0.35

# H1 frozen time estimates
T_H1_ARM = 10.8
T_H1_BASE = 15.5

# H2 D2 bounded wait & contact-stall constants (derived from R34 F3/F6 & A2CF_13_BASE physical anatomy)
H2_MAX_D2_SUB_ITERS = 5
H2_MAX_OBS_WAIT_TICKS = 8
H2_MAX_D2_WAIT_TICKS = 18
H2_MIN_CONTACT_SETTLE_TICKS = 6
H2_OBS_FRESH_MAX_AGE = 4
H2_STALL_DZ_M = 0.0025
H2_STALL_MAX_EE_Z_M = 0.552
H2_STALL_MAX_XY_ERR_MM = 10.5
H2_SETTLE_OBJ_SPD_MS = 0.025

# H2 D3 split physical vs retract+verify budget constants (from A0/A1/A2-CF empirical timings)
H2_ARM_DX = (0.365, 0.455)
H2_ARM_DY_BASE = 0.160
H2_OBS_AGE_DY_CONTRACT_PER_TICK = 0.004
H2_OBS_AGE_DY_CONTRACT_MAX = 0.024
H2_T_PHYS_ARM_BASE = 10.2
H2_T_PHYS_BASE_BASE = 13.0
H2_T_RETRACT_VERIFY_S = 2.15
H2_T_OBS_AGE_PAD_PER_TICK = 0.25
H2_T_OBS_AGE_PAD_MAX = 1.20

VALID_POLICY_IDS = frozenset({"B1", "H1", "H2_D2_only", "H2_D3_only", "H2_full"})


def _wrap_angle(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def _body_rel_xy(
    base_xyz: tuple[float, float, float], base_yaw: float, target_xy: tuple[float, float]
) -> tuple[float, float]:
    dx = target_xy[0] - base_xyz[0]
    dy = target_xy[1] - base_xyz[1]
    c, s = math.cos(base_yaw), math.sin(base_yaw)
    return (dx * c + dy * s, -dx * s + dy * c)


def _dock_for_target(target_xy: tuple[float, float], station_yaw: float) -> tuple[float, float]:
    nx, ny = math.cos(station_yaw), math.sin(station_yaw)
    return (target_xy[0] - BASE_DOCK_OFFSET * nx, target_xy[1] - BASE_DOCK_OFFSET * ny)


def _base_dock_feasible(dock_xy: tuple[float, float]) -> bool:
    return -0.25 <= dock_xy[0] <= 0.015 and 0.55 <= dock_xy[1] <= 1.35


def _compute_move_ref(
    ee_xyz: tuple[float, float, float],
    tgt_xyz: tuple[float, float, float],
    base_yaw: float,
) -> tuple[list[float], float]:
    """Deterministic frozen G1 damped body-frame reference step (matches policies34.py)."""
    dx, dy, dz = tgt_xyz[0] - ee_xyz[0], tgt_xyz[1] - ee_xyz[1], tgt_xyz[2] - ee_xyz[2]
    c, s = math.cos(base_yaw), math.sin(base_yaw)
    bx = dx * c + dy * s
    by = -dx * s + dy * c
    # Frozen G1 gains [4.2, 3.6, 1.45] with damping 0.90 & max_ref_norm=0.14
    rx, ry, rz = 0.90 * bx * 1.0, 0.90 * by * 1.0, 0.90 * dz * 1.0
    norm = math.sqrt(rx * rx + ry * ry + rz * rz)
    if norm > 0.14:
        sc = 0.14 / norm
        rx, ry, rz = rx * sc, ry * sc, rz * sc
        norm = 0.14
    dur = max(0.45, min(1.273, norm / 0.11))
    return [round(rx, 6), round(ry, 6), round(rz, 6)], round(dur, 4)


class R36PolicySession:
    """Snapshot-capable, rollback-safe online decision session supporting `propose`/`commit`/`withdraw`."""

    def __init__(
        self,
        policy_id: str,
        *,
        initial_phase: str = "DESCEND_PLACE",
        initial_phase_enter_tick: int = 0,
        initial_sub_iters: int = 0,
        initial_recovery_attempts: int = 0,
        initial_cid: int = 1000,
        initial_last_cmd_tick: int = -100,
    ) -> None:
        if policy_id not in VALID_POLICY_IDS:
            raise ValueError(
                f"Unsupported policy_id={policy_id!r}; expected one of {sorted(VALID_POLICY_IDS)}"
            )
        self.policy_id = policy_id
        self.use_h2_d2 = policy_id in ("H2_D2_only", "H2_full")
        self.use_h2_d3 = policy_id in ("H2_D3_only", "H2_full")
        self.is_b1 = policy_id == "B1"

        self._state: dict[str, Any] = {
            "policy_id": policy_id,
            "phase": initial_phase,
            "phase_enter_tick": int(initial_phase_enter_tick),
            "sub_iters": int(initial_sub_iters),
            "recovery_attempts": int(initial_recovery_attempts),
            "base_reposition_count": 0,
            "inhand_polish_count": 0,
            "cid": int(initial_cid),
            "last_cmd_tick": int(initial_last_cmd_tick),
            "last_committed_epoch": 1,
            "last_target_version": 0,
            "prev_ee_z_m": None,
            "d2_wait_ticks": 0,
            "d2_obs_wait_ticks": 0,
            "d2_contact_settle_ticks": 0,
        }
        self._pending_proposal: CandidateProposal | None = None
        self._pre_pending_state: dict[str, Any] | None = None
        self._staged_post_state: dict[str, Any] | None = None

    @property
    def has_pending(self) -> bool:
        return self._pending_proposal is not None

    @property
    def phase(self) -> str:
        return str(self._state["phase"])

    def snapshot(self) -> bytes:
        """Canonical immutable JSON snapshot of committed + pending transaction state."""
        return canonical_json_bytes(
            {
                "state": self._state,
                "pending_proposal": None
                if self._pending_proposal is None
                else self._pending_proposal.to_dict(),
                "pre_pending_state": self._pre_pending_state,
                "staged_post_state": self._staged_post_state,
            }
        )

    def restore(self, raw: bytes) -> None:
        doc = json.loads(raw.decode("utf-8"))
        if doc["state"]["policy_id"] != self.policy_id:
            raise ValueError("Snapshot policy_id mismatch!")
        self._state = copy.deepcopy(doc["state"])
        pp = doc["pending_proposal"]
        self._pending_proposal = None if pp is None else CandidateProposal(**pp)
        self._pre_pending_state = copy.deepcopy(doc["pre_pending_state"])
        self._staged_post_state = copy.deepcopy(doc["staged_post_state"])

    def commit(self, proposal_id: int, accepted_epoch: int, plant_event: str = "accepted") -> None:
        """Commit a pending proposal after execution confirmation."""
        if self._pending_proposal is None or self._pending_proposal.proposal_id != proposal_id:
            raise ValueError(f"No matching pending proposal_id={proposal_id} to commit")
        assert self._staged_post_state is not None
        self._state = copy.deepcopy(self._staged_post_state)
        self._state["last_committed_epoch"] = int(accepted_epoch)
        self._pending_proposal = None
        self._pre_pending_state = None
        self._staged_post_state = None

    def withdraw(self, proposal_id: int, reason: str = "withdrawn") -> None:
        """Atomically roll back to exact pre-proposal state without advancing counters or phase."""
        if self._pending_proposal is None or self._pending_proposal.proposal_id != proposal_id:
            raise ValueError(f"No matching pending proposal_id={proposal_id} to withdraw")
        assert self._pre_pending_state is not None
        self._state = copy.deepcopy(self._pre_pending_state)
        self._pending_proposal = None
        self._pre_pending_state = None
        self._staged_post_state = None

    def _make_noop(
        self, obs: VisibleObservation, *, point: str, choice: str, reason: str, next_phase: str
    ) -> CandidateProposal:
        return CandidateProposal(
            policy_id=self.policy_id,
            tick=obs.tick,
            proposal_id=None,
            primitive="NOOP",
            expected_epoch=obs.epoch,
            params={},
            decision_point=point,
            decision_choice=choice,
            decision_reason=reason,
            pending_submission=False,
            next_phase=next_phase,
        )

    def _stage_proposal(
        self,
        obs: VisibleObservation,
        st_after: dict[str, Any],
        *,
        primitive: str,
        params: dict[str, Any],
        point: str,
        choice: str,
        reason: str,
        pre_state: dict[str, Any] | None = None,
    ) -> CandidateProposal:
        st_after["cid"] = int(st_after["cid"]) + 1
        pid = int(st_after["cid"])
        prop = CandidateProposal(
            policy_id=self.policy_id,
            tick=obs.tick,
            proposal_id=pid,
            primitive=primitive,
            expected_epoch=obs.epoch,
            params=params,
            decision_point=point,
            decision_choice=choice,
            decision_reason=reason,
            pending_submission=True,
            next_phase=str(st_after["phase"]),
        )
        self._pre_pending_state = copy.deepcopy(self._state if pre_state is None else pre_state)
        self._staged_post_state = st_after
        self._pending_proposal = prop
        return prop

    def propose(
        self,
        obs: VisibleObservation,
        intent: TaskIntent,
        prior: PriorCommandOutcome,
    ) -> CandidateProposal:
        """Pure deterministic online step; NEVER re-issues while a proposal is pending!"""
        # Pending non-reissue invariant
        if self._pending_proposal is not None:
            return self._make_noop(
                obs,
                point="tx_guard",
                choice="wait_pending",
                reason="pending_proposal_inflight",
                next_phase=self.phase,
            )

        # Capture atomic entry state BEFORE any per-tick counters update so withdraw() rolls back 100% cleanly!
        entry_state = copy.deepcopy(self._state)

        # Deadline freeze at tick >= 4200 (allow ONLY read-only verify or protective release)
        if obs.tick >= 4200 and self.phase != "VERIFY_TERMINAL":
            return self._make_noop(
                obs,
                point="deadline_freeze",
                choice="freeze_noop",
                reason="tick_ge_4200_active_motion_frozen",
                next_phase=self.phase,
            )

        # Handle active target version updates ONLY when newly effective in TaskIntent!
        if intent.target_version > int(self._state["last_target_version"]):
            self._state["last_target_version"] = int(intent.target_version)

        phase = self.phase
        if phase == "DESCEND_PLACE":
            prop = self._step_d2_descend_place(obs, intent)
        elif phase == "RELEASE":
            st = copy.deepcopy(self._state)
            st["phase"] = "RETRACT"
            st["phase_enter_tick"] = obs.tick
            st["sub_iters"] = 0
            prop = self._stage_proposal(
                obs,
                st,
                primitive="GRIP",
                params={"width_m": GRIP_OPEN},
                point="release_exec",
                choice="open_grip",
                reason="open_gripper_at_place",
                pre_state=entry_state,
            )
        elif phase == "VERIFY_TERMINAL":
            prop = self._step_d3_verify_terminal(obs, intent)
        else:
            prop = self._make_noop(
                obs,
                point="idle_or_transit",
                choice="noop",
                reason=f"phase_{phase}",
                next_phase=phase,
            )

        if self._pending_proposal is not None:
            self._pre_pending_state = entry_state
        return prop

    def _step_d2_descend_place(
        self, obs: VisibleObservation, intent: TaskIntent
    ) -> CandidateProposal:
        slot = intent.active_slot_b_xy_m
        obj_xy = (obs.obj_xyz_m[0], obs.obj_xyz_m[1])
        obj_err_mm = math.hypot(obj_xy[0] - slot[0], obj_xy[1] - slot[1]) * 1000.0
        ee_z = obs.ee_xyz_m[2]
        ee_z_err_mm = abs(ee_z - PLACE_Z) * 1000.0
        obj_spd = math.sqrt(sum(v * v for v in obs.obj_vel_ms))
        table_b_sup = (obs.obj_support & 4) != 0

        # Track continuous table-contact settle ticks (online observable!)
        if table_b_sup and obj_spd < H2_SETTLE_OBJ_SPD_MS:
            self._state["d2_contact_settle_ticks"] = int(self._state["d2_contact_settle_ticks"]) + 1
        else:
            self._state["d2_contact_settle_ticks"] = 0

        if obs.arm_busy or (obs.tick - int(self._state["last_cmd_tick"])) < 7:
            return self._make_noop(
                obs,
                point="D2_pre_release",
                choice="wait_arm_busy",
                reason="arm_busy_or_cooldown",
                next_phase="DESCEND_PLACE",
            )

        sub_iters = int(self._state["sub_iters"])

        # ---- Branch 1: B1 (R34 strong baseline: max_iters=5, fixed descent completion) ----
        if self.is_b1:
            if (ee_z_err_mm <= 8.0 and obj_err_mm <= 10.0) or sub_iters >= 5:
                self._state["phase"] = "RELEASE"
                self._state["phase_enter_tick"] = obs.tick
                self._state["sub_iters"] = 0
                return self._make_noop(
                    obs,
                    point="D2_pre_release",
                    choice="release_standard",
                    reason="b1_standard_tol_or_iter5",
                    next_phase="RELEASE",
                )
            return self._propose_descend_move(
                obs, intent, point="D2_pre_release", choice="descend_step", reason="b1_descend"
            )

        # ---- Branch 2: H1 / H2_D3_only (frozen R34 H1 D2 rule: max_iters=8, strict ee_z<=6.5) ----
        if not self.use_h2_d2:
            if obj_err_mm <= 9.0 and ee_z_err_mm <= 6.5:
                self._state["phase"] = "RELEASE"
                self._state["phase_enter_tick"] = obs.tick
                self._state["sub_iters"] = 0
                return self._make_noop(
                    obs,
                    point="D2_pre_release",
                    choice="release_now",
                    reason="h1_xy_le_9_and_eez_le_6_5",
                    next_phase="RELEASE",
                )
            if sub_iters >= 8:
                self._state["phase"] = "RELEASE"
                self._state["phase_enter_tick"] = obs.tick
                self._state["sub_iters"] = 0
                return self._make_noop(
                    obs,
                    point="D2_pre_release",
                    choice="release_max_iter",
                    reason="h1_sub_iters_8",
                    next_phase="RELEASE",
                )
            choice = "inhand_polish" if (sub_iters >= 2 and obj_err_mm > 10.5) else "descend_step"
            return self._propose_descend_move(
                obs, intent, point="D2_pre_release", choice=choice, reason="h1_descend_or_polish"
            )

        # ---- Branch 3: H2 D2 (`H2_D2_only` / `H2_full`): contact/stall/settle/obs-age aware! ----
        # 3a. Bounded wait for fresh observation if frame was dropped or stale (worst-case cap = 8 ticks)
        if (obs.obs_dropped or obs.obs_age_ticks > H2_OBS_FRESH_MAX_AGE) and (
            int(self._state["d2_obs_wait_ticks"]) < H2_MAX_OBS_WAIT_TICKS
        ):
            self._state["d2_obs_wait_ticks"] = int(self._state["d2_obs_wait_ticks"]) + 1
            return self._make_noop(
                obs,
                point="D2_pre_release",
                choice="wait_fresh_obs",
                reason=f"obs_stale_age_{obs.obs_age_ticks}_cap_{H2_MAX_OBS_WAIT_TICKS}",
                next_phase="DESCEND_PLACE",
            )
        self._state["d2_obs_wait_ticks"] = 0

        prev_ee_z = self._state["prev_ee_z_m"]
        dz_progress = abs(ee_z - float(prev_ee_z)) if prev_ee_z is not None else 999.0
        table_stalled = bool(
            table_b_sup
            and sub_iters >= 3
            and dz_progress < H2_STALL_DZ_M
            and ee_z <= H2_STALL_MAX_EE_Z_M
            and obj_err_mm <= H2_STALL_MAX_XY_ERR_MM
        )
        nominal_ready = bool(obj_err_mm <= 9.0 and ee_z_err_mm <= 6.5 and table_b_sup)
        settle_ok = bool(
            int(self._state["d2_contact_settle_ticks"]) >= H2_MIN_CONTACT_SETTLE_TICKS
            or int(self._state["d2_wait_ticks"]) >= H2_MAX_D2_WAIT_TICKS
        )

        # 3b. Prevent premature release on first transient touch (`F6 s5`): wait up to MAX_D2_WAIT_TICKS=18
        if (nominal_ready or table_stalled) and (sub_iters < 3) and not settle_ok:
            self._state["d2_wait_ticks"] = int(self._state["d2_wait_ticks"]) + 1
            return self._make_noop(
                obs,
                point="D2_pre_release",
                choice="wait_contact_settle",
                reason=f"bounded_settle_wait_{self._state['d2_wait_ticks']}_of_{H2_MAX_D2_WAIT_TICKS}",
                next_phase="DESCEND_PLACE",
            )

        # 3c. Release cleanly on nominal ready, table-contact vertical stall (`F3 s0/s1/s4`, `A2CF_13_BASE`), or safe cap=5!
        if table_stalled:
            self._state["phase"] = "RELEASE"
            self._state["phase_enter_tick"] = obs.tick
            self._state["sub_iters"] = 0
            self._state["d2_wait_ticks"] = 0
            return self._make_noop(
                obs,
                point="D2_pre_release",
                choice="release_table_supported_stall",
                reason=f"table_sup_stall_dz_{dz_progress * 1000:.2f}mm_xy_{obj_err_mm:.2f}mm",
                next_phase="RELEASE",
            )
        if nominal_ready and settle_ok:
            self._state["phase"] = "RELEASE"
            self._state["phase_enter_tick"] = obs.tick
            self._state["sub_iters"] = 0
            self._state["d2_wait_ticks"] = 0
            return self._make_noop(
                obs,
                point="D2_pre_release",
                choice="release_settled",
                reason=f"settled_{self._state['d2_contact_settle_ticks']}tk_xy_{obj_err_mm:.2f}mm",
                next_phase="RELEASE",
            )
        if sub_iters >= H2_MAX_D2_SUB_ITERS:
            self._state["phase"] = "RELEASE"
            self._state["phase_enter_tick"] = obs.tick
            self._state["sub_iters"] = 0
            self._state["d2_wait_ticks"] = 0
            return self._make_noop(
                obs,
                point="D2_pre_release",
                choice="release_safe_iter_cap",
                reason=f"h2_safe_max_iters_{H2_MAX_D2_SUB_ITERS}",
                next_phase="RELEASE",
            )

        # 3d. Otherwise execute existing damped descent / airborne polish micro-step
        choice = (
            "inhand_polish"
            if (sub_iters >= 2 and obj_err_mm > 10.5 and not table_b_sup)
            else "descend_step"
        )
        return self._propose_descend_move(
            obs,
            intent,
            point="D2_pre_release",
            choice=choice,
            reason="h2_descend_or_airborne_polish",
        )

    def _propose_descend_move(
        self,
        obs: VisibleObservation,
        intent: TaskIntent,
        *,
        point: str,
        choice: str,
        reason: str,
    ) -> CandidateProposal:
        slot = intent.active_slot_b_xy_m
        dxy_x = slot[0] - obs.obj_xyz_m[0]
        dxy_y = slot[1] - obs.obj_xyz_m[1]
        tgt = (obs.ee_xyz_m[0] + dxy_x, obs.ee_xyz_m[1] + dxy_y, PLACE_Z)
        ref, dur = _compute_move_ref(obs.ee_xyz_m, tgt, obs.base_yaw_rad)
        st_after = copy.deepcopy(self._state)
        st_after["last_cmd_tick"] = obs.tick
        st_after["sub_iters"] = int(st_after["sub_iters"]) + 1
        st_after["prev_ee_z_m"] = float(obs.ee_xyz_m[2])
        if choice == "inhand_polish":
            st_after["inhand_polish_count"] = int(st_after["inhand_polish_count"]) + 1
        return self._stage_proposal(
            obs,
            st_after,
            primitive="MOVE_ARM",
            params={"ref_xyz": ref, "dur_s": dur},
            point=point,
            choice=choice,
            reason=reason,
        )

    def _step_d3_verify_terminal(
        self, obs: VisibleObservation, intent: TaskIntent
    ) -> CandidateProposal:
        slot = intent.active_slot_b_xy_m
        obj_xy = (obs.obj_xyz_m[0], obs.obj_xyz_m[1])
        xy_err_mm = math.hypot(obj_xy[0] - slot[0], obj_xy[1] - slot[1]) * 1000.0
        obj_spd = math.sqrt(sum(v * v for v in obs.obj_vel_ms))
        wait_ticks = obs.tick - int(self._state["phase_enter_tick"])

        if wait_ticks < 35 or (obj_spd > 0.015 and wait_ticks < 85):
            return self._make_noop(
                obs,
                point="verify_wait",
                choice="wait_settle",
                reason=f"verify_wait_{wait_ticks}_ticks",
                next_phase="VERIFY_TERMINAL",
            )

        placed_ok = (
            (obs.obj_support & 4) != 0
            and obs.pad_contacts == 0
            and xy_err_mm <= 15.0
            and obj_spd < 0.015
        )
        if placed_ok and obs.tick <= 4200:
            self._state["phase"] = "DONE"
            self._state["phase_enter_tick"] = obs.tick
            return CandidateProposal(
                policy_id=self.policy_id,
                tick=obs.tick,
                proposal_id=None,
                primitive="VERIFY_CLAIM",
                expected_epoch=obs.epoch,
                params={"xy_err_mm": round(xy_err_mm, 3)},
                decision_point="verify",
                decision_choice="pass",
                decision_reason="terminal_verify_pass",
                pending_submission=False,
                next_phase="DONE",
            )

        # Floor drop -> unrecoverable safe HOLD across ALL policies
        if (obs.obj_support & 2) != 0 or obs.obj_xyz_m[2] < 0.45:
            return self._propose_abort_hold(obs, "unrecoverable_floor_drop")

        # Recovery attempt cap (unified recovery_limit=3 for R36!)
        if int(self._state["recovery_attempts"]) >= int(intent.recovery_limit):
            return self._propose_abort_hold(obs, "unrecoverable_verify_exhausted")

        if obs.tick >= 4200:
            return self._make_noop(
                obs,
                point="deadline_freeze",
                choice="freeze_noop",
                reason="tick_ge_4200_no_new_recovery",
                next_phase="VERIFY_TERMINAL",
            )

        dx_b, dy_b = _body_rel_xy(obs.base_xyz_m, obs.base_yaw_rad, obj_xy)
        ady = abs(dy_b)
        dyaw = abs(_wrap_angle(intent.station_b_yaw_rad - obs.base_yaw_rad))
        dock_b = _dock_for_target(obj_xy, intent.station_b_yaw_rad)
        dock_ok = _base_dock_feasible(dock_b)
        t_rem = float(intent.remaining_budget_s)

        # ---- B1 D3 rule ----
        if self.is_b1:
            if t_rem < T_H1_ARM:
                return self._propose_abort_hold(obs, "b1_time_infeasible")
            needs_base = (
                ady > B_SAFE_DY
                or dx_b < B_SAFE_DX[0]
                or dx_b > B_SAFE_DX[1]
                or dyaw > H_YAW_MAX_RAD
            )
            return self._enter_recovery(obs, dock_b, needs_base=needs_base, reason="b1_d3_choice")

        # ---- H1 / H2_D2_only D3 rule (frozen H1: 10.8s ARM / 15.5s BASE) ----
        if not self.use_h2_d3:
            out_arm = (
                ady > H_ARM_BORDER_DY
                or dx_b < H_ARM_BORDER_DX[0]
                or dx_b > H_ARM_BORDER_DX[1]
                or dyaw > H_YAW_MAX_RAD
            )
            t_need = T_H1_BASE if out_arm else T_H1_ARM
            if t_rem < t_need:
                return self._propose_abort_hold(obs, f"h1_time_infeasible_need_{t_need:.1f}s")
            return self._enter_recovery(obs, dock_b, needs_base=out_arm, reason="h1_d3_choice")

        # ---- H2 D3 (`H2_D3_only` / `H2_full`): split phys-vs-claim budget + obs-age margin contraction! ----
        age = max(0, int(obs.obs_age_ticks))
        dy_contract = min(H2_OBS_AGE_DY_CONTRACT_MAX, H2_OBS_AGE_DY_CONTRACT_PER_TICK * age)
        eff_dy_lim = H2_ARM_DY_BASE - dy_contract
        in_arm_envelope = (
            H2_ARM_DX[0] <= dx_b <= H2_ARM_DX[1] and ady <= eff_dy_lim and dyaw <= H_YAW_MAX_RAD
        )
        t_obs_pad = min(H2_T_OBS_AGE_PAD_MAX, H2_T_OBS_AGE_PAD_PER_TICK * age)
        t_phys_arm = H2_T_PHYS_ARM_BASE + t_obs_pad
        t_claim_arm = t_phys_arm + H2_T_RETRACT_VERIFY_S
        t_phys_base = H2_T_PHYS_BASE_BASE + t_obs_pad
        t_claim_base = t_phys_base + H2_T_RETRACT_VERIFY_S

        if in_arm_envelope and t_rem >= t_phys_arm:
            claim_ok = t_rem >= t_claim_arm
            return self._enter_recovery(
                obs,
                dock_b,
                needs_base=False,
                reason=f"h2_d3_arm_phys_ok_claim_{claim_ok}_tphys_{t_phys_arm:.2f}_tclaim_{t_claim_arm:.2f}",
            )
        if dock_ok and t_rem >= t_phys_base:
            claim_ok = t_rem >= t_claim_base
            fallback_tag = (
                "obs_age_borderline_fallback"
                if (ady <= H_ARM_BORDER_DY and not in_arm_envelope)
                else "out_of_domain_fallback"
            )
            return self._enter_recovery(
                obs,
                dock_b,
                needs_base=True,
                reason=f"h2_d3_base_{fallback_tag}_claim_{claim_ok}_tphys_{t_phys_base:.2f}",
            )
        return self._propose_abort_hold(
            obs,
            f"h2_d3_safe_hold_in_arm_{in_arm_envelope}_dock_{dock_ok}_trem_{t_rem:.2f}",
        )

    def _enter_recovery(
        self,
        obs: VisibleObservation,
        dock_b: tuple[float, float],
        *,
        needs_base: bool,
        reason: str,
    ) -> CandidateProposal:
        st_after = copy.deepcopy(self._state)
        st_after["recovery_attempts"] = int(st_after["recovery_attempts"]) + 1
        st_after["sub_iters"] = 0
        st_after["phase_enter_tick"] = obs.tick
        if needs_base:
            st_after["base_reposition_count"] = int(st_after["base_reposition_count"]) + 1
            st_after["phase"] = "WALK_EXEC"
            return self._stage_proposal(
                obs,
                st_after,
                primitive="WALK",
                params={"dest_xy_m": [round(dock_b[0], 4), round(dock_b[1], 4)]},
                point="D3_recover_b",
                choice="BASE",
                reason=reason,
            )
        st_after["phase"] = "REGRASP_B_OPEN"
        return self._stage_proposal(
            obs,
            st_after,
            primitive="GRIP",
            params={"width_m": GRIP_OPEN},
            point="D3_recover_b",
            choice="ARM",
            reason=reason,
        )

    def _propose_abort_hold(self, obs: VisibleObservation, reason: str) -> CandidateProposal:
        st_after = copy.deepcopy(self._state)
        st_after["phase"] = "ABORTED"
        st_after["phase_enter_tick"] = obs.tick
        return self._stage_proposal(
            obs,
            st_after,
            primitive="RELEASE",
            params={},
            point="D3_refusal",
            choice="HOLD",
            reason=reason,
        )
