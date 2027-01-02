"""Frozen R46-A6 single-factor post-relift Execution Harness policies: V, W_entry, LIFT_handoff.

Strictly preserves 100% frozen System0, RL, OCS2/MPC, MRT, WBC, PD, G1 skills, WG v2,
stance/docking/nose-backoff guards, vision noise/delay, R1, 42 s budget, authority, and terminal
scoring. Zero changes to Table A, regrasp early-close, release thresholds, RT/TV/MF, or speeds.

Three strictly isolated single-factor arms:
  - `V`           : Exact frozen R44Policy("V") baseline (0 interventions).
  - `W_entry`     : Tests the priority A6.2 phase-transition hypothesis on B-table post-relift
                    `CHECK_ALIGN_B -> PRE_PLACE` same-tick fall-through: when V emits the first
                    PRE_PLACE arm move (not base reposition), all native/nose/stance/deadline
                    guards explicitly allow, online confirmed close + relift context holds for
                    the active goal version/scope, and existing frozen W geometry
                    (`tcp_z >= 595 mm`, `xy_err <= 22 mm`) already holds -> emits
                    `phase="DESCEND_PLACE"` with `IDLE` without incrementing CID or polluting
                    pending/history.
  - `LIFT_handoff`: Standalone earlier alternative derived from A6.1 loss budget (locked on dev
                    R44 G2 before joining retro M/T): inside `REGRASP_B_LIFT`, ONLY AFTER at
                    least 1 confirmed active->idle upward lift command (`LiftStep`, keyed by
                    epoch/version/scope/phase_enter_tick/cid), when V proposes a further upward
                    polish command (`op==1, dz>0`), all native guards pass, and deployable visible
                    lift qualification ALREADY holds (`vis_pad==3`, `vis_sup==0`,
                    `vis_obj_z >= 580.0 mm`, `tcp_z >= 600.0 mm`, `0.0 <= vis_age_ms <= 50.0`)
                    -> emits `phase="CHECK_ALIGN_B"` with `IDLE` (next tick re-observes and runs
                    full native CHECK_ALIGN_B, nose guard, PD, and PRE_PLACE).
"""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r40 import grasp_verify
from research.r41a.stance_fix import stance_clear
from research.r42b import docking_guard
from research.r44.policy import DEADLINE_CMD_CUTOFF_TICK, R44Policy
from rua.harness.mobile import IDLE

R46A6_ARMS = ("V", "W_entry", "LIFT_handoff")

# Frozen unrounded W_entry constants (strictly reuse R40 grasp_verify + R42B docking_guard)
W_ENTRY_MIN_TCP_Z_MM = 595.0
W_ENTRY_MAX_XY_ERR_MM = 22.0
W_ENTRY_MIN_NOSE_CONS_MM = max(
    docking_guard.CHECK_ALIGN_MIN_CONS_MM, docking_guard.PRE_ARM_MIN_CONS_MM
)

# Frozen unrounded LIFT_handoff constants (derived & locked on dev_r44_g2 only)
LIFT_HANDOFF_MIN_COMPLETED_CMDS = 1
LIFT_HANDOFF_MIN_VIS_OBJ_Z_MM = 580.0
LIFT_HANDOFF_MIN_TCP_Z_MM = 600.0
LIFT_HANDOFF_REQ_VIS_PAD = 3
LIFT_HANDOFF_REQ_VIS_SUP = 0
LIFT_HANDOFF_MIN_VIS_AGE_MS = 0.0
LIFT_HANDOFF_MAX_VIS_AGE_MS = 50.0


@dataclass(frozen=True)
class LiftStep:
    """Dedicated REGRASP_B_LIFT command execution record (never reuses sub_iters or regrasp lists)."""

    cid: int
    epoch: int
    version: int
    scope: tuple[Any, ...]
    phase_enter_tick: int
    proposal_tick: int
    write_tick: int
    send_ns: int
    dx: float
    dy: float
    dz: float
    dur: float
    seen_busy: bool = False
    active_tick: int | None = None
    active_start_z: float | None = None
    completed_tick: int | None = None


