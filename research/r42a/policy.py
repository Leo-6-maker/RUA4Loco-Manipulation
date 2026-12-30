"""R42-A Execution Harness policy for S / C / X: frozen B vs V + shared G.1 & G.2.

CRITICAL FAIRNESS & FREEZE INVARIANTS:
  - `B` = frozen `WG_ONLY` + `REC` + `S30` + `R41A_BOUNDED30` + shared R42-A G.1/G.2.
  - `V` = frozen `H40_V2` (`MV, CD, EO, PD, W, T`) + `REC` + `S30` + `R41A_BOUNDED30` + shared R42-A G.1/G.2.
  - Neither `B` nor `V` inherits Stage Q's `EO-RC`!
  - Shared G.1 (`docking_guard`) applies identically to BOTH `B` and `V` on all Station-B
    walks (normal carry, D4 switch, 2nd walk, reposition, and CD), post-settle
    `CHECK_ALIGN_B`, and `PRE_PLACE` entry, without ever granting `B` any of `V`'s
    recovery routes (`CD`, `EO`, `W`, `T`, `PD`, `MV`).
  - Shared G.2 (`_safe_retract_step`) enforces strict verified-clearance handoff:
    `OP_RELEASE` is emitted ONLY when active lift completion is proven, zero pending/
    writing/unresolved/halted state exists, feedback is fresh, AND measured wrist
    clearance >= 70.0 mm. Two lifts or 120 ticks NEVER substitute for clearance proof;
    unverified cases stop issuing new task commands cleanly (no 3rd blind lift, no
    grip-open substitute, no unsafe OP_RELEASE).
"""

from __future__ import annotations

from copy import deepcopy

import numpy as np

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r40 import docking, windup
from research.r41a.stance_fix import stance_clear
from research.r41b import windup_v2
from research.r41b.policy import R41BPolicy
from rua.harness.mobile import IDLE

from . import docking_guard

R42A_SCX_ARMS = ("B", "V")
WG_ACTIVE_WAIT_CAP_TICKS = 120
MAX_NOSE_BACKOFFS_PER_EPISODE = 2


def select(request, arm: str) -> R42APolicy:
    check(arm in R42A_SCX_ARMS, f"unregistered R42-A S/C/X arm: {arm}")
    return R42APolicy(request, arm)


