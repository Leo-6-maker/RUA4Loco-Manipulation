"""R46-A single-site B-table placement shadow & execution policy (`V`, `H`, `P`).

Strictly frozen before joining historical outcomes (Charter A2):
- ONLY evaluates an alternative choice inside `DESCEND_PLACE` when frozen `V` would issue another
  negative-dz `MOVE_ARM` command.
- ZERO modifications to A-table grasp, carry, regrasp (`REGRASP_B_DESCEND`), WG v2, stance,
  docking guard, deadline guard, or native safety.
- NEVER accesses ground-truth support/contact/forces, future observations, trial IDs, delay labels,
  phases, or RNG seeds.
- Dedicated `PlaceStep` tracker keyed by `(epoch, goal_version, scope, phase_enter_tick, cid)` with
  explicit active (`row[7]==1`) to idle (`row[7]==0`) completion evidence; NEVER reuses
  `_grasp_steps`, proposal counts, or `sub_iters`.
- Transition to `RELEASE` emits `IDLE` on the transition tick per original FSM (`policies34.py`);
  NEVER confuses phase transition with `OP_GRIP` open or `OP_RELEASE` control handoff.
"""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r41a.stance_fix import stance_clear
from research.r44.policy import R44Policy
from rua.harness.mobile import IDLE

R46A_ARMS = ("V", "H", "P")

# Frozen A2 thresholds (unrounded float comparisons ONLY!)
R46A_MIN_COMPLETED_DOWN_CMDS = 2
R46A_MAX_VIS_OBJ_ERR_MM = 9.0
R46A_MAX_VIS_OBJ_Z_MM = 523.0
R46A_MIN_VIS_AGE_MS = 0.0
R46A_MAX_VIS_AGE_MS = 50.0
R46A_REQ_VIS_ZONE = 4
R46A_MIN_TCP_Z_EX_MM = 536.5  # strictly greater than 536.5 mm
R46A_MAX_TCP_Z_IN_MM = 540.0  # less than or equal to 540.0 mm
R46A_MIN_DROP_IN_MM = 0.0  # negative drop = rebound -> P does NOT fire
R46A_MAX_DROP_EX_MM = 2.5  # strictly less than 2.5 mm


@dataclass(frozen=True, slots=True)
class PlaceStep:
    """Placement-dedicated command tracking record (isolated from `_grasp_steps`)."""

    cid: int
    epoch: int
    version: int
    scope: Any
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
    active_sim_s: float | None = None
    active_capture_s: float | None = None
    active_arrival_ns: int | None = None
    completed_tick: int | None = None


@dataclass(frozen=True, slots=True)
class ShadowVote:
    """Read-only shadow evaluation record at a single DESCEND_PLACE decision tick."""

    tick: int
    phase: str
    phase_enter_tick: int
    v_op: int
    v_dz_mm: float
    v_next_phase: str
    v_would_descend: bool
    eligible_common_gate: bool
    skip_reason: str
    n_place_steps: int
    n_completed_down: int
    last_cid: int | None
    last_active_tick: int | None
    last_completed_tick: int | None
    active_to_idle_ok: bool
    sampling_lag_prop_to_active: int | None
    sampling_lag_active_to_dec: int | None
    sampling_lag_comp_to_dec: int | None
    active_sim_s: float | None
    active_capture_s: float | None
    active_arrival_ns: int | None
    decision_sim_s: float
    vis_source_tick: int | None
    vis_age_ms: float | None
    vis_obj_err_mm: float | None
    vis_obj_z_mm: float | None
    vis_zone: int | None
    tcp_z_mm: float
    active_start_z_mm: float | None
    actual_drop_mm: float | None
    is_rebound: bool
    h_vote_release: bool
    p_vote_release: bool


