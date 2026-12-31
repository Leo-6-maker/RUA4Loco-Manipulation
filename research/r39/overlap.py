"""R39: a read-only camera window during one live withdrawal, one opportunity.

The only state transition is an idle transaction instead of the second up.
The ordinary R1 writer, serial VERIFY cache and H1 recovery skills are unchanged.
"""

import math
from copy import deepcopy
from statistics import median

from research.r36b.g1.provider import sha
from research.r37.choice import wrist_lower
from research.r37.records import check
from research.r38.recovery import band
from rua.harness.mobile import IDLE, standing

from .stance import Approach, eligible

WINDOW = 10
WAIT = 3


def inspect_views(history, target, t):
    """Published frames only. A held source never enters the five-sample vote."""
    views = [
        dict(
            tick=k,
            source=src,
            error=1000 * math.dist(r[30:32], target),
            speed=1000 * math.hypot(*r[33:36]),
            table=r[37] == 4,
            free=not r[36],
        )
        for k, src, r in history
        if src is not None and t - WINDOW < k <= t
    ][-5:]
    unique = len({x["source"] for x in views}) == 5
    on_b = unique and all(x["table"] and x["free"] for x in views)
    two = unique and min(x["error"] for x in views[-2:]) > 15
    above = unique and median(x["error"] for x in views) > 18
    slow = unique and median(x["speed"] for x in views) < 15 and views[-1]["speed"] < 15
    fresh = bool(views and views[-1]["tick"] == t)
    return dict(
        views=views,
        unique=unique,
        on_b=on_b,
        two=two,
        above=above,
        slow=slow,
        trend=bool(on_b and two and above and slow),
        fresh=fresh,
    )


def clearance(history, active, t):
    """Six uninterrupted 100 Hz frames. Only vision may be held."""
    h = history[-6:]
    if (
        active is None
        or len(h) != 6
        or h[0][0] < active[0]
        or [v[0] for v in h] != list(range(t - 5, t + 1))
    ):
        return dict(clear=False, continuous=False)
    z0 = active[1]
    rise = min(1000 * (r[10] - z0) for _, _, r in h)
    gaps = [wrist_lower(r[8:11], r[11:15]) for _, _, r in h]
    wrist = min(gaps) if None not in gaps else None
    free = all(not r[36] for _, _, r in h)
    ranges = {s: 1000 * math.dist(r[8:11], r[30:33]) for _, s, r in h if s is not None}
    nearest = min(ranges.values(), default=None)
    ok = bool(
        rise >= 40
        and wrist is not None
        and wrist >= 20
        and free
        and len(ranges) >= 2
        and nearest >= 80
    )
    return dict(
        clear=ok,
        continuous=True,
        min_rise_mm=rise,
        wrist_mm=wrist,
        free=free,
        sources=sorted(ranges),
        min_distance_mm=nearest,
    )


def action(early, elapsed, qualified, current, held):
    if not early or not qualified or elapsed > WAIT:
        return "SERIAL"
    if current:
        return "HANDOFF"
    return "WAIT" if held and elapsed < WAIT else "SERIAL"


