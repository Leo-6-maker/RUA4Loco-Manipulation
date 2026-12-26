"""R36 G0. Causal R34 B1/H1 providers and a versioned H2 selector seam.

The supervisor owns the task binding and effective-intent timeline. Only the
current goal, filtered observation, and prior public dispositions reach a selector.
The frozen controller owns the G1 primitives. No plant, XR, or evaluator imports.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from rua.harness.mobile import IDLE, MobileRequest, decision_step
from rua.harness.receipts import Unresolved, check_proposal

from ..r35b.b2.provider import PINS, _pinned, require
from ..r35b.b13_policy import RETAIN, _state


def _sha(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Proposal:
    tick: int
    phase: str
    packet: tuple[float, ...]
    cid: int | None
    epoch: int
    reason: str
    state_sha256: str
    goal_xy: tuple[float, float]
    goal_version: int


@dataclass(frozen=True)
class Choice:
    """Append-only interface for a pure D2 or D3 selector. No live object references."""

    phase: str
    row: tuple[float, ...]
    goal_xy: tuple[float, float]
    goal_version: int
    vision_tick: int | None
    previous: tuple[int, int, int, str] | None
    last_observed_active: tuple[int, int, int] | None
    remaining_ticks: int
    sub_iters: int
    attempts: int
    wait_count: int
    available: tuple[str, ...]
    vision_age_ms: float | None = None
    # Causal history of earlier selected D2 samples within this intent/epoch.
    # (feedback tick, visual source tick, EE z, estimated support, last cmd tick).
    d2_history: tuple[tuple[int, int | None, float, int, int], ...] = ()
    wait_elapsed_ticks: int = 0
    last_cmd_tick: int = -1
    phase_enter_tick: int = -1


@dataclass(frozen=True)
class H2Plugin:
    """Source-bound pure function. Reviewer must separately verify its dependencies."""

    select: Callable[[Choice], str]
    source_sha256: str
    max_wait: int
    fixture: bool

    def validate(self):
        require(
            inspect.isfunction(self.select)
            and not self.select.__closure__
            and not self.select.__defaults__
            and not self.select.__kwdefaults__,
            "expected pure module selector",
        )
        require(
            type(self.max_wait) is int
            and 0 <= self.max_wait <= 4200
            and type(self.fixture) is bool,
            "wait contract",
        )
        require(
            hashlib.sha256(Path(inspect.getfile(self.select)).read_bytes()).hexdigest()
            == self.source_sha256,
            "selector source",
        )
        require(self.fixture or self.select is not _one_wait, "fixture is not H2")


def _one_wait(view: Choice):
    return "WAIT" if "WAIT" in view.available and not view.wait_count else "H1"


def fixture():
    """CPU-only selector that waits one D2 opportunity per placement."""
    return H2Plugin(_one_wait, hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 1, True)


def borderline_frames():
    """Synthetic A-table pose at y=-120 mm, strictly between the B and H bounds."""
    rows = []
    for t in range(4):
        f = [0.0] * 52
        f[:6] = [
            float(t),
            1 + t / 100,
            1 + t / 100,
            float(1_000_000_000 + t * 10_000_000),
            2.0,
            1.0,
        ]
        f[8:11] = (0.435, 0.0, 0.60)
        f[14] = f[48] = 1.0
        f[24:26] = (0.044, 0.044)
        f[28] = 15.0
        f[30:33] = (0.435, -0.120, 0.522)
        f[37] = 1.0
        f[45] = 55.0
        rows.append(tuple(f))
    return tuple(rows)


def _reason(before, after, packet):
    new = after.decisions[len(before.decisions) :]
    if new:
        return "|".join(f"{x['point']}={x['choice']}" for x in new)
    if before.phase != after.phase:
        return f"{before.phase}->{after.phase}"
    return ("idle", "move", "cancel", "grip", "hold", "walk")[int(packet[0])]


class Policy:
    """One pending proposal, resolved only by the same session's writer."""

    def __init__(self, request, kind, h2):
        require(
            isinstance(request, MobileRequest)
            and request.max_retries == 3
            and request.deadline_s == 42
            and request.station == "B"
            and request.object_id == "target_cube",
            "R36 request",
        )
        require(kind in ("B1", "H1", "H2"), "policy kind")
        require(
            (kind == "H2" and type(h2) is H2Plugin) or (kind != "H2" and h2 is None),
            "H2 selector required only for H2",
        )
        if h2:
            h2.validate()
        self._h2 = h2
        self._common = _pinned("common34")
        self._code = _pinned("policies34")
        self._base = "B1" if kind == "B1" else "H1"
        self._goal = request.goal_xy
        self._version = 1
        self._applied = 1
        self._model = self._code.EqualSkillDecisionController(
            dict(arm=self._base, duration_ticks=4200, slot_b_xy=list(self._goal)), 0
        )
        self._model.max_recoveries = request.max_retries
        self._binding = dict(
            kind=kind,
            task_id=request.task_id,
            initial_goal_xy=list(self._goal),
            request_sha256=_sha(asdict(request)),
            base=self._base,
            skill="G1",
            max_recoveries=3,
            initial_sha256=_state(self._model),
            policy_sha256=PINS["policies34"],
            common_sha256=PINS["common34"],
            adapter_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            fixture=bool(h2 and h2.fixture),
            selector=dict(
                name=h2.select.__qualname__, sha256=h2.source_sha256, max_wait=h2.max_wait
            )
            if h2
            else None,
        )
        self._tables = (self._model.table_a_bounds, self._model.table_b_bounds)
        self._original_plugin = h2
        self._fields = frozenset(vars(self._model))
        self._halted = False
        self._pending = None
        self._unresolved = False
        self._last = (-1, -math.inf, -1)
        self._previous = None
        self._selected = None
        self._waits = 0
        self._wait_start = None
        self._d2_history = ()
        self._validate(self._model)

    def _validate(self, ctrl):
        if ctrl is self._model and self._last[0] < 0 and self._fields == vars(ctrl).keys():
            require(_state(ctrl) == self._binding["initial_sha256"], "initial state drift")
        require(
            type(ctrl) is self._code.EqualSkillDecisionController
            and self._fields == vars(ctrl).keys()
            and self._tables == (ctrl.table_a_bounds, ctrl.table_b_bounds)
            and self._h2 is self._original_plugin
            and ctrl.arm == self._base
            and ctrl.trace[-1] == (ctrl.phase_enter_tick, ctrl.phase)
            and list(ctrl.place_xy) in (self._binding["initial_goal_xy"], list(self._goal))
            and self._base == self._binding["base"]
            and ((self._h2 is None) == (self._binding["kind"] != "H2"))
            and ctrl.skill == "G1"
            and ctrl.decision == self._base[0]
            and type(ctrl.max_recoveries) is int
            and ctrl.max_recoveries == 3
            and type(ctrl.recovery_attempts) is int
            and 0 <= ctrl.recovery_attempts <= 3
            and ctrl.duration_ticks == 4200
            and ctrl.layout == "two_station_parallel"
            and ctrl.token == 0
            and ctrl.station_b_yaw == 0
            and list(ctrl.slot_b_xy) == self._binding["initial_goal_xy"],
            "effective policy drift",
        )
        if self._applied == self._version:
            require(
                tuple(ctrl.active_slot_b_xy) == self._goal
                and (
                    ctrl.slot_shift_xy is None
                    and ctrl.slot_shift_tick == -1
                    and not ctrl.slot_shifted
                    if self._version == 1
                    else ctrl.slot_shifted
                    and 0 <= ctrl.slot_shift_tick <= self._last[0]
                    and tuple(ctrl.slot_shift_xy) == self._goal
                ),
                "goal drift",
            )

    def identity(self):
        self._validate(self._model)
        return deepcopy(self._binding)

    @property
    def phase(self):
        return self._model.phase

    @property
    def walk_is_carry(self):
        return self._model.walk_is_carry

    def _summary(self, m):
        return dict(
            deepcopy(m.summary()),
            kind=self._binding["kind"],
            fixture=self._binding["fixture"],
            goal_xy=list(self._goal),
            goal_version=self._version,
            unresolved=self._unresolved,
            halted=self._halted,
        )

    def summary(self):
        return self._summary(self._model)

    def staged_summary(self):
        if self._pending is None:
            raise Unresolved("no pending proposal")
        return self._summary(self._pending[1])

    def _choose(self, before, after, row, packet, source, age_ms):
        """Let H2 select only existing actions on observed opportunities.

        The default candidate always comes from frozen H1. No override on
        stale, busy, protected, terminal, exhausted or floor-drop states.
        """
        t = int(row[0])
        waits = self._waits if before.phase == "DESCEND_PLACE" else 0
        if not self._h2 or t >= 4200 or row[29] or row[4] != 2 or row[1] - row[2] > 0.025:
            return after, packet, waits, None
        f = self._common.unpack_feed(row)
        options = ["H1"]
        elapsed = 0 if self._wait_start is None else t - self._wait_start
        if before.phase == "DESCEND_PLACE" and (after.phase == "RELEASE" or packet[0] == 1):
            options.append("RELEASE")
            if max(elapsed, waits) < self._h2.max_wait:
                options.append("WAIT")
            if before.sub_iters < 8:
                options.append("POLISH")
        elif (
            before.phase == "VERIFY_TERMINAL"
            and before.recovery_attempts < 3
            and (
                after.recovery_attempts > before.recovery_attempts
                or after.abort_reason == "unrecoverable_time_infeasible_b"
            )
            and before._on_table(f["obj_pos"], f["obj_support"], 4, before.table_b_bounds)
        ):
            options.extend(["HOLD", "BASE", "ARM"])
        else:
            return after, packet, waits, None
        view = Choice(
            before.phase,
            row,
            self._goal,
            self._version,
            source,
            self._previous,
            self._selected,
            4200 - t,
            before.sub_iters,
            before.recovery_attempts,
            waits,
            tuple(options),
            age_ms,
            self._d2_history,
            elapsed,
            before.last_cmd_tick,
            before.phase_enter_tick,
        )
        action = self._h2.select(view)
        require(type(action) is str and action in options, "unavailable H2 action")
        if action == "H1":
            return after, packet, waits, None
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m._decide(t, "H2_selector", action)
        outgoing = IDLE
        if action == "WAIT":
            waits += 1
        elif action == "RELEASE":
            m._go("RELEASE", t)
        elif action == "POLISH":
            target = f["ee"].copy()
            target[:2] += m.place_xy - f["obj_pos"][:2]
            target[2] = self._code.PLACE_Z
            ref, dur = self._code._damped_ref_step(
                f["ee"], target, f["base_yaw"], "G1", max_ref_norm=0.14
            )
            m.cid += 1
            m.last_cmd_tick = t
            m.sub_iters += 1
            m.inhand_polish_count += 1
            outgoing = self._common.move_pkt(m.cid, f["epoch"], ref, dur, m.token)
        elif action == "HOLD":
            outgoing = m._abort_hold(t, f["epoch"], "H2_refuse_b")
        else:
            m.recovery_attempts += 1
            m.recovery_actions += 1
            m.grasp_xy = f["obj_pos"][:2].copy()
            m.grasp_z = m._choose_grasp_z(f)
            m.place_xy = m.active_slot_b_xy.copy()
            if action == "ARM":
                m._go("REGRASP_B_OPEN", t)
            else:
                m.base_reposition_count += 1
                dock = m._dock_for_target(m.grasp_xy, m.station_b_yaw)
                m._start_walk(
                    f, dock, m.station_b_yaw, "REGRASP_B_OPEN", False, "reposition_nudge_b"
                )
        return m, outgoing, waits, f"H2_{action}"

    def propose(self, row, *, goal_xy, goal_version, vision_tick=None, vision_age_ms=None):
        if self._halted or self._unresolved or self._pending is not None:
            raise Unresolved("pending command or lost receipt")
        self._validate(self._model)
        require(len(row) == 52 and all(map(math.isfinite, row)), "invalid feed")
        t, epoch = int(row[0]), int(row[5])
        require(
            self._last[0] < t == row[0]
            and t >= 0
            and self._last[1] < row[1]
            and row[2] <= row[1] + 1e-9
            and self._last[2] <= epoch == row[5]
            and epoch >= 0
            and row[6] >= 0
            and row[6] == int(row[6]),
            "clock or epoch",
        )
        require(
            vision_tick is None or (type(vision_tick) is int and 0 <= vision_tick <= t),
            "future vision",
        )
        if vision_age_ms is not None:
            require(
                vision_tick is not None
                and type(vision_age_ms) in (int, float)
                and 0 <= vision_age_ms
                and math.isfinite(vision_age_ms),
                "invalid vision age",
            )
            vision_age_ms = float(vision_age_ms)
        require(type(goal_version) is int and goal_version in (1, 2), "goal version")
        goal = tuple(map(float, goal_xy))
        require(len(goal) == 2 and 0.39 < goal[0] < 0.75 and 0.68 < goal[1] < 1.26, "goal bounds")
        if goal_version != self._version:
            require(
                goal_version == self._version + 1
                and goal != self._goal
                and self.phase not in ("DONE", "ABORTED"),
                "invalid intent update",
            )
            self._goal, self._version = goal, goal_version
        require(self._goal == goal, "goal version collision")
        # No wall-clock identifier or event flags are needed by either selector.
        row = tuple(0.0 if i in (3, 46) else float(v) for i, v in enumerate(row))
        if self._selected and self._selected[1] != epoch:
            self._selected = None
        if row[6] and (not self._selected or self._selected[0] != int(row[6])):
            self._selected = (int(row[6]), epoch, t)
        before = self._model
        if self._h2 and (
            before.phase != "DESCEND_PLACE"
            or self._applied != self._version
            or self._last[2] != epoch
        ):
            self._d2_history = ()
        if self._applied != self._version:
            # Publish an effective change on this selected frame only. The
            # supervisor retains it if a local veto rolls back the D4 action.
            before = deepcopy(before)
            before.slot_shift_tick = t
            before.slot_shift_xy = np.array(self._goal, dtype=np.float64)
        stage, packet = decision_step(before, row)
        if stage is None:
            stage = self._model
            waits = self._waits
            reason = "inactive"
        else:
            if self._applied != self._version:
                waits = self._waits
                reason = None
                require(
                    stage.slot_shifted and tuple(stage.active_slot_b_xy) == goal, "unapplied goal"
                )
            else:
                stage, packet, waits, reason = self._choose(
                    before, stage, row, packet, vision_tick, vision_age_ms
                )
            reason = reason or _reason(before, stage, packet)
        self._validate(stage)
        cid = check_proposal(packet, epoch) if packet[0] else None
        require(
            (cid is None and tuple(packet) == IDLE and stage.cid == self._model.cid)
            or (cid is not None and t < 4200 and cid == stage.cid == self._model.cid + 1),
            "command identity",
        )
        if self._h2 and before.phase == "DESCEND_PLACE":
            # A veto cannot erase an observed sample. It must not advance a
            # command counter or charge an uncommitted wait.
            self._d2_history = (
                *self._d2_history[-19:],
                (t, vision_tick, float(row[10]), int(row[37]), before.last_cmd_tick),
            )
        proposal = Proposal(
            t,
            stage.phase,
            tuple(map(float, packet)),
            cid,
            epoch,
            reason,
            _sha(
                [
                    _state(stage),
                    self._goal,
                    self._version,
                    waits,
                    self._previous,
                    self._selected,
                    vision_tick,
                    vision_age_ms,
                    self._d2_history,
                    self._wait_start,
                ]
            ),
            goal,
            goal_version,
        )
        self._last = (t, row[1], epoch)
        self._pending = (proposal, stage, waits)
        return proposal

    def _take(self, p):
        if self._pending is None or self._pending[0] is not p:
            raise Unresolved("foreign or retired proposal")
        _, stage, waits = self._pending
        self._pending = None
        return stage, waits

    def commit(self, proposal):
        stage, self._waits = self._take(proposal)
        self._model = stage
        if stage.phase != "DESCEND_PLACE":
            self._wait_start = None
        elif proposal.reason == "H2_WAIT" and self._wait_start is None:
            self._wait_start = proposal.tick
        if tuple(stage.active_slot_b_xy) == self._goal:
            self._applied = self._version
        if proposal.cid is not None:
            self._previous = (proposal.cid, int(proposal.packet[0]), proposal.epoch, "sent")

    def withdraw(self, proposal, reason):
        require(proposal.cid is not None and type(reason) is str and reason, "missing veto")
        stage, _ = self._take(proposal)
        for k in RETAIN:
            setattr(self._model, k, getattr(stage, k))
        self._previous = (proposal.cid, int(proposal.packet[0]), proposal.epoch, "withdrawn")
        self._halted = reason not in {
            "arm_busy",
            "selection_unobserved",
            "stance",
            "stale_capture",
            "deadline",
            "owner_fenced",
        }

    def unresolved(self, proposal):
        self._take(proposal)
        self._unresolved = True


def provider(request: MobileRequest, kind: str, *, h2: H2Plugin | None = None) -> Policy:
    return Policy(request, kind, h2)