def evaluate_placement_gate(
    *,
    tick: int,
    phase: str,
    phase_enter_tick: int,
    goal_xy: tuple[float, float],
    goal_version: int,
    applied_version: int,
    scope: Any,
    place_steps: tuple[PlaceStep, ...],
    row: tuple[float, ...] | None,
    vis_source_tick: int | None,
    vis_age_ms: float | None,
    v_out_phase: str,
    v_out_packet: tuple[float, ...],
    pending_none: bool,
    writing_none: bool,
    unresolved: bool,
    halted: bool,
    safety_stopped: bool,
    aborted: bool,
    last_cmd_tick: int,
) -> ShadowVote:
    """Pure, stateless evaluator of A2 V/H/P rules on immutable pre-decision inputs.

    Uses strictly unrounded float comparisons for every boundary threshold.
    """
    v_op = int(round(float(v_out_packet[0])))
    v_dz_mm = float(v_out_packet[5]) * 1000.0 if v_op == 1 else 0.0
    v_would_descend = bool(
        phase == "DESCEND_PLACE"
        and v_out_phase == "DESCEND_PLACE"
        and v_op == 1
        and float(v_out_packet[5]) < 0.0
    )

    tcp_z_mm = float(row[10]) * 1000.0 if row is not None else math.nan
    dec_sim_s = float(row[1]) if row is not None else math.nan
    vis_err = (
        math.hypot(float(row[30]) - float(goal_xy[0]), float(row[31]) - float(goal_xy[1])) * 1000.0
        if row is not None
        else None
    )
    vis_obj_z = float(row[32]) * 1000.0 if row is not None else None
    vis_zone = int(round(float(row[37]))) if row is not None else None

    down_completed = tuple(
        s for s in place_steps if s.dz < 0.0 and s.seen_busy and s.completed_tick is not None
    )
    last_step = place_steps[-1] if place_steps else None
    last_down = down_completed[-1] if down_completed else None
    active_to_idle_ok = bool(
        last_step is not None
        and last_step.seen_busy
        and last_step.active_tick is not None
        and last_step.completed_tick is not None
        and last_step.completed_tick > last_step.active_tick
    )
    act_start_z_mm = (
        float(last_down.active_start_z) * 1000.0
        if (last_down is not None and last_down.active_start_z is not None)
        else None
    )
    drop_mm = (
        (float(last_down.active_start_z) - float(row[10])) * 1000.0
        if (last_down is not None and last_down.active_start_z is not None and row is not None)
        else None
    )
    is_rebound = bool(drop_mm is not None and drop_mm < 0.0)

    def _make(eligible_ok: bool, reason: str, h_fire: bool, p_fire: bool) -> ShadowVote:
        return ShadowVote(
            tick=tick,
            phase=phase,
            phase_enter_tick=phase_enter_tick,
            v_op=v_op,
            v_dz_mm=v_dz_mm,
            v_next_phase=v_out_phase,
            v_would_descend=v_would_descend,
            eligible_common_gate=eligible_ok,
            skip_reason=reason,
            n_place_steps=len(place_steps),
            n_completed_down=len(down_completed),
            last_cid=last_step.cid if last_step else None,
            last_active_tick=last_step.active_tick if last_step else None,
            last_completed_tick=last_step.completed_tick if last_step else None,
            active_to_idle_ok=active_to_idle_ok,
            sampling_lag_prop_to_active=(
                (last_down.active_tick - last_down.proposal_tick)
                if (last_down and last_down.active_tick is not None)
                else None
            ),
            sampling_lag_active_to_dec=(
                (tick - last_down.active_tick)
                if (last_down and last_down.active_tick is not None)
                else None
            ),
            sampling_lag_comp_to_dec=(
                (tick - last_down.completed_tick)
                if (last_down and last_down.completed_tick is not None)
                else None
            ),
            active_sim_s=last_down.active_sim_s if last_down else None,
            active_capture_s=last_down.active_capture_s if last_down else None,
            active_arrival_ns=last_down.active_arrival_ns if last_down else None,
            decision_sim_s=dec_sim_s,
            vis_source_tick=vis_source_tick,
            vis_age_ms=vis_age_ms,
            vis_obj_err_mm=vis_err,
            vis_obj_z_mm=vis_obj_z,
            vis_zone=vis_zone,
            tcp_z_mm=tcp_z_mm,
            active_start_z_mm=act_start_z_mm,
            actual_drop_mm=drop_mm,
            is_rebound=is_rebound,
            h_vote_release=h_fire,
            p_vote_release=p_fire,
        )

    # 1. V must be proposing a negative-dz MOVE_ARM inside DESCEND_PLACE
    if phase != "DESCEND_PLACE":
        return _make(False, "not_descend_place", False, False)
    if not v_would_descend:
        return _make(False, f"v_not_descending:{v_out_phase}:op{v_op}", False, False)
    if tick >= 4200:
        return _make(False, "deadline_tick_ge_4200", False, False)
    if row is None:
        return _make(False, "missing_observation_row", False, False)

    # 2. Authority, session, stance, spacing, arm idle, no pending/writing/halted
    if not (
        pending_none
        and writing_none
        and not unresolved
        and not halted
        and not safety_stopped
        and not aborted
    ):
        return _make(False, "inflight_or_halted_or_aborted", False, False)
    if applied_version != goal_version:
        return _make(False, "goal_version_unapplied", False, False)
    if not eligible(row):
        return _make(False, "not_eligible_auth_or_stale_proprio", False, False)
    if not stance_clear(row):
        return _make(False, "stance_not_clear", False, False)
    if float(row[7]) != 0.0:
        return _make(False, "arm_busy", False, False)
    if (tick - last_cmd_tick) < 7:
        return _make(False, "spacing_lt_7_ticks", False, False)

    # 3. Dedicated placement step history & active-to-idle completion evidence
    if not place_steps:
        return _make(False, "no_place_steps", False, False)
    cur_epoch = int(round(float(row[5])))
    cur_cid = int(round(float(row[6])))
    history_complete = all(
        s.epoch == cur_epoch
        and s.version == goal_version
        and s.scope == scope
        and s.phase_enter_tick == phase_enter_tick
        and s.seen_busy
        and s.active_tick is not None
        and s.active_start_z is not None
        and s.completed_tick is not None
        and s.active_tick < s.completed_tick <= tick
        for s in place_steps
    )
    if not history_complete:
        return _make(False, "incomplete_step_history_or_missing_active_to_idle", False, False)
    if len(down_completed) < R46A_MIN_COMPLETED_DOWN_CMDS:
        return _make(False, f"lt_2_completed_down_cmds:{len(down_completed)}", False, False)
    assert last_step is not None
    if last_step.dz >= 0.0:
        return _make(False, "last_completed_cmd_not_downward", False, False)
    if cur_cid != last_step.cid:
        return _make(False, f"active_cid_mismatch:{cur_cid}!={last_step.cid}", False, False)

    # 4. Deployable vision freshness, zone, object error, object height, and TCP Z band (UNROUNDED!)
    if vis_age_ms is None or not math.isfinite(vis_age_ms):
        return _make(False, "vis_age_missing", False, False)
    if not (R46A_MIN_VIS_AGE_MS <= float(vis_age_ms) <= R46A_MAX_VIS_AGE_MS):
        return _make(False, "vis_age_out_of_0_50ms", False, False)
    if vis_err is None or vis_obj_z is None or vis_zone is None:
        return _make(False, "vis_fields_missing", False, False)
    if not (math.isfinite(vis_err) and math.isfinite(vis_obj_z) and math.isfinite(tcp_z_mm)):
        return _make(False, "nonfinite_geometry", False, False)
    if vis_zone != R46A_REQ_VIS_ZONE:
        return _make(False, f"vis_zone_not_4:{vis_zone}", False, False)
    if vis_err > R46A_MAX_VIS_OBJ_ERR_MM:
        return _make(False, "vis_obj_err_gt_9mm", False, False)
    if vis_obj_z > R46A_MAX_VIS_OBJ_Z_MM:
        return _make(False, "vis_obj_z_gt_523mm", False, False)
    if not (R46A_MIN_TCP_Z_EX_MM < tcp_z_mm <= R46A_MAX_TCP_Z_IN_MM):
        return _make(False, "tcp_z_outside_536p5_540mm", False, False)

    # 5. All shared H conditions satisfied! Now evaluate P progress gate (unrounded)
    assert drop_mm is not None
    h_fire = True
    if drop_mm < R46A_MIN_DROP_IN_MM:
        return _make(True, "ok_H_only:rebound_neg_drop", h_fire, False)
    if drop_mm >= R46A_MAX_DROP_EX_MM:
        return _make(True, "ok_H_only:drop_ge_2p5mm", h_fire, False)
    return _make(True, "ok_H_and_P", h_fire, True)