class Monitor(Approach):
    def __init__(self, request, arm, stance):
        check(arm in ("P00", "P01", "P10", "P11"), "unregistered timing")
        super().__init__(request, arm, stance)
        self.early = arm[1] == "1"
        self._binding["effect"].update(overlap=sha(__file__), early=self.early)
        self.release = self.up = self.active = self.opportunity = None
        self.history = ()
        self.finished = False

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if p.phase == "RELEASE" and p.packet[0] == 3 and p.packet[7] >= 0.035:
            if self.release is not None:
                self.finished = True
            else:
                self.release = (p.tick, self.scope)
        if (
            not self.finished
            and self.release
            and self.up is None
            and p.phase == "RETRACT"
            and p.packet[0] == 1
            and p.packet[5] > 0
        ):
            self.up = (p.cid, p.tick, evidence["latest_tick"], evidence["send_ns"])

    def ingest(self, frame, goal_version):
        s = super().ingest(frame, goal_version)
        if self.release is None or self.finished:
            return s
        t, r = frame.tick, frame.row
        if (
            self.scope != self.release[1]
            or not r
            or r[4] != 2
            or r[29]
            or self.phase not in ("RELEASE", "RETRACT")
        ):
            self.finished = True
            self.history = ()
            return s
        fresh = (
            s.fresh and not s.gap and t - s.source == 3 and 0 <= frame.vision_age_ms <= 30.000001
        )
        if self.up:
            cid, _, written, ns = self.up
            if (
                self.active is None
                and t > written
                and r[6] == cid
                and min(r[3], frame.arrival_ns) >= ns
            ):
                if 0 <= r[1] - r[2] <= 0.025:
                    self.active = (t, r[10])
                else:
                    self.finished = True
            if self.active is not None and (r[6] != cid or not 0 <= r[1] - r[2] <= 0.025):
                self.finished = True
        self.history = (*self.history[1 - WINDOW :], (t, s.source if fresh else None, r))
        return s

    def commit(self, p):
        super().commit(p)
        if p.reason.startswith("R39_EARLY_"):
            self.reviewed |= p.reason.endswith("_REC")
            self.finished = True

    def _route(self, before, f):
        """Compare D3's time budget with H1 D1 using a disposable controller."""
        t = f["tick"]
        remain = (4200 - t) * 0.01
        obj = f["obj_pos"]
        rules = self._code
        dx, dy = rules._body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
        base = bool(
            abs(dy) > rules.H_ARM_BORDER_DY
            or not rules.H_ARM_BORDER_DX[0] <= dx <= rules.H_ARM_BORDER_DX[1]
        )
        need = rules.T_RECOVER_TABLE_B_BASE_G1 if base else rules.T_RECOVER_TABLE_B_ARM_G1
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m.recovery_attempts += 1
        m.recovery_actions += 1
        m.grasp_xy = obj[:2].copy()
        m.grasp_z = m._choose_grasp_z(f)
        m.place_xy = m.active_slot_b_xy.copy()
        m._decide(t, "D3_recover_b", "attempt_regrasp_b", t_rem_s=round(remain, 2), t_need=need)
        d1 = bool(m._decide_base_vs_arm(f, m.grasp_xy, m.station_b_yaw, "recover_b", remain))
        return m, dict(
            dx_mm=1000 * dx,
            dy_mm=1000 * dy,
            route="BASE" if d1 else "ARM",
            match=base == d1,
            need=need,
            left=4200 - t,
            ordinary=4200 - t >= round(need * 100),
            in_band=band(need, t),
        )

    def _choose(self, before, after, row, packet, source, age_ms):
        native = super()._choose(before, after, row, packet, source, age_ms)
        if self.finished or self.up is None or before.phase != "RETRACT":
            return native
        if not (packet[0] == 1 and packet[5] > 0 and after.phase == "RETRACT"):
            if self.opportunity is not None:
                self.finished = True
            return native
        t = int(row[0])
        if self.opportunity is None:
            self.opportunity = t
        elapsed = t - self.opportunity
        f = self._common.unpack_feed(row)
        vote = inspect_views(self.history, self._goal, t)
        geom = clearance(self.history, self.active, t)
        m, route = self._route(before, f)
        ready = bool(
            eligible(row)
            and standing(row)
            and self.scope == self.release[1] == (int(row[5]), self._version, self._placement)
            and self._applied == self._version
            and self._pending is None
            and self._writing is None
            and not self._unresolved
            and not self._halted
            and not before.safety_stopped
            and not before.aborted
            and not before.claimed_success
            and before.recovery_attempts < before.max_recoveries == 3
            and self.active is not None
            and self.up[0] == row[6]
            and not row[36]
            and row[37] == 4
            and before._on_table(f["obj_pos"], f["obj_support"], 4, before.table_b_bounds)
        )
        dual = bool(
            vote["two"]
            and vote["views"][-2]["source"] >= before.phase_enter_tick
            and t - vote["views"][-2]["tick"] < 18
        )
        exception = bool(self.allow_rec and not self.reviewed and dual and route["in_band"])
        allowed = route["ordinary"] or exception
        ok = bool(vote["trend"] and geom["clear"] and ready and route["match"] and allowed)
        last = self.sources.history[-1]
        held = bool(not last.fresh and not last.gap and (last.dropped or last.missing))
        result = action(self.early, elapsed, ok, vote["fresh"], held)
        output = native
        if result == "HANDOFF":
            check(
                vote["views"][-1]["source"] == source
                and m.cid == before.cid
                and m.recovery_attempts <= 3,
                "new-source handoff",
            )
            if route["route"] == "BASE":
                m.base_reposition_count += 1
                dock = m._dock_for_target(m.grasp_xy, m.station_b_yaw)
                m._start_walk(
                    f, dock, m.station_b_yaw, "REGRASP_B_OPEN", False, "reposition_nudge_b"
                )
            else:
                m._go("REGRASP_B_OPEN", t)
            output = m, IDLE, 0, "R39_EARLY_" + route["route"] + ("_REC" if exception else "_H1")
        elif result == "WAIT":
            output = deepcopy(before), IDLE, 0, "R39_WAIT_NEW"
        else:
            self.finished = True
        self.shadow.append(
            dict(
                kind="overlap",
                tick=t,
                source=source,
                version=self._version,
                epoch=int(row[5]),
                placement=self._placement,
                release=self.release[0],
                up=self.up,
                active=self.active,
                start=self.opportunity,
                elapsed=elapsed,
                held=held,
                vote=vote,
                clearance=geom,
                fields=route,
                ready=ready,
                dual=dual,
                reviewed=self.reviewed,
                exception=exception,
                allowed=allowed,
                qualified=ok,
                base_packet=list(native[1]),
                actual_packet=list(output[1]),
                cid_before=before.cid,
                retries=before.recovery_attempts,
                result=result,
            )
        )
        return output
