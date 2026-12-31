"""R41-A composable Execution Harness built cleanly on frozen R40 H.

Decouples R40's `use_wh` into two orthogonal switches (`use_w` for free-space
waypoint handoff and `use_t` for time-budget admission thresholds), enforces the
shared bounded non-initial stance hold (`R41A_STANCE_HOLD`), and logs per-branch
threshold divergences without altering frozen System0, G1, H1, C2, R1, or S30.
"""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import asdict

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r38.recovery import TIME_REFUSAL
from research.r39.overlap import action as overlap_action
from research.r39.overlap import clearance, inspect_views
from research.r39.stance import Approach, eligible
from research.r40 import docking, grasp_verify, verify
from research.r40.policy import R40Policy
from rua.harness.mobile import IDLE

from .stance_fix import STANCE_CAP_TICKS, stance_clear, stance_hold_action

# Exact arm switch table for Stages A, F, C.
# Note: V_A, V_B, W1T1, and V share the EXACT same effective switches!
ARM_CONFIGS: dict[str, dict[str, object]] = {
    "V_A": dict(
        base="H40_V2",
        allow_rec=True,
        wg=True,
        mv=True,
        cd=True,
        eo=True,
        pd=True,
        w=True,
        t=True,
        effective="W1T1",
    ),
    "V_B": dict(
        base="H40_V2",
        allow_rec=True,
        wg=True,
        mv=True,
        cd=True,
        eo=True,
        pd=True,
        w=True,
        t=True,
        effective="W1T1",
    ),
    "W0T0": dict(
        base="H40_V2",
        allow_rec=True,
        wg=True,
        mv=True,
        cd=True,
        eo=True,
        pd=True,
        w=False,
        t=False,
        effective="W0T0",
    ),
    "W1T0": dict(
        base="H40_V2",
        allow_rec=True,
        wg=True,
        mv=True,
        cd=True,
        eo=True,
        pd=True,
        w=True,
        t=False,
        effective="W1T0",
    ),
    "W0T1": dict(
        base="H40_V2",
        allow_rec=True,
        wg=True,
        mv=True,
        cd=True,
        eo=True,
        pd=True,
        w=False,
        t=True,
        effective="W0T1",
    ),
    "W1T1": dict(
        base="H40_V2",
        allow_rec=True,
        wg=True,
        mv=True,
        cd=True,
        eo=True,
        pd=True,
        w=True,
        t=True,
        effective="W1T1",
    ),
    "B": dict(
        base="WG_ONLY",
        allow_rec=True,
        wg=True,
        mv=False,
        cd=False,
        eo=False,
        pd=False,
        w=False,
        t=False,
        effective="WG_ONLY",
    ),
    "V": dict(
        base="H40_V2",
        allow_rec=True,
        wg=True,
        mv=True,
        cd=True,
        eo=True,
        pd=True,
        w=True,
        t=True,
        effective="W1T1",
    ),
}


def select(request, arm: str) -> R41APolicy:
    check(arm in ARM_CONFIGS, f"unregistered R41-A arm: {arm}")
    return R41APolicy(request, arm)