@dataclass(frozen=True)
class WEntryVote:
    """Pre-decision visible evaluation record for W_entry (ZERO ground-truth or outcome fields)."""

    tick: int
    before_phase: str
    after_phase: str
    v_op: int
    v_cid: int
    v_reason: str
    is_post_relift_b: bool
    tcp_z_mm: float
    xy_err_mm: float
    margin_cons_mm: float
    vis_age_ms: float | None
    vis_source_tick: int | None
    int_tick_age_ms: int | None
    w_geom_ok: bool
    guards_ok: bool
    vote_handoff: bool
    skip_reason: str


@dataclass(frozen=True)
class LiftHandoffVote:
    """Pre-decision visible evaluation record for LIFT_handoff (ZERO ground-truth or outcome fields)."""

    tick: int
    before_phase: str
    after_phase: str
    v_op: int
    v_cid: int
    v_dz_mm: float
    v_dur_ms: float
    v_reason: str
    n_lift_steps: int
    n_completed_lift: int
    last_cid: int | None
    last_active_tick: int | None
    last_completed_tick: int | None
    tcp_z_mm: float
    vis_obj_z_mm: float
    vis_pad: int
    vis_sup: int
    vis_age_ms: float | None
    vis_source_tick: int | None
    int_tick_age_ms: int | None
    guards_ok: bool
    vote_handoff: bool
    skip_reason: str


def evaluate_w_entry_gate(
    *,
    tick: int,
    before_phase: str,
    after_phase: str,
    is_post_relift_b: bool,
    place_xy: tuple[float, float],
    goal_version: int,
    applied_version: int,
    row: tuple[float, ...],
    vis_source_tick: int | None,
    vis_age_ms: float | None,
    v_out_phase: str,
    v_out_packet: tuple[float, ...],
    v_out_reason: str,
    pending_none: bool,
    writing_none: bool,
    unresolved: bool,
    halted: bool,
    safety_stopped: bool,
    aborted: bool,
) -> WEntryVote:
    """Pure, immutable pre-decision evaluator for W_entry (CHECK_ALIGN_B -> PRE_PLACE same tick)."""
    v_op = int(round(float(v_out_packet[0])))
    v_cid = int(round(float(v_out_packet[1]))) if v_op != 0 else 0
    tcp_z_mm = float(row[10]) * 1000.0
    xy_err_mm = (
        math.hypot(float(row[8]) - float(place_xy[0]), float(row[9]) - float(place_xy[1])) * 1000.0
    )
    bx = float(row[15])
    margin_cons_mm = float(docking_guard.conservative_nose_margin_mm(bx))
    int_age = (tick - int(vis_source_tick)) * 10 if vis_source_tick is not None else None
    w_geom_ok, _ = grasp_verify.should_handoff_waypoint(
        "PRE_PLACE", (float(row[8]), float(row[9]), float(row[10])), place_xy
    )

    def _res(ok: bool, guards: bool, reason: str) -> WEntryVote:
        return WEntryVote(
            tick=tick,
            before_phase=before_phase,
            after_phase=after_phase,
            v_op=v_op,
            v_cid=v_cid,
            v_reason=v_out_reason,
            is_post_relift_b=is_post_relift_b,
            tcp_z_mm=tcp_z_mm,
            xy_err_mm=xy_err_mm,
            margin_cons_mm=margin_cons_mm,
            vis_age_ms=vis_age_ms,
            vis_source_tick=vis_source_tick,
            int_tick_age_ms=int_age,
            w_geom_ok=bool(w_geom_ok),
            guards_ok=guards,
            vote_handoff=ok,
            skip_reason=reason,
        )

    if before_phase != "CHECK_ALIGN_B" or v_out_phase != "PRE_PLACE":
        return _res(False, False, "not_ca_to_pp_transition")
    if not is_post_relift_b:
        return _res(False, False, "not_post_relift_b")
    if v_op != 1:
        return _res(False, False, "v_not_pre_place_arm_move")
    if halted or safety_stopped or aborted:
        return _res(False, False, "halted_or_aborted")
    if not (pending_none and writing_none and not unresolved):
        return _res(False, False, "inflight_or_unresolved")
    if applied_version != goal_version:
        return _res(False, False, "goal_version_unapplied")
    if tick >= DEADLINE_CMD_CUTOFF_TICK:
        return _res(False, False, "past_deadline_cutoff")
    if int(round(float(row[4]))) != 2 or float(row[29]) != 0.0:
        return _res(False, False, "no_authority_or_protected")
    if float(row[7]) != 0.0:
        return _res(False, False, "arm_busy")
    if not eligible(row):
        return _res(False, False, "not_stance_eligible")
    if not stance_clear(row):
        return _res(False, False, "stance_not_clear")
    if margin_cons_mm < W_ENTRY_MIN_NOSE_CONS_MM:
        return _res(False, False, "nose_margin_below_guard")
    if int(round(float(row[36]))) == 0:
        return _res(False, False, "pad_proxy_zero")
    if not w_geom_ok:
        if tcp_z_mm < W_ENTRY_MIN_TCP_Z_MM:
            return _res(False, True, "tcp_z_lt_595mm")
        return _res(False, True, "xy_err_gt_22mm")
    return _res(True, True, "ok_w_entry_handoff")


