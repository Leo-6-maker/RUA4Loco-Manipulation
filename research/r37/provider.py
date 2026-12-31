"""A single intervention at the frozen H1 DESCEND_PLACE decision point."""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import asdict, dataclass, replace

from research.r36b.g1.provider import Common, sha
from rua.harness.mobile import IDLE, standing

from . import choice
from .records import check, digest


@dataclass(frozen=True, slots=True)
class Applied:
    cid: int
    epoch: int
    version: int
    proposal: int
    write: int
    send_ns: int
    start_z: float
    dz: float
    active: int | None = None


class Placement(Common):
    """Commit follows the single public transaction. Only ingest can confirm an ID."""

    def __init__(self, request, rule):
        check(rule in ("original", "limit", "stall", "budget", "attenuation"), "not registered")
        super().__init__(request, "H1")
        self.rule = rule
        self.steps = ()
        self._binding["progress"] = dict(
            rule=rule,
            source=sha(__file__),
            function=sha(choice.__file__),
            base="H1",
            point="DESCEND_PLACE",
            limit=5 if rule == "limit" else 8,
            wait=18 if rule in ("stall", "budget", "attenuation") else 0,
        )
        self._scope_tag = None

    def identity(self):
        check(self.rule == self._binding["progress"]["rule"], "candidate identity")
        return super().identity()

    def ingest(self, frame, goal_version):
        # An intent/epoch change discards all motion evidence, but cannot
        # replenish the waiting allowance of the same physical placement.
        budget = self._wait_start, self._waits
        same_segment = self._scope_tag is not None and self._scope_tag[-1] == self._placement
        sample = super().ingest(frame, goal_version)
        if self.phase == "DESCEND_PLACE" and same_segment:
            self._wait_start, self._waits = budget
        if not frame.row:
            self.steps = ()
            return sample
        if self._scope_tag != self.scope:
            self.steps = ()
            self._scope_tag = self.scope
        if self.steps:
            d = self.steps[-1]
            r = frame.row
            if (
                d.active is None
                and d.cid == r[6]
                and d.epoch == r[5]
                and d.version == goal_version
                and r[4] == 2
                and 0 <= r[1] - r[2] <= 0.025
                and d.write < frame.tick
                and min(r[3], frame.arrival_ns) >= d.send_ns
            ):
                self.steps = (*self.steps[:-1], replace(d, active=frame.tick))
        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if p.phase == "DESCEND_PLACE" and p.packet[0] == 1:
            check(
                self.scope == (p.epoch, p.goal_version, self._placement)
                and self._model.last_cmd_tick == p.tick,
                "wrong descent",
            )
            self.steps = (
                *self.steps,
                Applied(
                    p.cid,
                    p.epoch,
                    p.goal_version,
                    p.tick,
                    evidence["latest_tick"],
                    evidence["send_ns"],
                    self.current.row[10],
                    p.packet[5],
                ),
            )

    def commit(self, p):
        super().commit(p)
        if p.reason == "R37_WAIT" and self._wait_start is None:
            self._wait_start = p.tick
        if self.phase != "DESCEND_PLACE":
            self.steps = ()

    def _choose(self, before, after, row, packet, source, age_ms):
        native = super()._choose(before, after, row, packet, source, age_ms)
        if before.phase != "DESCEND_PLACE" or (packet[0] != 1 and after.phase != "RELEASE"):
            return native
        check(
            self.rule == self._binding["progress"]["rule"] and not row[3] and not row[46],
            "rule/observation drift",
        )
        t = int(row[0])
        h1_point = bool(
            t < 4200
            and row[4] == 2
            and not row[7]
            and not row[29]
            and 0 <= row[1] - row[2] <= 0.025
            and t - before.last_cmd_tick >= 7
        )
        ready = h1_point and standing(row)
        complete = bool(
            self.steps
            and len(self.steps) == before.sub_iters
            and all(
                z.active is not None
                and z.active <= t
                and z.epoch == row[5]
                and z.version == self._version
                and z.proposal >= before.phase_enter_tick
                for z in self.steps
            )
            and self.steps[-1].cid == row[6]
            and self.steps[-1].dz < 0
        )
        fresh = self.sources.history[-1]
        trusted = bool(
            ready
            and complete
            and fresh.fresh
            and not fresh.gap
            and 0 <= age_ms <= 30.000001
            and self._applied == self._version
        )
        xy = 1000 * math.dist(row[30:32], self._goal)
        elapsed = 0 if self._wait_start is None else t - self._wait_start
        x = choice.Now(
            xy,
            1000 * (row[10] - 0.530),
            1000 * (self.steps[-1].start_z - row[10]) if complete else None,
            trusted,
            row[36] == 3,
            row[37] == 4,
            fresh.streak,
            elapsed,
        )
        info = None
        if complete:
            info = choice.estimate(
                row[8:11],
                row[11:15],
                self._goal,
                row[42],
                row[32],
                row[48:52],
                self.steps[0].start_z,
                tuple(k.dz for k in self.steps),
                packet[5],
            )
        result = "KEEP"
        if packet[0] == 1 and (self.rule == "limit" or packet[5] < 0):
            # For C1 replace exactly H1's 8 by 5. The H1 phase transition
            # sends nothing. Opening remains a separate, stance-gated write.
            result = choice.select(
                self.rule, x, info, before.sub_iters, h1_point if self.rule == "limit" else ready
            )
        self.choices.append(
            dict(
                tick=t,
                source=source,
                placement=self._placement,
                epoch=int(row[5]),
                goal=self._version,
                iters=before.sub_iters,
                ready=ready,
                sent=len(self.steps),
                confirmed=sum(s.active is not None for s in self.steps),
                activity=[dict(cid=s.cid, sent=s.write, active=s.active) for s in self.steps],
                step_hash=digest([asdict(k) for k in self.steps]),
                wait_start=self._wait_start,
                wait_count=self._waits,
                now=asdict(x),
                estimate=asdict(info) if info else None,
                default=after.phase,
                candidate=list(packet),
                action=result,
            )
        )
        if result == "KEEP":
            return native
        check(
            (ready or (h1_point and self.rule == "limit")) and packet[0] == 1, "illegal opportunity"
        )
        # Discard *all* speculative H1 counters, decisions and the candidate CID.
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        waits = self._waits
        if result == "RELEASE":
            if self.rule == "limit":
                m._decide(
                    t,
                    "D2_pre_release",
                    "release_max_iter",
                    obj_err_mm=round(xy, 2),
                    t_rem_s=round((4200 - t) * 0.01, 2),
                )
            else:
                m._decide(t, "D2_progress", "release")
            m._go("RELEASE", t)
        else:
            check(result == "WAIT" and elapsed < 18 and waits < 18, "wait limit")
            waits += 1
            m._decide(t, "D2_progress", "wait")
        return m, IDLE, waits, "R37_" + result