class R46APlacementPolicy(R44Policy):
    """Unified R46-A policy supporting exact `V` replay + read-only shadow voting for `H`/`P`
    (and single-site `H`/`P` execution when arm != 'V', strictly offline in R46-A).
    """

    def __init__(self, request, arm: str = "V", *, record_shadow_votes: bool = True):
        check(arm in R46A_ARMS, f"unregistered R46-A arm: {arm}")
        super().__init__(request, "V")
        self.arm_r46a = arm
        self.method = arm
        self.record_shadow_votes = record_shadow_votes
        self._place_steps: tuple[PlaceStep, ...] = ()
        self._place_domain: tuple[Any, int] | None = None
        self.place_shadow_votes: list[ShadowVote] = []
        self._binding["effect"].update(
            method=arm,
            r46a_base_arm="V",
            r46a_scope="DESCEND_PLACE_ONLY",
            r46a_min_completed_down_cmds=R46A_MIN_COMPLETED_DOWN_CMDS,
            r46a_max_vis_obj_err_mm=R46A_MAX_VIS_OBJ_ERR_MM,
            r46a_max_vis_obj_z_mm=R46A_MAX_VIS_OBJ_Z_MM,
            r46a_max_vis_age_ms=R46A_MAX_VIS_AGE_MS,
            r46a_req_vis_zone=R46A_REQ_VIS_ZONE,
            r46a_tcp_z_band_mm=[R46A_MIN_TCP_Z_EX_MM, R46A_MAX_TCP_Z_IN_MM],
            r46a_p_drop_band_mm=[R46A_MIN_DROP_IN_MM, R46A_MAX_DROP_EX_MM] if arm == "P" else None,
            r46a_policy=sha(__file__),
        )

    def _reset_place_steps(self) -> None:
        self._place_steps = ()
        self._place_domain = None

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        r = frame.row
        t = frame.tick
        dom = (self.scope, self._model.phase_enter_tick)

        if not r or self.phase != "DESCEND_PLACE":
            self._reset_place_steps()
            return sample

        if self._place_domain != dom:
            self._place_steps = ()
            self._place_domain = dom

        if self._place_steps:
            d = self._place_steps[-1]
            if d.epoch != int(round(float(r[5]))) or d.version != goal_version:
                self._place_steps = ()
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
                    active_sim_s=float(r[1]),
                    active_capture_s=float(r[2]),
                    active_arrival_ns=frame.arrival_ns,
                )
                self._place_steps = (*self._place_steps[:-1], updated)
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
                self._place_steps = (*self._place_steps[:-1], updated)

        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if p.phase == "DESCEND_PLACE" and int(round(float(p.packet[0]))) == 1:
            step = PlaceStep(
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
            self._place_steps = (*self._place_steps, step)
            self._place_domain = (self.scope, int(self._model.phase_enter_tick))

    def commit(self, p):
        super().commit(p)
        if self.phase != "DESCEND_PLACE":
            self._reset_place_steps()

    def withdraw(self, p, reason):
        super().withdraw(p, reason)
        # Withdrawn commands are never passed to sent(), so _place_steps never counts them.

    def _choose_core(self, before, after, row, packet, source, age_ms):
        out_m, out_pkt, out_wait, out_reason = super()._choose_core(
            before, after, row, packet, source, age_ms
        )

        if before.phase == "DESCEND_PLACE" and (self.record_shadow_votes or self.arm_r46a != "V"):
            vote = evaluate_placement_gate(
                tick=int(row[0]),
                phase=before.phase,
                phase_enter_tick=int(before.phase_enter_tick),
                goal_xy=(float(self._goal[0]), float(self._goal[1])),
                goal_version=int(self._version),
                applied_version=int(self._applied),
                scope=self.scope,
                place_steps=self._place_steps,
                row=tuple(map(float, row)),
                vis_source_tick=source,
                vis_age_ms=None if age_ms is None else float(age_ms),
                v_out_phase=out_m.phase,
                v_out_packet=tuple(map(float, out_pkt)),
                pending_none=self._pending is None,
                writing_none=self._writing is None,
                unresolved=self._unresolved,
                halted=self._halted,
                safety_stopped=bool(before.safety_stopped),
                aborted=bool(before.aborted),
                last_cmd_tick=int(before.last_cmd_tick),
            )
            if self.record_shadow_votes and vote.v_would_descend:
                self.place_shadow_votes.append(vote)

            fire = (self.arm_r46a == "H" and vote.h_vote_release) or (
                self.arm_r46a == "P" and vote.p_vote_release
            )
            if fire:
                m = deepcopy(before)
                m.stale_wait_ticks = 0
                m._decide(
                    int(row[0]),
                    f"R46A_{self.arm_r46a}",
                    "early_release_descend_place",
                    n_completed_down=vote.n_completed_down,
                    tcp_z_mm=round(vote.tcp_z_mm, 3),
                    actual_drop_mm=None
                    if vote.actual_drop_mm is None
                    else round(vote.actual_drop_mm, 3),
                    vis_obj_err_mm=None
                    if vote.vis_obj_err_mm is None
                    else round(vote.vis_obj_err_mm, 3),
                    vis_obj_z_mm=None if vote.vis_obj_z_mm is None else round(vote.vis_obj_z_mm, 3),
                )
                m._go("RELEASE", int(row[0]))
                # Emit IDLE on transition tick per original FSM (policies34.py#L691-L692)
                return self._apply_deadline_guard(
                    before, m, IDLE, 0, f"R46A_{self.arm_r46a}_EARLY_RELEASE", int(row[0])
                )

        return out_m, out_pkt, out_wait, out_reason