class R41APolicy(R40Policy):
    """R41-A policy: R40Policy with orthogonal (use_w, use_t) and bounded stance fix."""

    def __init__(self, request, arm: str):
        cfg = ARM_CONFIGS[arm]
        super().__init__(request, str(cfg["base"]))
        self.method = arm
        self.effective_arm = str(cfg["effective"])
        self.allow_rec = bool(cfg["allow_rec"])
        self.use_wg = bool(cfg["wg"])
        self.use_mv = bool(cfg["mv"])
        self.use_cd = bool(cfg["cd"])
        self.use_eo = bool(cfg["eo"])
        self.use_pd = bool(cfg["pd"])
        self.use_w = bool(cfg["w"])
        self.use_t = bool(cfg["t"])
        self.use_wh = self.use_w and self.use_t
        self._binding["effect"].update(
            method=arm,
            effective_arm=self.effective_arm,
            stance="S30+R41A_BOUNDED30",
            allow_rec=self.allow_rec,
            use_wg=self.use_wg,
            use_mv=self.use_mv,
            use_cd=self.use_cd,
            use_eo=self.use_eo,
            use_pd=self.use_pd,
            use_w=self.use_w,
            use_t=self.use_t,
            use_wh=self.use_wh,
            r41a_policy=sha(__file__),
            r41a_stance_fix=sha(stance_hold_action.__code__.co_filename),
        )
        if self.use_pd or self.use_w or self.use_t:
            self._binding["effect"]["r40_grasp_verify"] = sha(grasp_verify.__file__)

        # Bounded non-initial stance hold state (first PRE_GRASP stays untouched in Approach S30)
        self._stance_since: int | None = None
        self._stance_origin = None
        self._stance_key: tuple[str, int, int] | None = None
        self._stance_used_keys: set[tuple[str, int, int]] = set()
        self._stance_closed: bool = False
        self._stance_invalidated: bool = False

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        if self._stance_since is not None and not self._stance_closed and frame.row:
            if frame.row[4] != 2 or self.scope != self._stance_origin:
                self._stance_invalidated = True
        return sample

    def _stance_finish(self, m, row):
        if (
            eligible(row)
            and stance_clear(row)
            and not self._stance_invalidated
            and self._stance_origin == self.scope
        ):
            m.cid += 1
            out = self._common.release_pkt(m.cid, int(row[5]), m.token)
            return m, out, 0, "R41A_STANCE_DECLINE_RELEASE"
        return m, IDLE, 0, "R41A_STANCE_DECLINE"

    def _stance_decline(self, before, row, why: str):
        t = int(row[0])
        m = deepcopy(before)
        m.aborted = True
        m.abort_reason = "r41a_stance_" + why
        m.claimed_success = False
        m.done_tick = t
        m._decide(t, "refusal", "r41a_stance_latched", reason=m.abort_reason)
        m._go("ABORTED", t)
        self._stance_since = None
        self._stance_closed = True
        return self._stance_finish(m, row)

    def _evaluate_eo(self, before, after, row, packet, source):
        """Exact R40 EO branch with `self.use_t` decoupled from `self.use_w` + T-divergence log."""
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
        geom = clearance(self._eo_history, self._eo_active, t)

        rules = self._code
        obj = f["obj_pos"]
        remain = (4200 - t) * 0.01
        dx, dy = rules._body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
        needs_base = bool(
            abs(dy) > rules.H_ARM_BORDER_DY
            or not rules.H_ARM_BORDER_DX[0] <= dx <= rules.H_ARM_BORDER_DX[1]
        )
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

        # Counterfactual T0 vs T1 admission check on identical visible state
        t0_ord = left >= round(need_t0 * 100)
        t0_exc = bool(
            self.allow_rec
            and not self.reviewed
            and dual
            and (rec_t0 <= left < round(need_t0 * 100))
        )
        t0_allowed = t0_ord or t0_exc
        t1_ord = left >= round(need_t1 * 100)
        t1_exc = bool(
            self.allow_rec
            and not self.reviewed
            and dual
            and (rec_t1 <= left < round(need_t1 * 100))
        )
        t1_allowed = t1_ord or t1_exc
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
                ready=ready,
                result=res,
            )
        )
        if res == "HANDOFF":
            check(
                vote["views"][-1]["source"] == source
                and m_probe.cid == before.cid
                and m_probe.recovery_attempts <= 3,
                "r41a eo handoff",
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

    def _choose_core(self, before, after, row, packet, source, age_ms):
        """Core R40 branch logic with `use_w` (1c) strictly orthogonal to `use_t` (4b, 4c, 5)."""
        self._eo_close_on_commit = False

        # 1. WG: Reference-Windup-Aware Grasp Guard
        if (
            self.use_wg
            and before.phase in ("DESCEND_GRASP", "REGRASP_B_DESCEND")
            and packet[0] == 1
            and packet[5] < 0.0
        ):
            wg_out = self._evaluate_wg(before, row, packet, source)
            if wg_out is not None:
                return wg_out

        # 1b. PD: Multi-modal grasp-hold cross-verification against phantom drops
        if (
            self.use_pd
            and before.phase in ("CHECK_ALIGN_B", "LIFT")
            and after.phase == "RECOVER_WAIT_DROP"
            and not packet[0]
            and eligible(row)
        ):
            held, diag = grasp_verify.verify_multimodal_grasp_hold(row)
            self.shadow.append(
                dict(kind="grasp_verify", tick=int(row[0]), phase=before.phase, held=held, **diag)
            )
            if held:
                f = self._common.unpack_feed(row)
                t = f["tick"]
                t_rem_s = max(0.0, (before.duration_ticks - t) * 0.01)
                m = deepcopy(before)
                m.stale_wait_ticks = 0
                if before.phase == "LIFT":
                    m.place_xy = m.active_slot_b_xy.copy()
                    dock_b = m._dock_for_target(m.place_xy, m.station_b_yaw)
                    m._decide(t, "R40_PD", "override_phantom_drop_lift", **diag)
                    m._start_walk(
                        f,
                        dock_b,
                        m.station_b_yaw,
                        next_phase="CHECK_ALIGN_B",
                        is_carry=True,
                        tag="carry_a_to_b",
                    )
                    return m, IDLE, 0, "R40_PD_CARRY"
                m.place_xy = m.active_slot_b_xy.copy()
                m._decide(t, "R40_PD", "override_phantom_drop_b", **diag)
                if m._decide_base_vs_arm(f, m.place_xy, m.station_b_yaw, "station_b", t_rem_s):
                    m.base_reposition_count += 1
                    m.recovery_actions += 1
                    dock_b = m._dock_for_target(m.place_xy, m.station_b_yaw)
                    m._start_walk(
                        f,
                        dock_b,
                        m.station_b_yaw,
                        next_phase="CHECK_ALIGN_B",
                        is_carry=True,
                        tag="reposition_b",
                    )
                    return m, IDLE, 0, "R40_PD_REPOSITION"
                m._go("PRE_PLACE", t)
                return m, IDLE, 0, "R40_PD_PRE_PLACE"

        # 1c. W: Early free-space waypoint-to-descent handoff ONLY (gated by self.use_w!)
        if (
            self.use_w
            and before.phase in ("PRE_PLACE", "REGRASP_B_PRE")
            and packet[0] == 1
            and eligible(row)
            and stance_clear(row)
        ):
            tgt_xy = (
                (float(before.place_xy[0]), float(before.place_xy[1]))
                if before.phase == "PRE_PLACE"
                else (float(before.grasp_xy[0]), float(before.grasp_xy[1]))
            )
            handoff_ok, diag = grasp_verify.should_handoff_waypoint(
                before.phase, (row[8], row[9], row[10]), tgt_xy
            )
            if handoff_ok:
                t = int(row[0])
                m = deepcopy(before)
                m.stale_wait_ticks = 0
                next_ph = "DESCEND_PLACE" if before.phase == "PRE_PLACE" else "REGRASP_B_DESCEND"
                m._decide(t, "R40_WH", "handoff_" + next_ph.lower(), **diag)
                m._go(next_ph, t)
                self.shadow.append(
                    dict(
                        kind="waypoint_handoff",
                        tick=t,
                        phase=before.phase,
                        next_phase=next_ph,
                        **diag,
                    )
                )
                return m, IDLE, 0, "R40_WH_" + next_ph

        # 2. EO: Skip redundant GRIP_OPEN in REGRASP_B_OPEN when gripper is already open
        if (
            self.use_eo
            and before.phase == "REGRASP_B_OPEN"
            and not before.phase_cmd_sent
            and packet[0] == 3
            and packet[7] >= 0.035
            and eligible(row)
            and stance_clear(row)
            and not row[36]
        ):
            f = self._common.unpack_feed(row)
            if f["loco_settled_steps"] >= 55 and float(f["grip_q"].mean()) >= 0.040:
                t = f["tick"]
                m = deepcopy(before)
                m.stale_wait_ticks = 0
                m.grasp_xy = f["obj_pos"][:2].copy()
                m.grasp_z = m._choose_grasp_z(f)
                m._decide(
                    t,
                    "R40_EO",
                    "skip_redundant_open",
                    grip_mean=round(float(f["grip_q"].mean()), 4),
                )
                m._go("REGRASP_B_PRE", t)
                self.shadow.append(dict(kind="skip_open", tick=t, source=source))
                return m, IDLE, 0, "R40_EO_SKIP_OPEN"

        # 3. MV: Multi-frame verification guard before irreversible time refusal
        if (
            self.use_mv
            and before.phase == "VERIFY_TERMINAL"
            and after.abort_reason == TIME_REFUSAL
            and packet[0] == 4
            and eligible(row)
            and stance_clear(row)
            and self._applied == self._version
            and self._writing is None
            and self._pending is None
        ):
            t = int(row[0])
            last_s = self.sources.history[-1]
            current_fresh = bool(
                last_s.fresh
                and not last_s.gap
                and t - last_s.source == 3
                and 0.0 <= age_ms <= 30.000001
            )
            hold, diag = verify.should_hold_time_refusal(
                self._verify_views, t, self._verify_holds, current_fresh=current_fresh
            )
            self.shadow.append(dict(kind="verify_guard", tick=t, source=source, hold=hold, **diag))
            if hold:
                m = deepcopy(before)
                m.stale_wait_ticks = 0
                m._decide(t, "R40_MV", "hold_time_refusal", **diag)
                return m, IDLE, 0, "R40_MV_HOLD"

        # 4. CD: Coupled Dual-Envelope Docking on Table B BASE recovery (4b uses self.use_t)
        if (
            self.use_cd
            and before.phase == "VERIFY_TERMINAL"
            and eligible(row)
            and stance_clear(row)
        ):
            f = self._common.unpack_feed(row)
            t = f["tick"]
            obj = f["obj_pos"]
            if (
                after.phase == "WALK_EXEC"
                and after.walk_dest_phase == "REGRASP_B_OPEN"
                and after.recovery_attempts == before.recovery_attempts + 1
                and after.base_reposition_count == before.base_reposition_count + 1
                and not packet[0]
            ):
                coupled = docking.coupled_table_b_dock(
                    (float(after.grasp_xy[0]), float(after.grasp_xy[1])),
                    (float(after.place_xy[0]), float(after.place_xy[1])),
                    before.station_b_yaw,
                )
                if coupled is not None:
                    m = self._build_coupled_base_recovery(
                        before, f, coupled, coupled.single_walk_budget_s
                    )
                    self.shadow.append(
                        dict(
                            kind="coupled_dock",
                            mode="upgrade_h1",
                            tick=t,
                            source=source,
                            dock=asdict(coupled),
                        )
                    )
                    return m, IDLE, 0, "R40_CD_UPGRADE"

            if (
                after.abort_reason == TIME_REFUSAL
                and packet[0] == 4
                and not self._cd_reviewed
                and after.decisions
                and after.decisions[-1].get("t_need") == 15.5
                and before.recovery_attempts < before.max_recoveries == 3
                and not row[36]
                and row[37] == 4
                and row[32] >= 0.45
                and before._on_table(obj, f["obj_support"], 4, before.table_b_bounds)
                and self._applied == self._version
                and self._writing is None
                and self._pending is None
                and not self._unresolved
                and not self._halted
            ):
                coupled = docking.coupled_table_b_dock(
                    (float(obj[0]), float(obj[1])),
                    (float(before.active_slot_b_xy[0]), float(before.active_slot_b_xy[1])),
                    before.station_b_yaw,
                )
                if coupled is not None:
                    left = 4200 - t
                    t0_need, t0_rec = coupled.single_walk_budget_s, coupled.rec_budget_s
                    t1_need, t1_rec = 11.8, 11.0
                    cd_need = t1_need if self.use_t else t0_need
                    cd_rec = t1_rec if self.use_t else t0_rec
                    ordinary_cd = left >= round(cd_need * 100)
                    rec_cd = bool(
                        self.allow_rec
                        and not self.reviewed
                        and round(cd_rec * 100) <= left < round(cd_need * 100)
                    )
                    errors = [1000.0 * math.dist(xy, self._goal) for _, _, xy in self.images]
                    timely = (
                        len(self.images) == 2
                        and self.images[-1][:2] == (source, t)
                        and self.images[-2][0] < source
                        and t - self.images[-2][1] < 18
                        and self.images[-2][0] >= before.phase_enter_tick
                    )
                    t0_ok = left >= round(t0_need * 100) or (
                        self.allow_rec
                        and not self.reviewed
                        and round(t0_rec * 100) <= left < round(t0_need * 100)
                    )
                    t1_ok = left >= round(t1_need * 100) or (
                        self.allow_rec
                        and not self.reviewed
                        and round(t1_rec * 100) <= left < round(t1_need * 100)
                    )
                    if t0_ok != t1_ok:
                        self.shadow.append(
                            dict(
                                kind="t_divergence",
                                branch="verify_cd",
                                tick=t,
                                source=source,
                                left=left,
                                route="BASE",
                                coupled=True,
                                use_t=self.use_t,
                                t0_admits=bool(t0_ok),
                                t1_admits=bool(t1_ok),
                                gates_ok=bool(timely and min(errors) > 15.0),
                            )
                        )
                    if (ordinary_cd or rec_cd) and timely and min(errors) > 15.0:
                        need_use = cd_need if ordinary_cd else cd_rec
                        m = self._build_coupled_base_recovery(before, f, coupled, need_use)
                        self.shadow.append(
                            dict(
                                kind="coupled_dock",
                                mode="admit_single_walk",
                                tick=t,
                                source=source,
                                rec=rec_cd,
                                left=left,
                                dock=asdict(coupled),
                            )
                        )
                        return m, IDLE, 0, ("R40_CD_BASE_REC" if rec_cd else "R40_CD_BASE")

        # 4c. T: WH-calibrated ARM time admission in VERIFY_TERMINAL (gated by self.use_t!)
        if (
            before.phase == "VERIFY_TERMINAL"
            and after.abort_reason == TIME_REFUSAL
            and packet[0] == 4
            and after.decisions
            and after.decisions[-1].get("t_need") == 10.8
            and before.recovery_attempts < before.max_recoveries == 3
            and eligible(row)
            and stance_clear(row)
            and not row[36]
            and row[37] == 4
            and row[32] >= 0.45
            and self._applied == self._version
            and self._writing is None
            and self._pending is None
            and not self._unresolved
            and not self._halted
        ):
            f = self._common.unpack_feed(row)
            t = f["tick"]
            obj = f["obj_pos"]
            left = 4200 - t
            if 820 <= left < 1080 and before._on_table(
                obj, f["obj_support"], 4, before.table_b_bounds
            ):
                errors = [1000.0 * math.dist(xy, self._goal) for _, _, xy in self.images]
                timely = (
                    len(self.images) == 2
                    and self.images[-1][:2] == (source, t)
                    and self.images[-2][0] < source
                    and t - self.images[-2][1] < 18
                    and self.images[-2][0] >= before.phase_enter_tick
                )
                if timely and min(errors) > 15.0:
                    remain = left * 0.01
                    m = deepcopy(before)
                    m.stale_wait_ticks = 0
                    m.recovery_attempts += 1
                    m.recovery_actions += 1
                    m.grasp_xy = obj[:2].copy()
                    m.grasp_z = m._choose_grasp_z(f)
                    m.place_xy = m.active_slot_b_xy.copy()
                    m._decide(
                        t,
                        "D3_recover_b",
                        "attempt_regrasp_b",
                        t_rem_s=round(remain, 2),
                        t_need=8.2,
                    )
                    d1_base = bool(
                        m._decide_base_vs_arm(f, m.grasp_xy, m.station_b_yaw, "recover_b", remain)
                    )
                    if not d1_base:
                        # Under T0, R38_REC already admits 950 <= left < 1080 via Approach;
                        # only left < 950 (or reviewed) diverges between T0 and T1!
                        t0_would_admit = bool(
                            self.allow_rec and not self.reviewed and 950 <= left < 1080
                        )
                        if not t0_would_admit:
                            self.shadow.append(
                                dict(
                                    kind="t_divergence",
                                    branch="wh_arm_admit",
                                    tick=t,
                                    source=source,
                                    left=left,
                                    route="ARM",
                                    coupled=False,
                                    use_t=self.use_t,
                                    t0_admits=False,
                                    t1_admits=True,
                                    gates_ok=True,
                                )
                            )
                        if self.use_t:
                            m._go("REGRASP_B_OPEN", t)
                            self.shadow.append(
                                dict(
                                    kind="wh_arm_admit",
                                    tick=t,
                                    source=source,
                                    left=left,
                                    errors_mm=errors,
                                )
                            )
                            return m, IDLE, 0, "R40_WH_ARM_ADMIT"

        # 5. EO: Post-active early-overlap handoff during RETRACT
        if self.use_eo and before.phase == "RETRACT":
            eo_out = self._evaluate_eo(before, after, row, packet, source)
            if eo_out is not None:
                return eo_out

        # 6. Default: inherit Approach (S30 + optional R38_REC + C2 + H1)
        return Approach._choose(self, before, after, row, packet, source, age_ms)

    def _choose(self, before, after, row, packet, source, age_ms):
        # A. Already latched non-initial stance refusal -> final (only legal OP_RELEASE)
        if self._stance_closed:
            if not before.aborted:
                return self._stance_decline(before, row, "expired")
            return self._stance_finish(deepcopy(before), row)

        # B. Active bounded non-initial stance wait window [t0, t0 + 30]
        if self._stance_since is not None:
            t = int(row[0])
            why = stance_hold_action(
                self._stance_since,
                STANCE_CAP_TICKS,
                not self._stance_invalidated and self.scope == self._stance_origin,
                row,
            )
            self.shadow.append(
                dict(
                    kind="r41a_stance",
                    tick=t,
                    start=self._stance_since,
                    cap=STANCE_CAP_TICKS,
                    phase=before.phase,
                    reason=why,
                    speed=row[43],
                    stable=row[45],
                    feet=row[28],
                    walk_busy=row[38],
                    yaw_rate=row[41],
                    epoch=int(row[5]),
                )
            )
            if why == "recompute":
                if self._stance_key is not None:
                    self._stance_used_keys.add(self._stance_key)
                self._stance_since = None
                self._stance_key = None
                return self._choose_core(before, after, row, packet, source, age_ms)
            if why == "wait":
                return (
                    deepcopy(before),
                    IDLE,
                    self._waits if before.phase == "DESCEND_PLACE" else 0,
                    "R41A_STANCE_WAIT",
                )
            if why in ("protection", "revoked", "deadline"):
                self._stance_since = None
                if why in ("protection", "revoked"):
                    self._stance_closed = True
                base = self._choose_core(before, after, row, packet, source, age_ms)
                if base[1][0] in (1, 2, 3):
                    return deepcopy(before), IDLE, 0, "R41A_STANCE_" + why.upper()
                return base
            return self._stance_decline(before, row, "expired")

        # C. Normal path -> compute core decision, then guard non-initial stance
        out = self._choose_core(before, after, row, packet, source, age_ms)
        # First PRE_GRASP stays exclusively under original R39 S30
        if self.since is not None or self.closed:
            return out
        out_pkt = out[1]
        if (
            out_pkt[0] in (1, 3, 4)
            and row[0] < 4200
            and row[4] == 2
            and not row[29]
            and not stance_clear(row)
        ):
            t = int(row[0])
            key = (before.phase, before.phase_enter_tick, before.sub_iters)
            if key in self._stance_used_keys:
                self.shadow.append(
                    dict(
                        kind="r41a_stance",
                        tick=t,
                        start=t,
                        cap=STANCE_CAP_TICKS,
                        phase=before.phase,
                        reason="repeat_blocked",
                        op=int(out_pkt[0]),
                        speed=row[43],
                        stable=row[45],
                        feet=row[28],
                        walk_busy=row[38],
                        yaw_rate=row[41],
                        epoch=int(row[5]),
                    )
                )
                return self._stance_decline(before, row, "repeat_blocked")
            self._stance_since = t
            self._stance_origin = self.scope
            self._stance_invalidated = False
            self._stance_key = key
            self.shadow.append(
                dict(
                    kind="r41a_stance",
                    tick=t,
                    start=t,
                    cap=STANCE_CAP_TICKS,
                    phase=before.phase,
                    reason="wait",
                    op=int(out_pkt[0]),
                    speed=row[43],
                    stable=row[45],
                    feet=row[28],
                    walk_busy=row[38],
                    yaw_rate=row[41],
                    epoch=int(row[5]),
                )
            )
            return (
                deepcopy(before),
                IDLE,
                self._waits if before.phase == "DESCEND_PLACE" else 0,
                "R41A_STANCE_WAIT",
            )
        return out
