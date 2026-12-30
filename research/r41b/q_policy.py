"""Stage Q DEV policy: exact R41B V vs single-variable Q (V + EO-RC).

Arm `V` returns the unmodified frozen `R41BPolicy(request, "V")`.
Arm `Q` subclasses `R41BPolicy(request, "V")` and changes ONE predicate ONLY:
intermediate ARM-route clearance in `_evaluate_eo` uses `eo_rc.clearance_arm_recovery`.
All other modules (WG v2, W, T, PD, MV, CD, BASE EO, S30, R41A_BOUNDED30, C2, R1,
G1, H1, System0, and native MuJoCo protections) are 100% identical between V and Q.
"""

from __future__ import annotations

from copy import deepcopy

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.overlap import action as overlap_action
from research.r39.overlap import clearance, inspect_views
from research.r39.stance import eligible
from research.r40 import docking
from research.r41a.stance_fix import stance_clear
from rua.harness.mobile import IDLE

from . import eo_rc
from .policy import R41BPolicy


def select(request, arm: str) -> R41BPolicy:
    check(arm in ("V", "Q"), f"unregistered Stage Q arm: {arm}")
    if arm == "V":
        return R41BPolicy(request, "V")
    return R41BQPolicy(request)


class R41BQPolicy(R41BPolicy):
    """Exact R41BPolicy('V') + single-variable EO-RC intermediate ARM clearance."""

    def __init__(self, request):
        super().__init__(request, "V")
        self.method = "Q"
        self.arm_name = "Q"
        self.use_eo_rc = True
        self._binding["effect"].update(
            method="Q",
            r41b_q_arm="Q",
            use_eo_rc=True,
            r41b_eo_rc=sha(eo_rc.__file__),
            r41b_q_policy=sha(__file__),
        )

    def _evaluate_eo(self, before, after, row, packet, source):
        """Identical to R41APolicy._evaluate_eo except ARM-route clearance uses EO-RC."""
        self._eo_close_on_commit = False
        if self._eo_finished or self._eo_up is None or before.phase != "RETRACT":
            return None
        if self._eo_active is None or int(row[6]) != self._eo_up[0] or bool(row[7]):
            return None
        if not (packet[0] == 1 and packet[5] > 0 and after.phase == "RETRACT"):
            if self._eo_opportunity is not None:
                self._eo_close_on_commit = True
            return None

        t = int(row[0])
        start_tick = t if self._eo_opportunity is None else self._eo_opportunity
        elapsed = t - start_tick
        f = self._common.unpack_feed(row)
        vote = inspect_views(self._eo_history, self._goal, t)
        legacy_geom = clearance(self._eo_history, self._eo_active, t)

        rules = self._code
        obj = f["obj_pos"]
        remain = (4200 - t) * 0.01
        dx, dy = rules._body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
        needs_base = bool(
            abs(dy) > rules.H_ARM_BORDER_DY
            or not rules.H_ARM_BORDER_DX[0] <= dx <= rules.H_ARM_BORDER_DX[1]
        )

        # SINGLE-VARIABLE STAGE Q CHANGE:
        # BASE route retains strict legacy terminal-exit clearance (rise>=40, dist>=80).
        # ARM route uses physically calibrated intermediate regrasp clearance (EO-RC).
        arm_geom = (
            eo_rc.clearance_arm_recovery(self._eo_history, self._eo_active, t)
            if not needs_base
            else None
        )
        geom = arm_geom if arm_geom is not None else legacy_geom

        coupled = (
            docking.coupled_table_b_dock(
                (float(obj[0]), float(obj[1])),
                (float(before.active_slot_b_xy[0]), float(before.active_slot_b_xy[1])),
                before.station_b_yaw,
            )
            if (needs_base and self.use_cd)
            else None
        )
        if needs_base:
            if coupled is not None:
                need_t0, rec_t0 = coupled.single_walk_budget_s, round(coupled.rec_budget_s * 100)
                need_t1, rec_t1 = 11.8, 1100
            else:
                need_t0, rec_t0 = 15.5, 1300
                need_t1, rec_t1 = 15.5, 1300
        else:
            need_t0, rec_t0 = 10.8, 950
            need_t1, rec_t1 = 9.0, 820

        need = need_t1 if self.use_t else need_t0
        rec_lo = rec_t1 if self.use_t else rec_t0
        left = 4200 - t
        ordinary = left >= round(need * 100)
        in_band = rec_lo <= left < round(need * 100)

        m_probe = deepcopy(before)
        m_probe.stale_wait_ticks = 0
        m_probe.recovery_attempts += 1
        m_probe.recovery_actions += 1
        m_probe.grasp_xy = obj[:2].copy()
        m_probe.grasp_z = m_probe._choose_grasp_z(f)
        m_probe.place_xy = m_probe.active_slot_b_xy.copy()
        m_probe._decide(
            t, "D3_recover_b", "attempt_regrasp_b", t_rem_s=round(remain, 2), t_need=need
        )
        d1_base = bool(
            m_probe._decide_base_vs_arm(
                f, m_probe.grasp_xy, m_probe.station_b_yaw, "recover_b", remain
            )
        )
        route_match = needs_base == d1_base

        ready = bool(
            eligible(row)
            and stance_clear(row)
            and self.scope == self._eo_release[1] == (int(row[5]), self._version, self._placement)
            and self._applied == self._version
            and self._pending is None
            and self._writing is None
            and not self._unresolved
            and not self._halted
            and not before.safety_stopped
            and not before.aborted
            and not before.claimed_success
            and before.recovery_attempts < before.max_recoveries == 3
            and not row[36]
            and row[37] == 4
            and before._on_table(obj, f["obj_support"], 4, before.table_b_bounds)
        )
        dual = bool(
            vote["two"]
            and vote["views"][-2]["source"] >= before.phase_enter_tick
            and t - vote["views"][-2]["tick"] < 18
        )
        exception = bool(self.allow_rec and not self.reviewed and dual and in_band)
        allowed = ordinary or exception

        t0_allowed = (left >= round(need_t0 * 100)) or bool(
            self.allow_rec
            and not self.reviewed
            and dual
            and (rec_t0 <= left < round(need_t0 * 100))
        )
        t1_allowed = (left >= round(need_t1 * 100)) or bool(
            self.allow_rec
            and not self.reviewed
            and dual
            and (rec_t1 <= left < round(need_t1 * 100))
        )
        if t0_allowed != t1_allowed:
            self.shadow.append(
                dict(
                    kind="t_divergence",
                    branch="eo",
                    tick=t,
                    source=source,
                    left=left,
                    route="BASE" if needs_base else "ARM",
                    coupled=coupled is not None,
                    use_t=self.use_t,
                    t0_admits=t0_allowed,
                    t1_admits=t1_allowed,
                    t0_need=need_t0,
                    t1_need=need_t1,
                    t0_rec_lo=rec_t0,
                    t1_rec_lo=rec_t1,
                    gates_ok=bool(vote["trend"] and geom["clear"] and ready and route_match),
                )
            )

        ok = bool(vote["trend"] and geom["clear"] and ready and route_match and allowed)
        last = self.sources.history[-1]
        held = bool(not last.fresh and not last.gap and (last.dropped or last.missing))
        res = overlap_action(True, elapsed, ok, vote["fresh"], held)

        eo_rc_rescue = bool(
            arm_geom is not None
            and arm_geom["clear"]
            and not legacy_geom["clear"]
            and res == "HANDOFF"
        )
        self.shadow.append(
            dict(
                kind="overlap_v2",
                tick=t,
                source=source,
                elapsed=elapsed,
                held=held,
                route="BASE" if needs_base else "ARM",
                coupled=coupled is not None,
                need=need,
                left=left,
                ordinary=ordinary,
                exception=exception,
                trend=vote["trend"],
                clear=geom["clear"],
                legacy_clear=legacy_geom["clear"],
                eo_rc_rescue=eo_rc_rescue,
                min_tcp_z_mm=arm_geom.get("min_tcp_z_mm") if arm_geom else None,
                min_rise_mm=geom.get("min_rise_mm"),
                wrist_mm=geom.get("wrist_mm"),
                median_distance_mm=arm_geom.get("median_distance_mm") if arm_geom else None,
                min_distance_mm=geom.get("min_distance_mm"),
                ready=ready,
                result=res,
            )
        )
        if res == "HANDOFF":
            check(
                vote["views"][-1]["source"] == source
                and m_probe.cid == before.cid
                and m_probe.recovery_attempts <= 3,
                "r41b q eo handoff",
            )
            if needs_base:
                if coupled is not None:
                    m_out = self._build_coupled_base_recovery(before, f, coupled, need)
                else:
                    m_out = m_probe
                    m_out.base_reposition_count += 1
                    dock = m_out._dock_for_target(m_out.grasp_xy, m_out.station_b_yaw)
                    m_out._start_walk(
                        f, dock, m_out.station_b_yaw, "REGRASP_B_OPEN", False, "reposition_nudge_b"
                    )
                tag = "BASE" + ("_CD" if coupled is not None else "")
            else:
                m_out = m_probe
                m_out._go("REGRASP_B_OPEN", t)
                tag = "ARM"
            suffix = "_REC" if exception else "_H1"
            return m_out, IDLE, 0, f"R40_EO_EARLY_{tag}{suffix}"
        if res == "WAIT":
            return deepcopy(before), IDLE, 0, "R40_EO_WAIT_NEW"
        self._eo_close_on_commit = True
        return None