def evaluate_lift_handoff_gate(
    *,
    tick: int,
    phase: str,
    phase_enter_tick: int,
    goal_version: int,
    applied_version: int,
    scope: tuple[Any, ...],
    lift_steps: tuple[LiftStep, ...],
    row: tuple[float, ...],
    vis_source_tick: int | None,
    vis_age_ms: float | None,
    v_out_phase: str,
    v_out_packet: tuple[float, ...],
    v_out_reason: str,
    pending_none: bool,
    writing_none: bool,
    unresolved: bool,
    halted: bool,
    safety_stopped: bool,
    aborted: bool,
    use_int_tick_age: bool = False,
) -> LiftHandoffVote:
    """Pure, immutable pre-decision evaluator for LIFT_handoff (REGRASP_B_LIFT -> CHECK_ALIGN_B)."""
    v_op = int(round(float(v_out_packet[0])))
    v_cid = int(round(float(v_out_packet[1]))) if v_op != 0 else 0
    v_dz_mm = float(v_out_packet[5]) * 1000.0 if v_op == 1 else 0.0
    v_dur_ms = float(v_out_packet[6]) * 1000.0 if v_op == 1 else 0.0
    tcp_z_mm = float(row[10]) * 1000.0
    vis_obj_z_mm = float(row[32]) * 1000.0
    vis_pad = int(round(float(row[36])))
    vis_sup = int(round(float(row[37])))
    epoch = int(round(float(row[5])))
    int_age = (tick - int(vis_source_tick)) * 10 if vis_source_tick is not None else None

    completed = [
        s
        for s in lift_steps
        if s.epoch == epoch
        and s.version == goal_version
        and s.scope == scope
        and s.phase_enter_tick == phase_enter_tick
        and s.dz > 1e-6
        and s.seen_busy
        and s.active_tick is not None
        and s.completed_tick is not None
        and s.completed_tick <= tick
    ]
    last_s = completed[-1] if completed else None

    def _res(ok: bool, guards: bool, reason: str) -> LiftHandoffVote:
        return LiftHandoffVote(
            tick=tick,
            before_phase=phase,
            after_phase=v_out_phase,
            v_op=v_op,
            v_cid=v_cid,
            v_dz_mm=v_dz_mm,
            v_dur_ms=v_dur_ms,
            v_reason=v_out_reason,
            n_lift_steps=len(lift_steps),
            n_completed_lift=len(completed),
            last_cid=last_s.cid if last_s else None,
            last_active_tick=last_s.active_tick if last_s else None,
            last_completed_tick=last_s.completed_tick if last_s else None,
            tcp_z_mm=tcp_z_mm,
            vis_obj_z_mm=vis_obj_z_mm,
            vis_pad=vis_pad,
            vis_sup=vis_sup,
            vis_age_ms=vis_age_ms,
            vis_source_tick=vis_source_tick,
            int_tick_age_ms=int_age,
            guards_ok=guards,
            vote_handoff=ok,
            skip_reason=reason,
        )

    if phase != "REGRASP_B_LIFT":
        return _res(False, False, "not_regrasp_b_lift")
    if v_out_phase != "REGRASP_B_LIFT" or v_op != 1 or v_dz_mm <= 0.0:
        return _res(False, False, "v_not_upward_lift_move")
    if halted or safety_stopped or aborted:
        return _res(False, False, "halted_or_aborted")
    if not (pending_none and writing_none and not unresolved):
        return _res(False, False, "inflight_or_unresolved")
    if applied_version != goal_version:
        return _res(False, False, "goal_version_unapplied")
    if tick >= DEADLINE_CMD_CUTOFF_TICK:
        return _res(False, False, "past_deadline_cutoff")
    if int(round(float(row[4]))) != 2 or float(row[29]) != 0.0:
        return _res(False, False, "no_authority_or_protected")
    if float(row[7]) != 0.0:
        return _res(False, False, "arm_busy")
    if not eligible(row):
        return _res(False, False, "not_stance_eligible")
    if not stance_clear(row):
        return _res(False, False, "stance_not_clear")
    margin_cons_mm = float(docking_guard.conservative_nose_margin_mm(float(row[15])))
    if margin_cons_mm < docking_guard.HARD_ABORT_CONS_MM:
        return _res(False, False, "nose_margin_below_hard_guard")

    if len(completed) < LIFT_HANDOFF_MIN_COMPLETED_CMDS:
        return _res(False, True, f"lt_1_completed_lift:{len(completed)}")

    if use_int_tick_age:
        if int_age is None or not (0 <= int_age <= 50):
            return _res(False, True, "vis_int_age_out_of_0_50ms")
    else:
        if vis_age_ms is None or not (
            LIFT_HANDOFF_MIN_VIS_AGE_MS <= vis_age_ms <= LIFT_HANDOFF_MAX_VIS_AGE_MS
        ):
            return _res(False, True, "vis_age_out_of_0_50ms")

    if vis_pad != LIFT_HANDOFF_REQ_VIS_PAD:
        return _res(False, True, f"vis_pad_ne_3:{vis_pad}")
    if vis_sup != LIFT_HANDOFF_REQ_VIS_SUP:
        return _res(False, True, f"vis_sup_ne_0:{vis_sup}")
    if vis_obj_z_mm < LIFT_HANDOFF_MIN_VIS_OBJ_Z_MM:
        return _res(False, True, "vis_obj_z_lt_580mm")
    if tcp_z_mm < LIFT_HANDOFF_MIN_TCP_Z_MM:
        return _res(False, True, "tcp_z_lt_600mm")

    return _res(True, True, "ok_lift_handoff")


