"""R47-A public adapter: `offer(snapshot) -> Menu | None` and `make_policy(request, *, mode, selector)`.

Implements A0, A1 (carry posture preparation), and A2 (Table B ARM vs DOCK route selection)
strictly on top of frozen R44 `V` and the G1 transaction protocol (`ingest` -> `propose` ->
`commit`/`withdraw` -> `sent`):

  - `mode == "V"`: directly returns frozen `research.r44.policy.select(request, "V")` with ZERO
    extra wrapper overhead so V's async timing is never perturbed.
  - `mode == "A"`: fixed rule (`menu.fixed()`: `PREPARE` at A when offered, `DOCK` at B when offered).
  - `mode == "AC"`: invokes synchronous local `selector(menu) -> Selection` inside the same
    proposal transaction, validates `selection.resolve(menu)`, rechecks native guards, and
    commits ONLY the approved route (falling back to `menu.baseline` on stale/invalid ticket).
  - Isolated R47-D forced-route diagnostic entry lives in `research.r47a.fork_exec` and is
    NEVER exposed through `make_policy`.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r40 import windup
from research.r41a.stance_fix import stance_clear
from research.r42b import docking_guard
from research.r44.policy import DEADLINE_CMD_CUTOFF_TICK, R44Policy
from research.r44.policy import select as select_r44
from research.r47_contract import Menu, Route, Selection
from rua.harness.mobile import IDLE

from . import skills

ALLOWED_TASK_MODES = ("V", "A", "AC")
COUPLED_V_REASONS = frozenset(
    (
        "R40_CD_UPGRADE",
        "R40_CD_BASE",
        "R40_CD_BASE_REC",
        "R40_EO_EARLY_BASE_CD_H1",
        "R40_EO_EARLY_BASE_CD_REC",
    )
)


@dataclass(frozen=True, slots=True)
class DecisionSnapshot:
    """Read-only internal snapshot produced by R47APolicy for `offer(snapshot)`.

    External selectors NEVER receive this object; they ONLY receive the public `Menu`.
    """

    node: str  # "A" or "B" or "NONE"
    tick: int
    vision_tick: int
    goal_xy: tuple[float, float]
    goal_version: int
    retries_left: int
    station_b_yaw: float
    row: tuple[float, ...]
    before_phase: str
    v_after_phase: str
    v_packet_op: int
    v_reason: str
    v_walk_dest_phase: str
    v_walk_is_carry: bool
    v_walk_tag: str
    v_recovery_delta: int
    v_reposition_delta: int
    source_branch: str  # "lift", "lift_pd", "verify", "eo", or "none"
    shared_guards_ok: bool
    on_table_b: bool
    allow_rec_band: bool
    timely_dual_fresh: bool
    node_already_used: bool
    a_carry_already_started: bool


@dataclass(frozen=True, slots=True)
class OfferAudit:
    """Detailed audit of an `offer(snapshot)` evaluation (for coverage & telemetry)."""

    menu: Menu | None
    node: str
    status: str  # "two_route", "single_route", "out_of_support", "not_at_node", "blocked"
    reason: str
    prep_spec: skills.PrepareSpec | None = None
    b_alt: skills.BAltCheck | None = None


def evaluate_offer(snapshot: DecisionSnapshot) -> OfferAudit:
    """Evaluate a read-only snapshot into a public `Menu` (or `None`) plus audit metadata."""
    if snapshot.node not in ("A", "B"):
        return OfferAudit(None, "NONE", "not_at_node", "not_at_decision_node")
    if snapshot.node_already_used:
        return OfferAudit(None, snapshot.node, "blocked", "node_quota_exhausted")
    if not snapshot.shared_guards_ok:
        return OfferAudit(None, snapshot.node, "blocked", "shared_guards_failed")
    if snapshot.v_packet_op != 0:
        return OfferAudit(None, snapshot.node, "blocked", "non_idle_v_transition")

    if snapshot.node == "A":
        if snapshot.a_carry_already_started:
            return OfferAudit(None, "A", "blocked", "carry_already_started")
        view = skills.build_view(
            snapshot.row,
            vision_tick=snapshot.vision_tick,
            goal_xy=snapshot.goal_xy,
            goal_version=snapshot.goal_version,
            retries_left=snapshot.retries_left,
            station_yaw=0.0,
        )
        if view is None:
            return OfferAudit(None, "A", "blocked", "invalid_or_nonfinite_view")
        spec, why = skills.check_prepare_eligibility(snapshot.row, view)
        if spec is None:
            menu = Menu(view=view, baseline=Route.CARRY, alternative=None)
            return OfferAudit(menu, "A", "single_route", why, prep_spec=None)
        menu = Menu(view=view, baseline=Route.CARRY, alternative=Route.PREPARE)
        return OfferAudit(menu, "A", "two_route", "ok", prep_spec=spec)

    # Node B: Table B disturbance recovery
    if (
        not snapshot.on_table_b
        or int(round(snapshot.row[36])) != 0
        or int(round(snapshot.row[37])) != 4
    ):
        return OfferAudit(None, "B", "out_of_support", "not_free_on_table_b")
    if snapshot.v_recovery_delta != 1:
        return OfferAudit(None, "B", "out_of_support", "v_did_not_admit_recovery")

    if snapshot.v_after_phase == "REGRASP_B_OPEN" and snapshot.v_reposition_delta == 0:
        baseline = Route.ARM
    elif (
        snapshot.v_after_phase == "WALK_EXEC"
        and snapshot.v_walk_dest_phase == "REGRASP_B_OPEN"
        and snapshot.v_reposition_delta == 1
    ):
        is_coupled = (
            snapshot.v_reason in COUPLED_V_REASONS
            or snapshot.v_walk_tag == "walk:coupled_reposition_b"
        )
        if not is_coupled:
            # Explicit contract rule: NEVER label serial uncoupled dock as DOCK!
            return OfferAudit(None, "B", "out_of_support", "serial_uncoupled_dock")
        baseline = Route.DOCK
    else:
        return OfferAudit(
            None, "B", "out_of_support", f"unsupported_v_b_action:{snapshot.v_after_phase}"
        )

    view = skills.build_view(
        snapshot.row,
        vision_tick=snapshot.vision_tick,
        goal_xy=snapshot.goal_xy,
        goal_version=snapshot.goal_version,
        retries_left=snapshot.retries_left,
        station_yaw=snapshot.station_b_yaw,
    )
    if view is None:
        return OfferAudit(None, "B", "blocked", "invalid_or_nonfinite_view")

    alt_chk = skills.check_b_alternative_eligibility(
        baseline=baseline,
        row=snapshot.row,
        view=view,
        goal_xy=snapshot.goal_xy,
        station_b_yaw=snapshot.station_b_yaw,
        source_branch=snapshot.source_branch,
        allow_rec_band=snapshot.allow_rec_band,
        timely_dual_fresh=snapshot.timely_dual_fresh,
    )
    menu = Menu(view=view, baseline=baseline, alternative=alt_chk.alternative)
    status = "two_route" if alt_chk.alternative is not None else "single_route"
    return OfferAudit(menu, "B", status, alt_chk.reason, b_alt=alt_chk)


def offer(snapshot: DecisionSnapshot) -> Menu | None:
    """Public R47-A menu builder: returns `Menu` at an eligible A/B decision node, else `None`."""
    return evaluate_offer(snapshot).menu


def make_policy(
    request: Any,
    *,
    mode: str,
    selector: Callable[[Menu], Selection] | None = None,
) -> R44Policy:
    """Public R47-A policy factory for modes `V`, `A`, and `AC`.

    - `mode == "V"`: directly returns frozen `research.r44.policy.select(request, "V")`.
    - `mode == "A"`: uses `Menu.fixed()` (`PREPARE` at A, `DOCK` at B when offered).
    - `mode == "AC"`: uses synchronous local `selector(menu) -> Selection` resolved in-transaction.
    """
    check(mode in ALLOWED_TASK_MODES, f"unsupported R47 task mode: {mode!r}")
    if mode == "V":
        return select_r44(request, "V")
    if mode == "AC":
        check(callable(selector), "mode='AC' requires a callable selector(menu) -> Selection")
    return R47APolicy(request, mode=mode, selector=selector)


class R47APolicy(R44Policy):
    """Frozen R44 V extended with R47-A Node A (`CARRY`/`PREPARE`) and Node B (`ARM`/`DOCK`).

    Strictly preserves all frozen R44 guards (`WG v2`, `S30 + R41A_BOUNDED30`,
    `R42B_SAFE_DOCK_V2` with `byaw = row[42]`, and `R43_DEADLINE_CMD_CUTOFF >= 4192`) and
    all G1 transaction invariants (`propose` computes on copies; only `commit` mutates live
    state; `withdraw` rolls back cleanly with zero residue).
    """

    def __init__(
        self,
        request: Any,
        *,
        mode: str = "A",
        selector: Callable[[Menu], Selection] | None = None,
        forced_node: str | None = None,
        forced_route: Route | None = None,
    ) -> None:
        super().__init__(request, "V")
        check(mode in ("A", "AC", "D_FORCED"), f"invalid internal mode: {mode!r}")
        self.r47_mode = mode
        self._r47_selector = selector
        self._forced_node = forced_node
        self._forced_route = forced_route
        self.method = f"R47_{mode}"
        self._binding["effect"].update(
            method=self.method,
            r47_mode=mode,
            r47_adapter=sha(__file__),
            r47_skills=sha(skills.__file__),
        )

        # Committed-only episode decision & carry-prepare state
        self._a_node_committed: bool = False
        self._b_node_committed: bool = False
        self._a_carry_started: bool = False

        # Committed-only active A1 carry-prepare execution state
        self._prep_active: bool = False
        self._prep_scope: tuple[int, int, int] | None = None
        self._prep_enter_tick: int = -1
        self._prep_start_x_body: float = 0.0
        self._prep_target_body_xy: tuple[float, float] = (skills.PREP_TARGET_X_BODY_M, 0.0)
        self._prep_target_world_xyz: tuple[float, float, float] = (0.36, 0.0, 0.625)
        self._prep_cmds_issued: int = 0
        self._prep_active_cid: int | None = None
        self._prep_seen_active: bool = False
        self._prep_seen_busy: bool = False
        self._prep_last_send_tick: int = -1

        # Staged proposal metadata (cleared on commit OR withdraw!)
        self._staged_r47: dict[str, Any] | None = None

        # Independent append-only audit logs (menu offer, choice, commit, execution effect)
        self.r47_offers: list[dict[str, Any]] = []
        self.r47_decisions: list[dict[str, Any]] = []
        self.r47_effects: list[dict[str, Any]] = []

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        r = frame.row
        if not r:
            return sample
        if self.phase == "WALK_EXEC" and self.walk_is_carry:
            self._a_carry_started = True
        if self._prep_active:
            if self._prep_active_cid is not None and int(round(r[6])) == self._prep_active_cid:
                self._prep_seen_active = True
                if bool(r[7]):
                    self._prep_seen_busy = True
            if self.scope != self._prep_scope or int(round(r[4])) != 2 or bool(r[29]):
                self.r47_effects.append(
                    {
                        "node": "A",
                        "kind": "prepare_aborted_on_ingest",
                        "tick": int(frame.tick),
                        "scope_changed": self.scope != self._prep_scope,
                        "auth": int(round(r[4])),
                        "protected": bool(r[29]),
                        "cmds_issued": self._prep_cmds_issued,
                    }
                )
                self._prep_active = False
        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if p.reason in ("R47A_PREP_MOVE_INIT", "R47A_PREP_MOVE_STEP"):
            self._prep_active_cid = p.cid
            self._prep_last_send_tick = evidence["latest_tick"]
            self._prep_seen_active = False
            self._prep_seen_busy = False
            self.r47_effects.append(
                {
                    "node": "A",
                    "kind": "prepare_cmd_sent",
                    "tick": p.tick,
                    "write_tick": evidence["latest_tick"],
                    "cid": p.cid,
                    "cmd_index": self._prep_cmds_issued,
                }
            )

    def commit(self, p):
        staged = self._staged_r47
        self._staged_r47 = None
        super().commit(p)
        if staged is None:
            return
        kind = staged["kind"]
        if kind == "node_decision":
            node = staged["node"]
            if node == "A":
                self._a_node_committed = True
                if staged["chosen"] == Route.PREPARE.value:
                    spec: skills.PrepareSpec = staged["prep_spec"]
                    self._prep_active = True
                    self._prep_scope = self.scope
                    self._prep_enter_tick = p.tick
                    self._prep_start_x_body = float(staged["start_x_body"])
                    self._prep_target_body_xy = spec.target_body_xy
                    self._prep_target_world_xyz = spec.target_world_xyz
                    self._prep_cmds_issued = 1 if p.cid is not None else 0
                    self._prep_active_cid = p.cid
                    self._prep_seen_active = False
                    self._prep_seen_busy = False
                elif p.phase == "WALK_EXEC":
                    self._a_carry_started = True
            elif node == "B":
                self._b_node_committed = True
            rec = {k: v for k, v in staged.items() if k not in ("prep_spec", "kind")}
            rec["committed"] = True
            rec["committed_cid"] = p.cid
            rec["committed_phase"] = p.phase
            self.r47_decisions.append(rec)
        elif kind == "prep_step":
            if staged["issued_move"]:
                self._prep_cmds_issued += 1
                self._prep_active_cid = p.cid
                self._prep_seen_active = False
                self._prep_seen_busy = False
            if staged["finish_prep"]:
                self._prep_active = False
                if p.phase == "WALK_EXEC":
                    self._a_carry_started = True
                self.r47_effects.append(staged["effect"])

    def withdraw(self, p, reason):
        staged = self._staged_r47
        self._staged_r47 = None
        if staged is not None:
            self.r47_effects.append(
                {
                    "node": staged.get("node", "A"),
                    "kind": "staged_withdrawn",
                    "staged_kind": staged["kind"],
                    "tick": p.tick,
                    "cid": p.cid,
                    "withdraw_reason": reason,
                }
            )
        super().withdraw(p, reason)

    def _build_snapshot(
        self,
        before,
        v_m,
        v_pkt,
        v_reason: str,
        row: tuple[float, ...],
        source: int,
    ) -> DecisionSnapshot:
        t = int(row[0])
        f = self._common.unpack_feed(row)
        obj = f["obj_pos"]
        on_table_b = bool(before._on_table(obj, f["obj_support"], 4, before.table_b_bounds))
        last_dec = v_m.decisions[-1] if v_m.decisions else {}
        v_walk_tag = str(last_dec.get("stage", ""))

        shared_ok = bool(
            t < DEADLINE_CMD_CUTOFF_TICK
            and not bool(row[29])
            and int(round(row[4])) == 2
            and 0.0 <= float(row[1]) - float(row[2]) <= 0.025
            and eligible(row)
            and stance_clear(row)
            and not bool(row[7])
            and self._applied == self._version
            and self._pending is None
            and self._writing is None
            and not self._unresolved
            and not self._halted
            and not before.safety_stopped
            and not before.aborted
            and not before.claimed_success
        )

        # Detect Node A or Node B transition from frozen V's single evaluation
        node = "NONE"
        src_branch = "none"
        if (
            before.phase == "LIFT"
            and v_m.phase == "WALK_EXEC"
            and v_m.walk_is_carry
            and v_m.walk_dest_phase == "CHECK_ALIGN_B"
        ):
            node = "A"
            src_branch = "lift_pd" if v_reason == "R40_PD_CARRY" else "lift"
        elif (
            before.phase in ("VERIFY_TERMINAL", "RETRACT")
            and v_m.recovery_attempts == before.recovery_attempts + 1
            and (
                v_m.phase == "REGRASP_B_OPEN"
                or (v_m.phase == "WALK_EXEC" and v_m.walk_dest_phase == "REGRASP_B_OPEN")
            )
        ):
            node = "B"
            src_branch = "eo" if before.phase == "RETRACT" else "verify"

        # Check V's native REC-band dual fresh view condition (exact match to R41A)
        timely_dual = False
        if node == "B":
            if src_branch == "verify":
                timely_dual = bool(
                    len(self.images) == 2
                    and self.images[-1][:2] == (source, t)
                    and self.images[-2][0] < source
                    and t - self.images[-2][1] < 18
                    and self.images[-2][0] >= before.phase_enter_tick
                )
            elif src_branch == "eo" and len(self._eo_history) >= 2:
                fresh_views = [(tk, src) for tk, src, _r in self._eo_history if src is not None]
                timely_dual = bool(
                    len(fresh_views) >= 2
                    and fresh_views[-1] == (t, source)
                    and fresh_views[-2][1] < source
                    and t - fresh_views[-2][0] < 18
                    and fresh_views[-2][1] >= before.phase_enter_tick
                )

        return DecisionSnapshot(
            node=node,
            tick=t,
            vision_tick=int(source),
            goal_xy=(float(self._goal[0]), float(self._goal[1])),
            goal_version=int(self._version),
            retries_left=max(0, int(before.max_recoveries) - int(before.recovery_attempts)),
            station_b_yaw=float(before.station_b_yaw),
            row=tuple(row),
            before_phase=str(before.phase),
            v_after_phase=str(v_m.phase),
            v_packet_op=int(v_pkt[0]),
            v_reason=str(v_reason or ""),
            v_walk_dest_phase=str(getattr(v_m, "walk_dest_phase", "")),
            v_walk_is_carry=bool(getattr(v_m, "walk_is_carry", False)),
            v_walk_tag=v_walk_tag,
            v_recovery_delta=int(v_m.recovery_attempts) - int(before.recovery_attempts),
            v_reposition_delta=int(v_m.base_reposition_count) - int(before.base_reposition_count),
            source_branch=src_branch,
            shared_guards_ok=shared_ok,
            on_table_b=on_table_b,
            allow_rec_band=bool(self.allow_rec and not self.reviewed),
            timely_dual_fresh=timely_dual,
            node_already_used=(self._a_node_committed if node == "A" else self._b_node_committed),
            a_carry_already_started=self._a_carry_started,
        )

    def _build_carry_handoff(self, before, f: dict[str, Any], tag_reason: str):
        """Construct V's exact `carry_a_to_b` transition from the REAL current state."""
        t = f["tick"]
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m.place_xy = m.active_slot_b_xy.copy()
        dock_b = m._dock_for_target(m.place_xy, m.station_b_yaw)
        m._decide(t, "R47A_PREP", tag_reason)
        m._start_walk(
            f,
            dock_b,
            m.station_b_yaw,
            next_phase="CHECK_ALIGN_B",
            is_carry=True,
            tag="carry_a_to_b",
        )
        # Apply shared R42B/R44 symmetric docking waypoint clamp
        new_wps, _ = docking_guard.clamp_station_waypoints(m.walk_wps, float(m.place_xy[0]))
        m.walk_wps = new_wps
        return m

    def _build_prepare_move(
        self, before, row: tuple[float, ...], target_world_xyz: tuple[float, float, float]
    ):
        """Build one bounded G1 OP_MOVE_ARM toward the frozen carry-preparation target."""
        f = self._common.unpack_feed(row)
        t = f["tick"]
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        tgt = np.array(target_world_xyz, dtype=np.float64)
        ref, dur = self._code._damped_ref_step(
            f["ee"], tgt, f["base_yaw"], m.skill, max_ref_norm=skills.PREP_MAX_REF_NORM_M
        )
        m.cid += 1
        m.last_cmd_tick = t
        pkt = self._common.move_pkt(m.cid, f["epoch"], ref, dur, m.token)
        return m, pkt

    def _step_carry_prepare(self, before, row: tuple[float, ...], source: int):
        """Closed-loop execution & real-state verification of A1 `PREPARE`."""
        t = int(row[0])
        f = self._common.unpack_feed(row)

        # Wait while arm is busy, within inter-command spacing, or awaiting acceptance (0/40 ms lag)
        ref_tick = max(before.last_cmd_tick, self._prep_last_send_tick)
        awaiting_ack = (
            self._prep_active_cid is not None and not self._prep_seen_active and (t - ref_tick) < 25
        )
        if bool(row[7]) or (t - before.last_cmd_tick) < 7 or awaiting_ack:
            return deepcopy(before), IDLE, 0, "R47A_PREP_WAIT_BUSY"

        # Recheck safety, stance, and real hold evidence on the FRESH new state
        if not (eligible(row) and stance_clear(row)) or t >= DEADLINE_CMD_CUTOFF_TICK:
            m = deepcopy(before)
            self._staged_r47 = {
                "kind": "prep_step",
                "node": "A",
                "issued_move": False,
                "finish_prep": True,
                "effect": {
                    "node": "A",
                    "kind": "prepare_finished",
                    "outcome": "guard_or_cutoff_exit",
                    "tick": t,
                    "cmds_issued": self._prep_cmds_issued,
                },
            }
            return m, IDLE, 0, "R47A_PREP_GUARD_EXIT"

        held, hold_tag = skills.has_hold_evidence(row)
        if not held:
            # Hold lost during/after prepare -> NEVER start carry; enter native drop recovery!
            m_drop = deepcopy(before)
            m_drop.stale_wait_ticks = 0
            m_drop._decide(t, "R47A_PREP", "lost_hold_during_prepare", hold_tag=hold_tag)
            m_drop._go("RECOVER_WAIT_DROP", t)
            self._staged_r47 = {
                "kind": "prep_step",
                "node": "A",
                "issued_move": False,
                "finish_prep": True,
                "effect": {
                    "node": "A",
                    "kind": "prepare_finished",
                    "outcome": "lost_hold_during_prepare",
                    "tick": t,
                    "cmds_issued": self._prep_cmds_issued,
                    "seen_active": self._prep_seen_active,
                    "seen_busy": self._prep_seen_busy,
                },
            }
            return m_drop, IDLE, 0, "R47A_PREP_LOST_HOLD"

        cur_x_b, _cur_y_b = skills.world_to_body_xy(
            (float(row[15]), float(row[16])),
            float(row[skills.FEED_BASE_YAW_IDX]),
            (float(row[8]), float(row[9])),
        )
        actual_retract_m = self._prep_start_x_body - cur_x_b
        err_x_m = cur_x_b - self._prep_target_body_xy[0]
        wrist_a = windup.wrist_lower_box(row[8:11], row[11:15], windup.TABLE_A_BOX)

        # 1. Check wrist clearance to Table A before issuing another move
        if wrist_a is None or wrist_a < skills.PREP_MIN_WRIST_A_EXEC_MM:
            m_go = self._build_carry_handoff(before, f, "wrist_margin_handoff_carry")
            self._staged_r47 = {
                "kind": "prep_step",
                "node": "A",
                "issued_move": False,
                "finish_prep": True,
                "effect": {
                    "node": "A",
                    "kind": "prepare_finished",
                    "outcome": "wrist_margin_stop",
                    "tick": t,
                    "cmds_issued": self._prep_cmds_issued,
                    "seen_active": self._prep_seen_active,
                    "seen_busy": self._prep_seen_busy,
                    "actual_retract_mm": round(actual_retract_m * 1000.0, 2),
                    "err_x_mm": round(err_x_m * 1000.0, 2),
                    "wrist_a_mm": None if wrist_a is None else round(float(wrist_a), 2),
                },
            }
            return m_go, IDLE, 0, "R47A_PREP_WRIST_HANDOFF"

        # 2. Check verified arrival (requires >=1 command, verified shift, within tol)
        reached = bool(
            self._prep_cmds_issued >= 1
            and self._prep_seen_active
            and err_x_m <= skills.PREP_TOL_M
            and actual_retract_m >= skills.PREP_MIN_VERIFIED_SHIFT_M
        )
        if reached:
            m_go = self._build_carry_handoff(before, f, "prepare_reached_carry")
            self._staged_r47 = {
                "kind": "prep_step",
                "node": "A",
                "issued_move": False,
                "finish_prep": True,
                "effect": {
                    "node": "A",
                    "kind": "prepare_finished",
                    "outcome": "reached",
                    "tick": t,
                    "cmds_issued": self._prep_cmds_issued,
                    "seen_active": self._prep_seen_active,
                    "seen_busy": self._prep_seen_busy,
                    "actual_retract_mm": round(actual_retract_m * 1000.0, 2),
                    "err_x_mm": round(err_x_m * 1000.0, 2),
                    "wrist_a_mm": round(float(wrist_a), 2),
                },
            }
            return m_go, IDLE, 0, "R47A_PREP_REACHED_CARRY"

        # 3. Check iteration or time budget cap (NEVER label cap exhaustion as reached!)
        elapsed = t - self._prep_enter_tick
        if self._prep_cmds_issued >= skills.PREP_MAX_CMDS or elapsed >= skills.PREP_TIMEOUT_TICKS:
            outcome = (
                "incomplete_iter_cap"
                if self._prep_cmds_issued >= skills.PREP_MAX_CMDS
                else "incomplete_timeout"
            )
            m_go = self._build_carry_handoff(before, f, f"{outcome}_handoff_carry")
            self._staged_r47 = {
                "kind": "prep_step",
                "node": "A",
                "issued_move": False,
                "finish_prep": True,
                "effect": {
                    "node": "A",
                    "kind": "prepare_finished",
                    "outcome": outcome,
                    "tick": t,
                    "cmds_issued": self._prep_cmds_issued,
                    "seen_active": self._prep_seen_active,
                    "seen_busy": self._prep_seen_busy,
                    "actual_retract_mm": round(actual_retract_m * 1000.0, 2),
                    "err_x_mm": round(err_x_m * 1000.0, 2),
                    "wrist_a_mm": round(float(wrist_a), 2),
                },
            }
            return m_go, IDLE, 0, "R47A_PREP_CAP_HANDOFF"

        # 4. Issue bounded follow-up G1 arm move toward frozen carry target
        m_mv, pkt = self._build_prepare_move(before, row, self._prep_target_world_xyz)
        self._staged_r47 = {
            "kind": "prep_step",
            "node": "A",
            "issued_move": True,
            "finish_prep": False,
        }
        return self._apply_deadline_guard(before, m_mv, pkt, 0, "R47A_PREP_MOVE_STEP", t)

    def _select_route(self, menu: Menu, node: str) -> tuple[Route, str, float, dict[str, Any]]:
        """Resolve route for mode A, AC, or isolated D_FORCED inside the current transaction."""
        t0 = time.perf_counter_ns()
        if self.r47_mode == "A":
            chosen = menu.fixed()
            dt_us = (time.perf_counter_ns() - t0) / 1000.0
            return chosen, "fixed_rule", dt_us, {"selector_reason": "menu.fixed"}

        if self.r47_mode == "D_FORCED":
            dt_us = (time.perf_counter_ns() - t0) / 1000.0
            if self._forced_node == node and self._forced_route in (
                menu.baseline,
                menu.alternative,
            ):
                return (
                    self._forced_route,
                    "d_forced",
                    dt_us,
                    {"selector_reason": f"forced:{self._forced_route.value}"},
                )
            return menu.baseline, "d_baseline", dt_us, {"selector_reason": "unforced_baseline"}

        # Mode AC: synchronous local selector(menu) -> Selection + in-transaction resolve()
        assert self._r47_selector is not None
        try:
            selection = self._r47_selector(menu)
            if not isinstance(selection, Selection):
                raise ValueError("selector did not return Selection")
            chosen = selection.resolve(menu)
            dt_us = (time.perf_counter_ns() - t0) / 1000.0
            return (
                chosen,
                "selector_resolved",
                dt_us,
                {
                    "selector_reason": selection.reason,
                    "estimates": [asdict(e) for e in selection.estimates],
                },
            )
        except Exception as exc:
            dt_us = (time.perf_counter_ns() - t0) / 1000.0
            return (
                menu.baseline,
                "fallback_stale_or_invalid_selection",
                dt_us,
                {"selector_error": f"{type(exc).__name__}:{exc}"},
            )

    def _choose_core(self, before, after, row, packet, source, age_ms):
        self._staged_r47 = None
        t = int(row[0])

        # 1. If an A1 carry-prepare macro-action is actively running, step & verify it first
        if self._prep_active:
            return self._step_carry_prepare(before, row, source)

        # 2. Compute frozen V's single baseline proposal on copy (NEVER calls propose twice!)
        v_m, v_pkt, v_wait, v_reason = super()._choose_core(
            before, after, row, packet, source, age_ms
        )

        # 3. Evaluate read-only snapshot at Node A or Node B
        snap = self._build_snapshot(before, v_m, v_pkt, str(v_reason or ""), row, source)
        if snap.node == "NONE":
            return v_m, v_pkt, v_wait, v_reason

        audit = evaluate_offer(snap)
        self.r47_offers.append(
            {
                "node": audit.node,
                "tick": t,
                "vision_tick": int(source),
                "goal_version": int(self._version),
                "status": audit.status,
                "reason": audit.reason,
                "source_branch": snap.source_branch,
                "baseline": None if audit.menu is None else audit.menu.baseline.value,
                "alternative": (
                    None
                    if (audit.menu is None or audit.menu.alternative is None)
                    else audit.menu.alternative.value
                ),
            }
        )
        if audit.menu is None:
            return v_m, v_pkt, v_wait, v_reason

        menu = audit.menu
        chosen, sel_verdict, sel_us, sel_meta = self._select_route(menu, audit.node)
        base_stage = {
            "kind": "node_decision",
            "node": audit.node,
            "tick": t,
            "vision_tick": int(source),
            "goal_version": int(self._version),
            "baseline": menu.baseline.value,
            "alternative": None if menu.alternative is None else menu.alternative.value,
            "chosen": chosen.value,
            "verdict": sel_verdict,
            "selection_us": round(sel_us, 2),
            "source_branch": snap.source_branch,
            **sel_meta,
        }

        # Keep frozen V untouched when baseline is chosen (including fallback on invalid/unknown)
        if chosen is menu.baseline:
            self._staged_r47 = base_stage
            return v_m, v_pkt, v_wait, v_reason

        # Alternative chosen: construct ONLY the approved candidate on a fresh copy & recheck guards!
        if audit.node == "A" and chosen is Route.PREPARE and audit.prep_spec is not None:
            m_prep, pkt_prep = self._build_prepare_move(
                before, row, audit.prep_spec.target_world_xyz
            )
            m_prep._decide(
                t,
                "R47A_NODE_A",
                "prepare_then_carry",
                start_x_body_mm=round(menu.view.tcp_xy_m[0] * 1000.0, 2),
                target_x_body_mm=round(audit.prep_spec.target_body_xy[0] * 1000.0, 2),
                retract_dx_mm=round(audit.prep_spec.retract_dx_m * 1000.0, 2),
                wrist_a_mm=round(audit.prep_spec.wrist_a_clear_mm, 2),
            )
            self._staged_r47 = {
                **base_stage,
                "prep_spec": audit.prep_spec,
                "start_x_body": menu.view.tcp_xy_m[0],
            }
            return self._apply_deadline_guard(before, m_prep, pkt_prep, 0, "R47A_PREP_MOVE_INIT", t)

        if audit.node == "B" and audit.b_alt is not None:
            f = self._common.unpack_feed(row)
            if chosen is Route.DOCK and audit.b_alt.coupled_dock is not None:
                dock = audit.b_alt.coupled_dock
                need_s = float(audit.b_alt.time_budget_s or skills.T_COUPLED_ORDINARY_S)
                m_dock = self._build_coupled_base_recovery(before, f, dock, need_s)
                new_wps, _ = docking_guard.clamp_station_waypoints(
                    m_dock.walk_wps, float(m_dock.grasp_xy[0])
                )
                m_dock.walk_wps = new_wps
                self._staged_r47 = base_stage
                return self._apply_deadline_guard(before, m_dock, IDLE, 0, "R47A_B_DOCK", t)

            if chosen is Route.ARM:
                m_arm = deepcopy(before)
                m_arm.stale_wait_ticks = 0
                m_arm.recovery_attempts += 1
                m_arm.recovery_actions += 1
                m_arm.grasp_xy = f["obj_pos"][:2].copy()
                m_arm.grasp_z = m_arm._choose_grasp_z(f)
                m_arm.place_xy = m_arm.active_slot_b_xy.copy()
                m_arm._decide(
                    t,
                    "R47A_NODE_B",
                    "arm_recovery_alt",
                    t_rem_s=round(menu.view.remaining_s, 2),
                    t_need=float(audit.b_alt.time_budget_s or skills.T_ARM_ORDINARY_VERIFY_S),
                )
                m_arm._go("REGRASP_B_OPEN", t)
                self._staged_r47 = base_stage
                return self._apply_deadline_guard(before, m_arm, IDLE, 0, "R47A_B_ARM", t)

        # Fail-closed back to V if any internal invariant didn't match
        self._staged_r47 = {**base_stage, "chosen": menu.baseline.value, "verdict": "fail_closed_v"}
        return v_m, v_pkt, v_wait, v_reason
