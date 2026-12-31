"""Visible-only deltas to the frozen placement decision. No campaign inputs."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

from research.r36b.g1.provider import sha
from research.r37 import choice
from research.r37.provider import Placement
from research.r37.records import check
from rua.harness.mobile import IDLE


def continue_wait(item, rule, scope_matches, base_current, source_current):
    """Change only a down fallback caused by a stale camera, never release from it."""
    if (
        not scope_matches
        or not base_current
        or source_current
        or not item["ready"]
        or item["action"] != "KEEP"
        or item["candidate"][0] != 1
        or item["candidate"][5] >= 0
        or item["wait_start"] is None
        or item["wait_count"] >= 18
    ):
        return False
    x = choice.Now(**item["now"])
    if x.usable or not 0 < x.wait_age < 18:
        return False
    info = choice.Estimate(**item["estimate"]) if item["estimate"] else None
    # Keep every independent physical and geometric test. Streak remains zero.
    return (
        choice.select(rule, replace(x, usable=True, consecutive=0), info, item["iters"], True)
        == "WAIT"
    )


class Method(Placement):
    def __init__(self, request, method):
        check(method in ("C2", "C3", "A2", "A3"), "unregistered intervention")
        super().__init__(request, "budget" if method in ("A3", "C3") else "stall")
        self.method = method
        self._binding["effect"] = dict(method=method, source=sha(__file__), version=1)
        self.latched = None
        self.shadow = []
        self.forked = False

    def identity(self):
        check(self.method == self._binding["effect"]["method"], "method drift")
        return super().identity()

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        if self.latched and (
            not frame.row
            or self.latched != self.scope
            or frame.row[4] != 2
            or frame.row[29]
            or frame.row[7]
            or (sample.fresh and not sample.gap and frame.vision_age_ms <= 30.000001)
        ):
            self.latched = None
        return sample

    def commit(self, p):
        super().commit(p)
        if p.reason == "R37_WAIT":
            self.latched = self.scope
        elif self.phase != "DESCEND_PLACE" or p.cid:
            self.latched = None

    def withdraw(self, p, reason):
        self.latched = None
        super().withdraw(p, reason)

    def _pair(self, t, source, old, new, **fields):
        if not self.forked:
            self.shadow.append(dict(tick=t, source=source, base=old, actual=new, **fields))
            self.forked = old != new

    def _wait(self, before, t, kind):
        check(self._wait_start is None or 0 < t - self._wait_start < 18, "elapsed wait budget")
        check(t < 4200 and self._waits < 18, "wait exhaustion")
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m._decide(t, "D2_progress", "wait")
        return m, IDLE, self._waits + 1, kind

    def _choose(self, before, after, row, packet, source, age_ms):
        n = len(self.choices)
        base = super()._choose(before, after, row, packet, source, age_ms)
        if len(self.choices) == n:
            return base
        a = self.choices[-1]
        t = a["tick"]
        old = a["action"] if packet[0] else "H1_" + after.phase
        new = old
        result = base
        if self.method in ("A2", "A3"):
            confirmed = bool(
                self.steps
                and len(self.steps) == before.sub_iters == a["confirmed"]
                and self.steps[-1].cid == row[6]
                and self.steps[-1].dz < 0
                and a["now"]["progress"] is not None
                and self._applied == self._version
            )
            fresh = self.sources.history[-1]
            current = fresh.fresh and not fresh.gap and 0 <= age_ms <= 30.000001
            if continue_wait(a, self.rule, self.latched == self.scope, confirmed, current):
                new = "EXTEND"
                result = self._wait(before, t, "R38_EXTEND")
        self._pair(
            t,
            source,
            old,
            new,
            placement=a["placement"],
            epoch=a["epoch"],
            version=a["goal"],
            base_packet=list(base[1]),
            actual_packet=list(result[1]),
            visible=a["now"],
        )
        a["method_action"] = new
        return result