def select(request, arm: str) -> R46A6ReliftPolicy:
    check(arm in R46A6_ARMS, f"unregistered R46-A6 arm: {arm}")
    return R46A6ReliftPolicy(request, arm)


class R46A6ReliftPolicy(R44Policy):
    """Frozen R44 V extended with single-factor W_entry or LIFT_handoff (shadow or future sync)."""

    def __init__(self, request, arm: str):
        if arm not in R46A6_ARMS:
            raise ValueError(f"unregistered R46-A6 arm: {arm}")
        super().__init__(request, "V")
        self.arm_r46a6 = arm
        self.method = arm
        self._b_close_confirmed_ver: int | None = None
        self._b_relift_entered_ver: int | None = None
        self._lift_steps: tuple[LiftStep, ...] = ()
        self._lift_domain: tuple[Any, ...] | None = None
        self._last_w_entry_vote: WEntryVote | None = None
        self._last_lift_handoff_vote: LiftHandoffVote | None = None
        self._binding["effect"].update(
            method=arm,
            r46a6_base_arm="V",
            r46a6_policy=sha(__file__),
            r46a6_w_entry=(arm == "W_entry"),
            r46a6_lift_handoff=(arm == "LIFT_handoff"),
        )

    def _reset_lift_steps(self) -> None:
        self._lift_steps = ()
        self._lift_domain = None

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        r = frame.row
        t = frame.tick
        if not r or frame.protected or self.phase != "REGRASP_B_LIFT":
            if self.phase != "REGRASP_B_LIFT":
                self._reset_lift_steps()
            return sample

        dom = (self.scope, int(self._model.phase_enter_tick))
        if self._lift_domain != dom:
            self._lift_steps = ()
            self._lift_domain = dom

        if self._lift_steps:
            d = self._lift_steps[-1]
            if d.epoch != int(round(float(r[5]))) or d.version != goal_version:
                self._lift_steps = ()
                return sample
            fresh_prop = 0.0 <= float(r[1]) - float(r[2]) <= 0.025
            cur_cid = int(round(float(r[6])))
            cur_busy = float(r[7]) != 0.0
            if (
                not d.seen_busy
                and cur_cid == d.cid
                and cur_busy
                and int(round(float(r[4]))) == 2
                and fresh_prop
                and d.write_tick < t
                and min(int(r[3]), frame.arrival_ns) >= d.send_ns
            ):
                updated = replace(
                    d,
                    seen_busy=True,
                    active_tick=t,
                    active_start_z=float(r[10]),
                )
                self._lift_steps = (*self._lift_steps[:-1], updated)
            elif (
                d.seen_busy
                and d.completed_tick is None
                and cur_cid == d.cid
                and not cur_busy
                and int(round(float(r[4]))) == 2
                and fresh_prop
                and d.active_tick is not None
                and t > d.active_tick
            ):
                updated = replace(d, completed_tick=t)
                self._lift_steps = (*self._lift_steps[:-1], updated)

        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        op = int(round(float(p.packet[0])))
        if p.phase == "REGRASP_B_CLOSE" and op == 3 and float(p.packet[7]) < 0.020:
            self._b_close_confirmed_ver = int(p.goal_version)
        if p.phase == "REGRASP_B_LIFT" and op == 1 and float(p.packet[5]) > 1e-6:
            step = LiftStep(
                cid=int(p.cid),
                epoch=int(p.epoch),
                version=int(p.goal_version),
                scope=self.scope,
                phase_enter_tick=int(self._model.phase_enter_tick),
                proposal_tick=int(p.tick),
                write_tick=int(evidence["latest_tick"]),
                send_ns=int(evidence["send_ns"]),
                dx=float(p.packet[3]),
                dy=float(p.packet[4]),
                dz=float(p.packet[5]),
                dur=float(p.packet[6]),
            )
            self._lift_steps = (*self._lift_steps, step)
            self._lift_domain = (self.scope, int(self._model.phase_enter_tick))

    def commit(self, p):
        super().commit(p)
        if self.phase == "REGRASP_B_LIFT":
            self._b_relift_entered_ver = int(self._version)
        else:
            self._reset_lift_steps()

    def withdraw(self, p, reason):
        super().withdraw(p, reason)
        # Withdrawn commands never reach sent(), so _lift_steps stays clean.

    def _choose_core(self, before, after, row, packet, source, age_ms):
        out_m, out_pkt, out_wait, out_reason = super()._choose_core(
            before, after, row, packet, source, age_ms
        )
        t = int(round(float(row[0])))

        # Evaluate W_entry gate on CHECK_ALIGN_B -> PRE_PLACE same-tick transition
        self._last_w_entry_vote = None
        if before.phase == "CHECK_ALIGN_B" and out_m.phase == "PRE_PLACE":
            post_relift_ok = self._b_close_confirmed_ver == int(
                self._version
            ) and self._b_relift_entered_ver == int(self._version)
            wv = evaluate_w_entry_gate(
                tick=t,
                before_phase=before.phase,
                after_phase=after.phase,
                is_post_relift_b=post_relift_ok,
                place_xy=(float(out_m.place_xy[0]), float(out_m.place_xy[1])),
                goal_version=int(self._version),
                applied_version=int(self._applied),
                row=tuple(map(float, row)),
                vis_source_tick=source,
                vis_age_ms=None if age_ms is None else float(age_ms),
                v_out_phase=out_m.phase,
                v_out_packet=tuple(map(float, out_pkt)),
                v_out_reason=out_reason,
                pending_none=(self._pending is None),
                writing_none=(self._writing is None),
                unresolved=bool(self._unresolved),
                halted=bool(self._halted),
                safety_stopped=bool(before.safety_stopped),
                aborted=bool(before.aborted),
            )
            self._last_w_entry_vote = wv
            if self.arm_r46a6 == "W_entry" and wv.vote_handoff:
                m = deepcopy(before)
                m.stale_wait_ticks = 0
                m.place_xy = m.active_slot_b_xy.copy()
                m._decide(
                    t,
                    "R46A6_W_ENTRY",
                    "handoff_descend_place_on_entry",
                    tcp_z_mm=round(wv.tcp_z_mm, 2),
                    xy_err_mm=round(wv.xy_err_mm, 2),
                )
                m._go("DESCEND_PLACE", t)
                self.shadow.append(
                    dict(
                        kind="r46a6_w_entry",
                        tick=t,
                        tcp_z_mm=round(wv.tcp_z_mm, 2),
                        xy_err_mm=round(wv.xy_err_mm, 2),
                        skipped_cid=wv.v_cid,
                    )
                )
                return m, IDLE, 0, "R46A6_W_ENTRY_DESCEND"

        # Evaluate LIFT_handoff gate inside REGRASP_B_LIFT when V proposes another upward move
        self._last_lift_handoff_vote = None
        if before.phase == "REGRASP_B_LIFT" and int(round(float(out_pkt[0]))) == 1:
            lv = evaluate_lift_handoff_gate(
                tick=t,
                phase=before.phase,
                phase_enter_tick=int(before.phase_enter_tick),
                goal_version=int(self._version),
                applied_version=int(self._applied),
                scope=self.scope,
                lift_steps=self._lift_steps,
                row=tuple(map(float, row)),
                vis_source_tick=source,
                vis_age_ms=None if age_ms is None else float(age_ms),
                v_out_phase=out_m.phase,
                v_out_packet=tuple(map(float, out_pkt)),
                v_out_reason=out_reason,
                pending_none=(self._pending is None),
                writing_none=(self._writing is None),
                unresolved=bool(self._unresolved),
                halted=bool(self._halted),
                safety_stopped=bool(before.safety_stopped),
                aborted=bool(before.aborted),
            )
            self._last_lift_handoff_vote = lv
            if self.arm_r46a6 == "LIFT_handoff" and lv.vote_handoff:
                m = deepcopy(before)
                m.stale_wait_ticks = 0
                m._decide(
                    t,
                    "R46A6_LIFT_HANDOFF",
                    "handoff_check_align_b_after_verified_lift",
                    tcp_z_mm=round(lv.tcp_z_mm, 2),
                    vis_obj_z_mm=round(lv.vis_obj_z_mm, 2),
                    n_completed_lift=lv.n_completed_lift,
                    last_cid=lv.last_cid,
                )
                m._go("CHECK_ALIGN_B", t)
                self.shadow.append(
                    dict(
                        kind="r46a6_lift_handoff",
                        tick=t,
                        tcp_z_mm=round(lv.tcp_z_mm, 2),
                        vis_obj_z_mm=round(lv.vis_obj_z_mm, 2),
                        n_completed_lift=lv.n_completed_lift,
                        last_cid=lv.last_cid,
                        skipped_cid=lv.v_cid,
                    )
                )
                return m, IDLE, 0, "R46A6_LIFT_HANDOFF_CHECK_B"

        return out_m, out_pkt, out_wait, out_reason