class R42APolicy(R41BPolicy):
    """Frozen R41-B B/V upgraded identically with R42-A G.1 docking & strict G.2 handoff."""

    def __init__(self, request, arm: str):
        super().__init__(request, arm)
        self._binding["effect"].update(
            r42a_common_dock="R42A_SAFE_DOCK_V1",
            r42a_wg_handoff="R42A_STRICT_WG_V2",
            r42a_eo_rc=False,
            r42a_policy=sha(__file__),
            r42a_docking_guard=sha(docking_guard.__file__),
        )
        # Committed-only legal FEED base-x history for online velocity estimation
        self._base_x_hist: list[tuple[int, float]] = []
        # Committed-only nose backoff counter (prevents oscillation)
        self._nose_backoff_count: int = 0
        self._nose_backoff_last_tick: int = -1000
        # Strict G.2 unverified-retract fail-closed latch (triggers Section 8 STOP)
        self._wg_retract_unverified: bool = False
        self._wg_retract_unverified_reason: str = ""

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        r = frame.row
        if r:
            t = int(r[0])
            bx = float(r[15])
            if not self._base_x_hist or self._base_x_hist[-1][0] < t:
                self._base_x_hist.append((t, bx))
                if len(self._base_x_hist) > 25:
                    self._base_x_hist = self._base_x_hist[-25:]
        return sample

    def commit(self, p):
        super().commit(p)
        if p.reason in ("R42A_NOSE_BACKOFF_CHECK", "R42A_NOSE_BACKOFF_PREPLACE"):
            self._nose_backoff_count += 1
            self._nose_backoff_last_tick = p.tick
        elif p.reason == "R42A_WG_RETRACT_UNVERIFIED":
            self._wg_retract_unverified = True
            self._wg_retract_active = False

    def _build_coupled_base_recovery(self, before, f, dock: docking.CoupledDock, t_need: float):
        """Apply identical safe Station-B dock X ceiling to CD when V selects coupled dock."""
        m = super()._build_coupled_base_recovery(before, f, dock, t_need)
        mid_x = 0.5 * (float(m.grasp_xy[0]) + float(m.place_xy[0]))
        new_wps, info = docking_guard.clamp_station_b_waypoints(m.walk_wps, mid_x)
        if info is not None:
            m.walk_wps = new_wps
            self.shadow.append(
                dict(
                    kind="r42a_dock_guard",
                    stage="cd_waypoint_clamp",
                    tick=int(f["tick"]),
                    **info,
                )
            )
        return m

    def _safe_retract_step(self, before, row, source):
        """Strict G.2 WG v2 handoff: OP_RELEASE ONLY on proven active completion + fresh wrist >= 70 mm."""
        t = int(row[0])
        box = self._wg_retract_box or windup.TABLE_A_BOX
        wrist_mm = windup.wrist_lower_box(
            (row[8], row[9], row[10]),
            (row[11], row[12], row[13], row[14]),
            box,
        )
        # Revocation, protection, non-mode-2, or deadline takes immediate priority
        if row[29] or row[4] != 2 or t >= 4200 or self._halted or self._unresolved:
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_HALT"
        # Wait for in-flight write, pending command, or active arm motion
        if self._writing is not None or self._pending is not None or bool(row[7]):
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_WAIT"

        # Active ID confirmation gate: 120 ticks NEVER substitutes for active confirmation!
        if self._wg_retract_cid is not None:
            if not self._wg_retract_seen_active:
                if (t - self._wg_retract_sent_tick) < WG_ACTIVE_WAIT_CAP_TICKS:
                    return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_WAIT_ACTIVE"
                # Active ID never appeared -> fail closed, NO unsafe OP_RELEASE!
                self._wg_retract_unverified_reason = "active_id_unseen"
                self.shadow.append(
                    dict(
                        kind="wg_safe_retract_unverified_halt",
                        reason="active_id_unseen",
                        tick=t,
                        source=source,
                        cid=self._wg_retract_cid,
                        wrist_clear_mm=round(wrist_mm if wrist_mm is not None else -999.0, 2),
                        steps=self._wg_retract_steps,
                    )
                )
                return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_UNVERIFIED"
            if int(row[6]) != self._wg_retract_cid:
                self._wg_retract_unverified_reason = "active_cid_mismatch"
                self.shadow.append(
                    dict(
                        kind="wg_safe_retract_unverified_halt",
                        reason="active_cid_mismatch",
                        tick=t,
                        source=source,
                        expected_cid=self._wg_retract_cid,
                        observed_cid=int(row[6]),
                        wrist_clear_mm=round(wrist_mm if wrist_mm is not None else -999.0, 2),
                        steps=self._wg_retract_steps,
                    )
                )
                return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_UNVERIFIED"

        fresh = 0.0 <= float(row[1]) - float(row[2]) <= 0.025
        # Verified safe handoff: fresh feedback + proven completion + wrist >= 70 mm!
        if wrist_mm is not None and wrist_mm >= windup_v2.SAFE_RETRACT_MIN_WRIST_MM:
            if not (fresh and eligible(row) and stance_clear(row)):
                return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_WAIT_STANCE"
            m = deepcopy(before)
            out = m._abort_hold(
                t,
                int(row[5]),
                "r42a_windup_safe_retract_abort",
                wrist_clear_mm=round(wrist_mm, 2),
                retract_steps=self._wg_retract_steps,
            )
            self.shadow.append(
                dict(
                    kind="wg_safe_retract",
                    action="release",
                    tick=t,
                    source=source,
                    wrist_clear_mm=round(wrist_mm, 2),
                    steps=self._wg_retract_steps,
                    active_cid=self._wg_retract_cid,
                    fresh=fresh,
                )
            )
            return m, out, 0, "R41B_WG_SAFE_RELEASE"

        # Two lifts completed and wrist STILL < 70 mm -> NO 3rd blind lift, NO unsafe OP_RELEASE!
        if self._wg_retract_steps >= windup_v2.SAFE_RETRACT_MAX_STEPS:
            self._wg_retract_unverified_reason = "clearance_below_70mm_after_2_lifts"
            self.shadow.append(
                dict(
                    kind="wg_safe_retract_unverified_halt",
                    reason="clearance_below_70mm_after_2_lifts",
                    tick=t,
                    source=source,
                    wrist_clear_mm=round(wrist_mm if wrist_mm is not None else -999.0, 2),
                    steps=self._wg_retract_steps,
                    active_cid=self._wg_retract_cid,
                )
            )
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_UNVERIFIED"

        # Issue upward mode=2 lift (+85 mm), max 2 lifts
        if not (fresh and eligible(row) and stance_clear(row)):
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_WAIT_STANCE"
        m = deepcopy(before)
        m.cid += 1
        pkt = self._common.move_pkt(
            m.cid,
            int(row[5]),
            np.array([0.0, 0.0, windup_v2.SAFE_RETRACT_DZ_M], dtype=np.float64),
            windup_v2.SAFE_RETRACT_DUR_S,
            m.token,
        )
        m._decide(
            t,
            "R42A_WG",
            "safe_retract_lift",
            wrist_clear_mm=round(wrist_mm if wrist_mm is not None else -999.0, 2),
            step_idx=self._wg_retract_steps + 1,
        )
        self.shadow.append(
            dict(
                kind="wg_safe_retract",
                action="lift",
                tick=t,
                source=source,
                wrist_clear_mm=round(wrist_mm if wrist_mm is not None else -999.0, 2),
                step_idx=self._wg_retract_steps + 1,
                cid=m.cid,
            )
        )
        return m, pkt, 0, "R41B_WG_SAFE_LIFT"

    def _start_nose_backoff(self, before, row, reason_tag: str):
        """Shared clean backward reposition to safe Station-B dock X (identical for B & V)."""
        t = int(row[0])
        self._common.unpack_feed(row)
        target_x = float(before.place_xy[0]) if hasattr(before, "place_xy") else 0.425
        safe_x = docking_guard.safe_station_b_dock_x(target_x)
        safe_y = float(np.clip(float(row[16]), 0.72, 1.22))
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m.base_reposition_count += 1
        dock_xy = np.array([safe_x, safe_y], dtype=np.float64)
        m._decide(
            t,
            "R42A_DOCK_GUARD",
            reason_tag.lower(),
            base_x_mm=round(float(row[15]) * 1000.0, 2),
            margin_cons_mm=round(docking_guard.conservative_nose_margin_mm(float(row[15])), 2),
            safe_dock_x_mm=round(safe_x * 1000.0, 2),
        )
        # Direct single-waypoint backward step (never detour via X_TRANSIT!)
        m.walk_wps = [(dock_xy, float(m.station_b_yaw))]
        m.walk_wp_idx = 0
        m.walk_dest_phase = "CHECK_ALIGN_B"
        m.walk_is_carry = True
        m.walk_cancel_sent = False
        m.carry_lost_ticks = 0
        m._go("WALK_EXEC", t)
        self.shadow.append(
            dict(
                kind="r42a_dock_guard",
                stage=reason_tag.lower(),
                tick=t,
                base_x_mm=round(float(row[15]) * 1000.0, 2),
                margin_cons_mm=round(docking_guard.conservative_nose_margin_mm(float(row[15])), 2),
                safe_dock_x_mm=round(safe_x * 1000.0, 2),
                safe_dock_y_mm=round(safe_y * 1000.0, 2),
            )
        )
        return m, IDLE, 0, reason_tag

    def _choose_core(self, before, after, row, packet, source, age_ms):
        # Strict G.2 fail-closed latch: zero new task commands after unverified retract!
        if self._wg_retract_unverified:
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_UNVERIFIED_HOLD"
        if self._wg_retract_active:
            return self._safe_retract_step(before, row, source)

        t = int(row[0])
        bx = float(row[15])
        by = float(row[16])
        byaw = float(row[40])
        margin_cons = docking_guard.conservative_nose_margin_mm(bx)

        # G.1 Part 3a: Post-settle CHECK_ALIGN_B nose-margin recheck (shared by B & V)
        if (
            before.phase == "CHECK_ALIGN_B"
            and by > docking_guard.APPROACH_Y_MIN_M
            and margin_cons < docking_guard.CHECK_ALIGN_MIN_CONS_MM
            and after.phase == "PRE_PLACE"
            and self._nose_backoff_count < MAX_NOSE_BACKOFFS_PER_EPISODE
            and (t - self._nose_backoff_last_tick) >= 40
            and eligible(row)
            and stance_clear(row)
        ):
            return self._start_nose_backoff(before, row, "R42A_NOSE_BACKOFF_CHECK")

        # G.1 Part 3b: PRE_PLACE entry / arm-proposal nose-margin recheck (shared by B & V)
        if (
            before.phase == "PRE_PLACE"
            and by > docking_guard.APPROACH_Y_MIN_M
            and packet[0] == 1
            and margin_cons < docking_guard.PRE_PLACE_MIN_CONS_MM
            and eligible(row)
            and stance_clear(row)
        ):
            if (
                self._nose_backoff_count < MAX_NOSE_BACKOFFS_PER_EPISODE
                and (t - self._nose_backoff_last_tick) >= 40
            ):
                return self._start_nose_backoff(before, row, "R42A_NOSE_BACKOFF_PREPLACE")
            if margin_cons < docking_guard.HARD_ABORT_CONS_MM:
                self.shadow.append(
                    dict(
                        kind="r42a_dock_guard",
                        stage="preplace_hard_hold",
                        tick=t,
                        base_x_mm=round(bx * 1000.0, 2),
                        margin_cons_mm=round(margin_cons, 2),
                    )
                )
                return deepcopy(before), IDLE, 0, "R42A_NOSE_HARD_HOLD"

        out_m, out_pkt, out_wait, out_reason = super()._choose_core(
            before, after, row, packet, source, age_ms
        )

        # G.1 Part 1: Clamp Station-B final dock waypoint X whenever ANY walk is initialized/updated
        # (covers normal carry, D4 mid-walk switch, 2nd walk, reposition, and CD!)
        if out_m.phase == "WALK_EXEC" and out_m.walk_wps:
            target_x = (
                float(out_m.place_xy[0])
                if out_m.walk_dest_phase in ("CHECK_ALIGN_B", "PRE_PLACE")
                else float(out_m.grasp_xy[0])
            )
            new_wps, info = docking_guard.clamp_station_b_waypoints(out_m.walk_wps, target_x)
            if info is not None:
                out_m.walk_wps = new_wps
                self.shadow.append(
                    dict(
                        kind="r42a_dock_guard",
                        stage="waypoint_clamp",
                        tick=t,
                        phase=before.phase,
                        dest=out_m.walk_dest_phase,
                        **info,
                    )
                )

        # G.1 Part 2: Predictive forward-approach braking & speed taper during WALK_EXEC at Table B
        if (
            before.phase == "WALK_EXEC"
            and out_pkt[0] == 5
            and before.walk_wps
            and before.walk_wp_idx < len(before.walk_wps)
        ):
            tgt_xy, tgt_yaw = before.walk_wps[before.walk_wp_idx]
            is_last = before.walk_wp_idx == len(before.walk_wps) - 1
            vx_w = docking_guard.estimate_world_vx(self._base_x_hist, t, bx, float(row[43]))
            guard = docking_guard.evaluate_walk_approach_guard(
                base_x_m=bx,
                base_y_m=by,
                base_yaw=byaw,
                vx_world=vx_w,
                tgt_xy=tgt_xy,
                tgt_yaw=tgt_yaw,
                is_last=is_last,
                proposed_vx_body=float(out_pkt[3]),
                proposed_vy_body=float(out_pkt[4]),
                proposed_wyaw=float(out_pkt[5]),
                proposed_dur=float(out_pkt[6]),
            )
            if guard["action"] == "early_stop":
                m_stop = deepcopy(before)
                m_stop.walk_wp_idx = len(m_stop.walk_wps)
                if bool(row[38]) and not m_stop.walk_cancel_sent:
                    m_stop.walk_cancel_sent = True
                    m_stop.cancel_count += 1
                    m_stop.cid += 1
                    pkt_stop = self._common.cancel_pkt(m_stop.cid, int(row[5]), m_stop.token)
                    tag = "R42A_DOCK_EARLY_CANCEL"
                else:
                    pkt_stop = IDLE
                    tag = "R42A_DOCK_EARLY_DONE"
                self.shadow.append(
                    dict(
                        kind="r42a_dock_guard",
                        stage="early_stop",
                        tick=t,
                        orig_vx=round(float(out_pkt[3]), 4),
                        orig_vy=round(float(out_pkt[4]), 4),
                        orig_dur=round(float(out_pkt[6]), 3),
                        **guard,
                    )
                )
                return m_stop, pkt_stop, 0, tag
            if guard["action"] == "clamp_walk":
                new_pkt = self._common.walk_pkt(
                    int(out_pkt[1]),
                    int(out_pkt[2]),
                    float(guard["vx_body"]),
                    float(guard["vy_body"]),
                    float(guard["wyaw"]),
                    float(guard["dur"]),
                    out_m.token,
                )
                self.shadow.append(
                    dict(
                        kind="r42a_dock_guard",
                        stage="clamp_walk",
                        tick=t,
                        orig_vx=round(float(out_pkt[3]), 4),
                        orig_vy=round(float(out_pkt[4]), 4),
                        orig_dur=round(float(out_pkt[6]), 3),
                        new_vx=round(float(guard["vx_body"]), 4),
                        new_dur=round(float(guard["dur"]), 3),
                        **guard,
                    )
                )
                return out_m, new_pkt, out_wait, "R42A_DOCK_CLAMP_WALK"

        return out_m, out_pkt, out_wait, out_reason
