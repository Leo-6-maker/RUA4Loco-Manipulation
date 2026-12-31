"""Composable R40 Execution Harness policy for single-factor ablation and confirmation.

All arms inherit the exact frozen H1 + C2 + S30 (+ optional R38_REC) stack and
sole public R1 writer without modifying System0, G1 skills, or native protections.
"""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import asdict, replace

import numpy as np

from research.r36b.g1.provider import sha
from research.r37.provider import Applied
from research.r37.records import check
from research.r38.recovery import TIME_REFUSAL
from research.r39.overlap import WINDOW, clearance, inspect_views
from research.r39.overlap import action as overlap_action
from research.r39.stance import Approach, eligible
from rua.harness.mobile import IDLE, standing

from . import docking, grasp_verify, verify, windup

ARM_CONFIGS: dict[str, dict[str, bool]] = {
    "BASE": dict(allow_rec=False, wg=False, mv=False, cd=False, eo=False, pd=False, wh=False),
    "BASE_REC": dict(allow_rec=True, wg=False, mv=False, cd=False, eo=False, pd=False, wh=False),
    "WG_ONLY": dict(allow_rec=True, wg=True, mv=False, cd=False, eo=False, pd=False, wh=False),
    "CD_ONLY": dict(allow_rec=True, wg=True, mv=True, cd=True, eo=False, pd=False, wh=False),
    "EO_ONLY": dict(allow_rec=True, wg=True, mv=False, cd=False, eo=True, pd=False, wh=False),
    "H40": dict(allow_rec=True, wg=True, mv=True, cd=True, eo=True, pd=False, wh=False),
    "H40_V2": dict(allow_rec=True, wg=True, mv=True, cd=True, eo=True, pd=True, wh=True),
}


def select(request, arm: str) -> R40Policy:
    check(arm in ARM_CONFIGS, "unregistered R40 arm")
    return R40Policy(request, arm)


