"""First version of REC. Uses H1's own geometry, retry and motion path."""

from __future__ import annotations

import math
from copy import deepcopy

from research.r36b.g1.provider import sha
from research.r37.records import check
from rua.harness.mobile import IDLE, standing

from .policy import Method

TIME_REFUSAL = "unrecoverable_time_infeasible_b"


def band(needed, tick):
    return {10.8: 950, 15.5: 1300}[needed] <= 4200 - tick < round(100 * needed)


class Recovery(Method):
    """Consider a single exception at the first otherwise terminal D3, never an extra retry."""

    def __init__(self, request):
        super().__init__(request, "C2")
        self.method = "REC"
        self._binding["effect"].update(method=self.method, recovery=sha(__file__))
        self.reviewed = False
        self.images = ()
        self.domain = None

    def ingest(self, frame, goal_version):
        s = super().ingest(frame, goal_version)
        if self.domain != self.scope or not frame.row or self.phase != "VERIFY_TERMINAL":
            self.domain = self.scope
            self.images = ()
        if (
            frame.row
            and self.phase == "VERIFY_TERMINAL"
            and s.fresh
            and not s.gap
            and frame.tick - s.source == 3
            and 0 <= frame.vision_age_ms <= 30.000001
        ):
            self.images = (*self.images[-1:], (s.source, frame.tick, tuple(frame.row[30:32])))
        return s

    def _choose(self, before, after, row, packet, source, age_ms):
        base = super()._choose(before, after, row, packet, source, age_ms)
        if not (
            before.phase == "VERIFY_TERMINAL"
            and after.abort_reason == TIME_REFUSAL
            and packet[0] == 4
            and not self.reviewed
        ):
            return base
        self.reviewed = True
        f = self._common.unpack_feed(row)
        t = f["tick"]
        obj = f["obj_pos"]
        dx, dy = self._code._body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
        need = after.decisions[-1]["t_need"]
        remain = (4200 - t) * 0.01
        errors = [1000 * math.dist(xy, self._goal) for _, _, xy in self.images]
        timely = (
            len(self.images) == 2
            and self.images[-1][:2] == (source, t)
            and self.images[-2][0] < source
            and t - self.images[-2][1] < 18
            and self.images[-2][0] >= before.phase_enter_tick
        )
        clear = bool(
            standing(row)
            and row[4] == 2
            and not row[29]
            and not row[7]
            and not row[36]
            and row[37] == 4
            and row[32] >= 0.45
            and before._on_table(obj, f["obj_support"], 4, before.table_b_bounds)
            and self._applied == self._version
            and self._writing is None
            and self._pending is None
            and not self._unresolved
            and not self._halted
            and not before.safety_stopped
            and t < 4200
            and 0 <= row[1] - row[2] <= 0.025
        )
        allowed = (
            band(need, t)
            and clear
            and timely
            and min(errors) > 15
            and before.recovery_attempts < before.max_recoveries == 3
        )
        route = "HOLD"
        out = base
        if allowed:
            m = deepcopy(before)
            m.stale_wait_ticks = 0
            m.recovery_attempts += 1
            m.recovery_actions += 1
            m.grasp_xy = obj[:2].copy()
            m.grasp_z = m._choose_grasp_z(f)
            m.place_xy = m.active_slot_b_xy.copy()
            m._decide(t, "D3_recover_b", "attempt_regrasp_b", t_rem_s=round(remain, 2), t_need=need)
            # The ordinary H1 D1 heading and reach decision still has the final say.
            base_route = m._decide_base_vs_arm(f, m.grasp_xy, m.station_b_yaw, "recover_b", remain)
            if base_route == (need == 15.5):
                if base_route:
                    route = "BASE"
                    m.base_reposition_count += 1
                    dock = m._dock_for_target(m.grasp_xy, m.station_b_yaw)
                    m._start_walk(
                        f, dock, m.station_b_yaw, "REGRASP_B_OPEN", False, "reposition_nudge_b"
                    )
                else:
                    route = "ARM"
                    m._go("REGRASP_B_OPEN", t)
                check(m.cid == before.cid and m.recovery_attempts <= 3, "recovery budget")
                out = m, IDLE, 0, "R38_REC_" + route
        self._pair(
            t,
            source,
            "HOLD",
            route,
            base_packet=list(base[1]),
            actual_packet=list(out[1]),
            epoch=int(row[5]),
            version=self._version,
            placement=self._placement,
            visible=dict(
                images=self.images,
                errors_mm=errors,
                timely=timely,
                clear=clear,
                dx_mm=1000 * dx,
                dy_mm=1000 * dy,
                need=need,
                remaining_s=remain,
                in_band=band(need, t),
                retries_before=before.recovery_attempts,
            ),
        )
        return out
