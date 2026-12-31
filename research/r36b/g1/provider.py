"""v2 selector behind the immutable B1/H1 controller and the sole public writer."""

import hashlib
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path

from research.r35b.b2.intake import require
from rua.harness.mobile import IDLE, standing

from ..policy import Policy, _sha
from . import handoff, interface, pin
from .interface import REQUIRED, STALE, TOTAL, VERSION, Descent, Sources, View


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Common(Policy):
    def __init__(self, request, kind, *, h2=None):
        super().__init__(request, kind, h2)
        self._convert = None
        if h2:
            if not h2.fixture:
                self._binding["joint_selector_sha256"] = pin.check(h2)
                from research.r36a.g1.contract_v2 import choice_view_from_dict

                self._convert = choice_view_from_dict
            require(h2.max_wait == TOTAL, "wrong wait contract")
        self._binding.update(
            contract=VERSION,
            common_v2=sha(__file__),
            view=sha(interface.__file__),
            projection=sha(handoff.__file__),
            limits=[TOTAL, STALE, REQUIRED],
        )
        self.sources = Sources()
        self.current = None
        self.scope = None
        self.descent = self._candidate = self.last_active_descent = None
        self.sent_bound = None
        self._stale_start = None
        self.choices = []
        self.clocks = []
        self._selected_at = -1
        self.samples = ()
        self.stale_count = 0
        self._placement = 0
        self._writing = None

    def ingest(self, frame, goal_version):
        require(
            self._writing is None and self._pending is None and not frame.protected,
            "pending command or protected",
        )
        t = frame.tick
        self.current = frame
        row = frame.row
        if not row:
            return self.sources.push(frame, None)
        require(
            t == row[0]
            and t == int(t)
            and row[5] == int(row[5])
            and row[5] >= 0
            and row[6] == int(row[6])
            and row[6] >= 0
            and row[37] in (0, 1, 2, 4)
            and type(goal_version) is int
            and goal_version in (1, 2),
            "unbound intermediate sample",
        )
        epoch = int(row[5])
        scope = (epoch, goal_version, self._placement)
        if scope != self.scope:
            if self.scope is not None:
                require(
                    epoch >= self.scope[0] and goal_version >= self.scope[1], "old authorization"
                )
                if epoch != self.scope[0]:
                    self._previous = self._selected = None
            self.descent = self._wait_start = self._stale_start = None
            self.last_active_descent = self.sent_bound = None
            self.samples = ()
            self.stale_count = 0
            self._waits = 0
            self.scope = scope
        if row[6] and (not self._selected or self._selected[0] != row[6]):
            self._selected = int(row[6]), epoch, t
        d = self.descent
        if (
            d
            and d.active_tick is None
            and t > d.tick
            and row[6] == d.cid
            and epoch == d.epoch
            and row[4] == 2
            and 0 <= row[1] - row[2] <= 0.025
            and (
                self.sent_bound is not None
                and t > self.sent_bound[0]
                and row[3] >= self.sent_bound[1]
                and frame.arrival_ns >= self.sent_bound[1]
            )
        ):
            self.last_active_descent = self.descent = replace(d, active_tick=t)
        sample = self.sources.push(frame, scope)
        self.samples = (
            *self.samples[-17:],
            handoff.sample(frame, sample, self._model.last_cmd_tick),
        )
        self.clocks.append((t, sample.source, sample.published, sample.streak))
        return sample

    def propose(self, row, *, goal_xy, goal_version, vision_tick=None, vision_age_ms=None):
        v = self.current
        require(
            v is not None
            and v.row is row
            and self.scope[1] == goal_version
            and v.source_tick == vision_tick
            and v.vision_age_ms == vision_age_ms,
            "unbound v2 input",
        )
        old = self.phase
        p = super().propose(
            row,
            goal_xy=goal_xy,
            goal_version=goal_version,
            vision_tick=vision_tick,
            vision_age_ms=vision_age_ms,
        )
        self._selected_at = p.tick
        self._candidate = None
        if old == "DESCEND_PLACE" and p.packet[0] == 1 and p.packet[5] < 0:
            self._candidate = Descent(
                p.cid, p.epoch, goal_version, p.tick, tuple(row[8:11]), p.packet[3:6]
            )
        return p

    def sent(self, proposal, evidence):
        require(
            self._writing is proposal
            and self._previous == (proposal.cid, int(proposal.packet[0]), proposal.epoch, "sent")
            and evidence["latest_tick"] >= proposal.tick
            and all(type(evidence[k]) is int for k in ("send_ns", "end_ns", "latest_tick"))
            and evidence["end_ns"] >= evidence["send_ns"] >= self.current.arrival_ns,
            "unbound writer clock",
        )
        self._writing = None
        if self.descent is not None and self.descent.cid == proposal.cid:
            self.sent_bound = (evidence["latest_tick"], evidence["send_ns"])

    def commit(self, proposal):
        old = self.phase
        super().commit(proposal)
        if proposal.cid:
            self._writing = proposal
        if self._candidate:
            self.descent = self._candidate
            self.sent_bound = None
        if self.phase == "DESCEND_PLACE" and old != self.phase:
            self._placement += 1
        if self.phase != "DESCEND_PLACE":
            self._stale_start = None
            self.stale_count = 0
        elif proposal.reason == "H2_WAIT":
            sample = self.sources.history[-1]
            if not sample.fresh:
                self.stale_count += 1
                if self._stale_start is None:
                    self._stale_start = proposal.tick

    def _choose(self, before, after, row, packet, source, age_ms):
        t = int(row[0])
        waits = self._waits if before.phase == "DESCEND_PLACE" else 0
        if not self._h2 or t >= 4200 or row[29] or row[4] != 2 or row[1] - row[2] > 0.025:
            return after, packet, waits, None
        f = self._common.unpack_feed(row)
        options = ["H1"]
        elapsed = 0 if self._wait_start is None else t - self._wait_start
        stale = 0 if self._stale_start is None else t - self._stale_start
        sample = self.sources.history[-1]
        if before.phase == "DESCEND_PLACE" and (after.phase == "RELEASE" or packet[0] == 1):
            if (
                standing(row)
                and not row[7]
                and (not self.descent or self.descent.active_tick is not None)
                and elapsed < TOTAL
                and (sample.fresh or stale < STALE)
            ):
                options.append("WAIT")
                if sample.streak >= REQUIRED:
                    options.append("RELEASE")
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
            if standing(row) and not row[7] and not row[36] and row[37] == 4 and row[32] >= 0.45:
                options.extend(["HOLD", "BASE", "ARM"])
        else:
            return after, packet, waits, None
        view = View(
            VERSION,
            before.phase,
            row,
            self._goal,
            self._version,
            source,
            sample.published,
            t - source,
            t - sample.published,
            age_ms,
            t - self._selected_at - 1,
            self.sources.history,
            sample.streak,
            self._previous,
            self._selected,
            self.descent,
            4200 - t,
            before.sub_iters,
            before.recovery_attempts,
            waits,
            elapsed,
            stale,
            before.last_cmd_tick,
            before.phase_enter_tick,
            after.phase,
            tuple(packet),
            tuple(options),
        )
        value = asdict(view)
        data = handoff.project(
            view, self.samples, self.stale_count, self._wait_start, self.sent_bound
        )
        arg = self._convert(data) if self._convert is not None else view
        action = self._h2.select(arg) if len(options) > 1 or self._convert is not None else "H1"
        if self._convert is not None:
            require(_sha(asdict(arg)) == _sha(data), "A view drift")
        require(
            type(action) is str and action in options and value == asdict(view),
            "inadmissible selection",
        )
        self.choices.append(
            dict(
                view=value,
                view_sha256=_sha(value),
                wire=data,
                drive_known=False,
                accepted_basis="unique_active_id_after_send"
                if data["last_applied_descent"]
                and data["last_applied_descent"]["status"] == "accepted"
                else None,
                action=action,
                fallback=len(options) == 1,
                timeout=elapsed >= TOTAL or (not sample.fresh and stale >= STALE),
            )
        )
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