class R40Policy(Approach):
    """Composable R40 Execution Harness built on frozen H1 + C2 + S30 (+ REC)."""

    def __init__(self, request, arm: str):
        cfg = ARM_CONFIGS[arm]
        super().__init__(request, "S30", stance="S30")
        self.method = arm
        self.allow_rec = cfg["allow_rec"]
        self.use_wg = cfg["wg"]
        self.use_mv = cfg["mv"]
        self.use_cd = cfg["cd"]
        self.use_eo = cfg["eo"]
        self.use_pd = cfg["pd"]
        self.use_wh = cfg["wh"]
        self._binding["effect"].update(
            method=arm,
            stance="S30",
            allow_rec=self.allow_rec,
            use_wg=self.use_wg,
            use_mv=self.use_mv,
            use_cd=self.use_cd,
            use_eo=self.use_eo,
            r40_policy=sha(__file__),
            r40_windup=sha(windup.__file__),
            r40_docking=sha(docking.__file__),
            r40_verify=sha(verify.__file__),
        )
        if self.use_pd or self.use_wh:
            self._binding["effect"].update(
                use_pd=self.use_pd,
                use_wh=self.use_wh,
                r40_grasp_verify=sha(grasp_verify.__file__),
            )

        # WG: grasp descent tracking (DESCEND_GRASP & REGRASP_B_DESCEND)
        self._grasp_steps: tuple[Applied, ...] = ()
        self._grasp_phase: str | None = None
        self._grasp_scope = None

        # MV: multi-frame fresh verification views in VERIFY_TERMINAL
        self._verify_views: tuple[tuple[int, int, float], ...] = ()
        self._verify_holds: int = 0
        self._verify_domain = None

        # CD: track whether coupled BASE time exception was reviewed
        self._cd_reviewed: bool = False

        # EO: fixed post-active early-overlap state (mirrors R39 Monitor with race fix)
        self._eo_release = None
        self._eo_up = None
        self._eo_active = None
        self._eo_opportunity: int | None = None
        self._eo_history: tuple = ()
        self._eo_finished: bool = False
        self._eo_close_on_commit: bool = False

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        r = frame.row
        t = frame.tick

        # --- 1. WG grasp descent active-ID confirmation ---
        if not r or self.phase not in ("DESCEND_GRASP", "REGRASP_B_DESCEND"):
            self._grasp_steps = ()
            self._grasp_phase = None
            self._grasp_scope = None
        else:
            if self._grasp_scope != self.scope or self._grasp_phase != self.phase:
                self._grasp_steps = ()
                self._grasp_phase = self.phase
                self._grasp_scope = self.scope
            if self._grasp_steps:
                d = self._grasp_steps[-1]
                if (
                    d.active is None
                    and d.cid == r[6]
                    and d.epoch == r[5]
                    and d.version == goal_version
                    and r[4] == 2
                    and 0.0 <= r[1] - r[2] <= 0.025
                    and d.write < t
                    and min(r[3], frame.arrival_ns) >= d.send_ns
                ):
                    self._grasp_steps = (*self._grasp_steps[:-1], replace(d, active=t))

        # --- 2. MV verification fresh-frame buffer ---
        if not r or self.phase != "VERIFY_TERMINAL" or self._verify_domain != self.scope:
            self._verify_domain = self.scope if self.phase == "VERIFY_TERMINAL" else None
            self._verify_views = ()
            self._verify_holds = 0
        if (
            r
            and self.phase == "VERIFY_TERMINAL"
            and sample.fresh
            and not sample.gap
            and t - sample.source == 3
            and 0.0 <= frame.vision_age_ms <= 30.000001
            and not r[36]
            and r[37] == 4
        ):
            err_mm = 1000.0 * math.dist(r[30:32], self._goal)
            self._verify_views = (*self._verify_views[-19:], (t, sample.source, err_mm))

        # --- 3. EO retract observation & first-up active tracking ---
        if self._eo_release is not None and not self._eo_finished:
            if (
                self.scope != self._eo_release[1]
                or not r
                or r[4] != 2
                or r[29]
                or self.phase not in ("RELEASE", "RETRACT")
            ):
                self._eo_finished = True
                self._eo_history = ()
            else:
                fresh = (
                    sample.fresh
                    and not sample.gap
                    and t - sample.source == 3
                    and 0.0 <= frame.vision_age_ms <= 30.000001
                )
                if self._eo_up is not None:
                    cid, _, written, ns = self._eo_up
                    if (
                        self._eo_active is None
                        and t > written
                        and r[6] == cid
                        and min(r[3], frame.arrival_ns) >= ns
                    ):
                        if 0.0 <= r[1] - r[2] <= 0.025:
                            self._eo_active = (t, r[10])
                        else:
                            self._eo_finished = True
                    if self._eo_active is not None and (
                        r[6] != cid or not 0.0 <= r[1] - r[2] <= 0.025
                    ):
                        self._eo_finished = True
                self._eo_history = (
                    *self._eo_history[1 - WINDOW :],
                    (t, sample.source if fresh else None, r),
                )

        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if p.phase in ("DESCEND_GRASP", "REGRASP_B_DESCEND") and p.packet[0] == 1:
            self._grasp_steps = (
                *self._grasp_steps,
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
            self._grasp_phase = p.phase
            self._grasp_scope = self.scope
        if p.phase == "RELEASE" and p.packet[0] == 3 and p.packet[7] >= 0.035:
            if self._eo_release is not None:
                self._eo_finished = True
            else:
                self._eo_release = (p.tick, self.scope)
        if (
            not self._eo_finished
            and self._eo_release is not None
            and self._eo_up is None
            and p.phase == "RETRACT"
            and p.packet[0] == 1
            and p.packet[5] > 0
        ):
            self._eo_up = (p.cid, p.tick, evidence["latest_tick"], evidence["send_ns"])

    def commit(self, p):
        old_phase = self.phase
        super().commit(p)
        if self.phase not in ("DESCEND_GRASP", "REGRASP_B_DESCEND"):
            self._grasp_steps = ()
            self._grasp_phase = None
            self._grasp_scope = None
        if p.reason == "R40_MV_HOLD":
            self._verify_holds += 1
        if self.phase != "VERIFY_TERMINAL" and old_phase == "VERIFY_TERMINAL":
            self._verify_holds = 0
            self._verify_views = ()
        if p.reason.startswith("R40_CD_"):
            self._cd_reviewed = True
            if p.reason.endswith("_REC"):
                self.reviewed = True
        if p.reason.startswith("R40_EO_EARLY_"):
            self.reviewed |= p.reason.endswith("_REC")
            self._eo_finished = True
            self._eo_close_on_commit = False
        elif p.reason == "R40_EO_WAIT_NEW":
            if self._eo_opportunity is None:
                self._eo_opportunity = p.tick
            self._eo_close_on_commit = False
        elif self._eo_close_on_commit:
            self._eo_finished = True
            self._eo_close_on_commit = False

    def withdraw(self, p, reason):
        self._eo_close_on_commit = False
        super().withdraw(p, reason)

    def _evaluate_wg(self, before, row, packet, source):
        """Reference-windup guard during DESCEND_GRASP / REGRASP_B_DESCEND."""
        t = int(row[0])
        ready = bool(
            eligible(row)
            and standing(row)
            and self._applied == self._version
            and self._pending is None
            and self._writing is None
            and not self._unresolved
            and not self._halted
            and not before.safety_stopped
            and not before.aborted
        )
        complete = bool(
            self._grasp_steps
            and self._grasp_phase == before.phase
            and self._grasp_scope == self.scope
            and all(
                s.active is not None
                and s.active <= t
                and s.epoch == row[5]
                and s.version == self._version
                and s.proposal >= before.phase_enter_tick
                for s in self._grasp_steps
            )
            and self._grasp_steps[-1].cid == row[6]
        )
        confirmed_down = tuple(s.dz for s in self._grasp_steps if s.dz < 0.0)
        if not (ready and complete and confirmed_down):
            return None
        box = windup.TABLE_A_BOX if before.phase == "DESCEND_GRASP" else windup.TABLE_B_BOX
        metrics = windup.evaluate_grasp_windup(
            tcp=(row[8], row[9], row[10]),
            xyzw=(row[11], row[12], row[13], row[14]),
            grasp_xy=(float(before.grasp_xy[0]), float(before.grasp_xy[1])),
            grasp_z=float(before.grasp_z),
            table_box=box,
            start_z=self._grasp_steps[0].start_z,
            prev_z=self._grasp_steps[-1].start_z,
            confirmed_down_dz=confirmed_down,
            proposed_dz=float(packet[5]),
        )
        decision = windup.decide_windup_action(metrics)
        self.shadow.append(
            dict(
                kind="windup",
                tick=t,
                source=source,
                phase=before.phase,
                cid_before=before.cid,
                metrics=asdict(metrics),
                decision=decision,
            )
        )
        if decision == "KEEP":
            return None
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        if decision == "CLOSE_GRIP":
            next_phase = "CLOSE_GRIP" if before.phase == "DESCEND_GRASP" else "REGRASP_B_CLOSE"
            m._decide(
                t,
                "R40_WG",
                "close_grip",
                windup_debt_mm=round(metrics.windup_debt_mm, 2),
                projected_debt_mm=round(metrics.projected_debt_mm, 2),
                wrist_clear_mm=round(metrics.wrist_clear_mm or -999.0, 2),
            )
            m._go(next_phase, t)
            return m, IDLE, 0, "R40_WG_CLOSE"
        out = m._abort_hold(
            t,
            int(row[5]),
            "r40_windup_unsafe_grasp",
            windup_debt_mm=round(metrics.windup_debt_mm, 2),
            wrist_clear_mm=round(metrics.wrist_clear_mm or -999.0, 2),
        )
        return m, out, 0, "R40_WG_ABORT"

    def _build_coupled_base_recovery(self, before, f, dock: docking.CoupledDock, t_need: float):
        """Construct single-dock coupled BASE recovery transition on Table B."""
        t = f["tick"]
        remain = (4200 - t) * 0.01
        obj = f["obj_pos"]
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m.recovery_attempts += 1
        m.recovery_actions += 1
        m.base_reposition_count += 1
        m.grasp_xy = obj[:2].copy()
        m.grasp_z = m._choose_grasp_z(f)
        m.place_xy = m.active_slot_b_xy.copy()
        m._decide(
            t,
            "R40_CD_recover_b",
            "coupled_base_dock",
            t_rem_s=round(remain, 2),
            t_need=t_need,
            dock=[round(dock.dock_x, 4), round(dock.dock_y, 4)],
            dy_grasp_mm=round(dock.dy_grasp_mm, 2),
            dy_place_mm=round(dock.dy_place_mm, 2),
        )
        dock_xy = np.array([dock.dock_x, dock.dock_y], dtype=np.float64)
        m._start_walk(
            f,
            dock_xy,
            m.station_b_yaw,
            next_phase="REGRASP_B_OPEN",
            is_carry=False,
            tag="coupled_reposition_b",
        )
        check(m.cid == before.cid and m.recovery_attempts <= 3, "coupled recovery budget")
        return m

    def _evaluate_eo(self, before, after, row, packet, source):
        """Fixed post-active early-overlap handoff during first RETRACT."""
        self._eo_close_on_commit = False
        if self._eo_finished or self._eo_up is None or before.phase != "RETRACT":
            return None
        # CRITICAL R40 FIX (resolves R39 same-tick proposal race):
        # Never evaluate or consume the one-shot opportunity until the first RETRACT
        # command is confirmed active in feedback AND its interpolation has finished.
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
                need = 11.8 if self.use_wh else coupled.single_walk_budget_s
                rec_lo = 1100 if self.use_wh else round(coupled.rec_budget_s * 100)
            else:
                need = 15.5
                rec_lo = 1300
        else:
            need = 9.0 if self.use_wh else 10.8
            rec_lo = 820 if self.use_wh else 950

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
            and standing(row)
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
                "r40 eo handoff",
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

    def _choose(self, before, after, row, packet, source, age_ms):
        self._eo_close_on_commit = False

        # 1. WG: Reference-Windup-Aware Grasp Guard (DESCEND_GRASP & REGRASP_B_DESCEND)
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
        # (fixes frozen VisionStream 26.0 mm jaw ceiling misclassifying 44 mm sideways
        # cube grasps held at 16 N in mid-air as drops in CHECK_ALIGN_B or LIFT).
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

        # 1c. WH: Early free-space waypoint-to-descent handoff (PRE_PLACE & REGRASP_B_PRE)
        if (
            self.use_wh
            and before.phase in ("PRE_PLACE", "REGRASP_B_PRE")
            and packet[0] == 1
            and eligible(row)
            and standing(row)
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
            and standing(row)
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
            and standing(row)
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

        # 4. CD: Coupled Dual-Envelope Docking on Table B BASE recovery
        if self.use_cd and before.phase == "VERIFY_TERMINAL" and eligible(row) and standing(row):
            f = self._common.unpack_feed(row)
            t = f["tick"]
            obj = f["obj_pos"]
            # Case 4a: H1 already accepted BASE recovery -> upgrade to coupled single-dock!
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

            # Case 4b: H1 refused BASE recovery on 15.5 s threshold, but single-dock fits!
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
                    cd_need = 11.8 if self.use_wh else coupled.single_walk_budget_s
                    cd_rec = 11.0 if self.use_wh else coupled.rec_budget_s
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

        # 4c. WH-calibrated ARM time feasibility in VERIFY_TERMINAL:
        # When WH accelerates ARM recovery from ~10.8 s down to ~7.8 s, allow
        # Table B ARM recovery down to 8.2 s (with dual fresh source confirmation).
        if (
            self.use_wh
            and before.phase == "VERIFY_TERMINAL"
            and after.abort_reason == TIME_REFUSAL
            and packet[0] == 4
            and after.decisions
            and after.decisions[-1].get("t_need") == 10.8
            and before.recovery_attempts < before.max_recoveries == 3
            and eligible(row)
            and standing(row)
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
                        t, "D3_recover_b", "attempt_regrasp_b", t_rem_s=round(remain, 2), t_need=8.2
                    )
                    if not m._decide_base_vs_arm(
                        f, m.grasp_xy, m.station_b_yaw, "recover_b", remain
                    ):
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
        out = super()._choose(before, after, row, packet, source, age_ms)
        # 7. Universal pre-write stance hold: never pass an arm/grip/release packet
        # to mobile.py while not standing(row) or unsettled (prevents transient stance
        # ValueError crashes like R38 NR03 or R40M1_02 tick 4162 during arm-table sway).
        out_pkt = out[1]
        if (
            out_pkt[0] in (1, 3, 4)
            and row[0] < 4200
            and row[4] == 2
            and not row[29]
            and (not standing(row) or row[28] != 15 or row[38])
        ):
            t = int(row[0])
            self.shadow.append(
                dict(
                    kind="stance_hold",
                    tick=t,
                    phase=before.phase,
                    op=int(out_pkt[0]),
                    speed=row[43],
                    stable=row[45],
                    feet=row[28],
                    walk_busy=row[38],
                    yaw_rate=row[41],
                )
            )
            return (
                deepcopy(before),
                IDLE,
                self._waits if before.phase == "DESCEND_PLACE" else 0,
                "R40_STANCE_HOLD",
            )
        return out
