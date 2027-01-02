"""R44 Execution Harness policy: exact 5-arm factorial isolation (B, V, V_RT, V_TV_MF, R2).

Preserves 100% frozen R43 constants (`39.40 s` RT horizon, `86 mm` TV clearance, `4192` deadline
cutoff, `byaw = row[42]`, symmetric `R42B_SAFE_DOCK_V2`, and `R42A_STRICT_WG_V2`) while cleanly
separating the two candidate mechanisms for G1 same-prefix causal attribution and G2/G3 validation:

  - `B`      : Shared-fix strong baseline (`base_arm="B"`, RT=False, TV=False, MF=False).
  - `V`      : Frozen enhanced baseline (`base_arm="V"`, RT=False, TV=False, MF=False).
  - `V_RT`   : `V` + ONLY `t >= 3940` urgent 0.72 s vertical retract (RT=True, TV=False, MF=False).
  - `V_TV_MF`: `V` + ONLY evidence-gated `TV` (`skip_ret2` + `fast_done`, logged separately) + `MF`
               (RT=False, TV=True, MF=True).
  - `R2`     : Complete R2 (`V` + RT + TV + MF; bit-identical constants & semantics to R43 R2).
"""

from __future__ import annotations

import math
from copy import deepcopy

import numpy as np

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r40 import docking, windup
from research.r41a.stance_fix import stance_clear
from research.r41b import windup_v2
from research.r41b.policy import R41BPolicy
from research.r42b import docking_guard
from rua.harness.mobile import IDLE

R44_ARMS = ("B", "V", "V_RT", "V_TV_MF", "R2")
FEED_BASE_YAW_IDX = 42
DEADLINE_CMD_CUTOFF_TICK = 4192
WG_ACTIVE_WAIT_CAP_TICKS = 120
MAX_NOSE_BACKOFFS_PER_EPISODE = 2

# Frozen R2 constants (exact match to R43 R2)
R44_RETRACT_TARGET_Z_M = 0.625
R44_RETRACT_BACK_M = 0.020
R44_RETRACT_REF_Z_MIN_M = 0.140
R44_RETRACT_REF_Z_MAX_M = 0.185
R44_RETRACT_DUR_S = 0.72
R44_URGENT_RETRACT_TICK = 3940

R44_TV_MIN_FRESH_FRAMES = 3
R44_TV_MIN_SPAN_TICKS = 20
R44_TV_MAX_ERR_MM = 12.5
R44_TV_MAX_OBJ_SPD = 0.012
R44_TV_MIN_RISE_MM = 50.0
R44_TV_MIN_DIST_MM = 86.0
R44_TV_MIN_WRIST_B_MM = 30.0
R44_MF_MAX_ERR_MM = 14.5
R44_MF_BYPASS_TICK = 4195

ARM_SWITCHES: dict[str, tuple[str, bool, bool, bool]] = {
    # arm: (base_arm, use_rt, use_tv, use_mf)
    "B": ("B", False, False, False),
    "V": ("V", False, False, False),
    "V_RT": ("V", True, False, False),
    "V_TV_MF": ("V", False, True, True),
    "R2": ("V", True, True, True),
}


def select(request, arm: str) -> R44Policy:
    check(arm in R44_ARMS, f"unregistered R44 arm: {arm}")
    return R44Policy(request, arm)


class R44Policy(R41BPolicy):
    """Unified R44 policy supporting all 5 arms (`B`, `V`, `V_RT`, `V_TV_MF`, `R2`)."""

    def __init__(self, request, arm: str):
        check(arm in R44_ARMS, f"unregistered R44 arm: {arm}")
        base_arm, use_rt, use_tv, use_mf = ARM_SWITCHES[arm]
        super().__init__(request, base_arm)
        self.arm_r44 = arm
        self.use_rt = use_rt
        self.use_tv = use_tv
        self.use_mf = use_mf
        self.method = arm
        self._binding["effect"].update(
            method=arm,
            r44_base_arm=base_arm,
            r44_common_dock="R42B_SAFE_DOCK_V2_FIXED_BYAW42",
            r44_byaw_feed_idx=FEED_BASE_YAW_IDX,
            r44_deadline_cutoff_tick=DEADLINE_CMD_CUTOFF_TICK,
            r44_rt_enabled=use_rt,
            r44_tv_enabled=use_tv,
            r44_mf_enabled=use_mf,
            r44_urgent_retract_tick=R44_URGENT_RETRACT_TICK if use_rt else None,
            r44_tv_min_dist_mm=R44_TV_MIN_DIST_MM if use_tv else None,
            r44_policy=sha(__file__),
            r42b_docking_guard=sha(docking_guard.__file__),
        )
        self._base_x_hist: list[tuple[int, float]] = []
        self._nose_backoff_count: int = 0
        self._nose_backoff_last_tick: int = -1000
        self._wg_retract_unverified: bool = False
        self._wg_retract_unverified_reason: str = ""

        # Committed/ingested TV state (tracked whenever use_tv is True)
        self._ret_scope_key: tuple | None = None
        self._ret_start_ee_z: float | None = None
        self._ret_move1_cid: int | None = None
        self._ret_move1_seen: bool = False
        self._ret_term_views: tuple[tuple[int, int, float], ...] = ()

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        r = frame.row
        t = frame.tick
        if r:
            bx = float(r[15])
            if not self._base_x_hist or self._base_x_hist[-1][0] < t:
                self._base_x_hist.append((t, bx))
                if len(self._base_x_hist) > 25:
                    self._base_x_hist = self._base_x_hist[-25:]

        if not self.use_tv:
            return sample

        if not r or self.phase not in ("RETRACT", "VERIFY_TERMINAL"):
            self._ret_scope_key = None
            self._ret_start_ee_z = None
            self._ret_move1_cid = None
            self._ret_move1_seen = False
            self._ret_term_views = ()
            return sample

        if self.phase == "RETRACT":
            key = (self.scope, int(self._model.phase_enter_tick))
            if key != self._ret_scope_key:
                self._ret_scope_key = key
                self._ret_start_ee_z = float(r[10])
                self._ret_move1_cid = None
                self._ret_move1_seen = False
                self._ret_term_views = ()
        elif self._ret_scope_key is not None and self._ret_scope_key[0] != self.scope:
            self._ret_scope_key = None
            self._ret_start_ee_z = None
            self._ret_move1_cid = None
            self._ret_move1_seen = False
            self._ret_term_views = ()

        if self._ret_move1_cid is not None and int(round(r[6])) == self._ret_move1_cid:
            self._ret_move1_seen = True

        fresh_vis = bool(
            sample.fresh
            and not sample.gap
            and t - sample.source == 3
            and 0.0 <= frame.vision_age_ms <= 30.000001
            and 0.0 <= float(r[1]) - float(r[2]) <= 0.025
        )
        if fresh_vis:
            pad = int(round(r[36]))
            sup = int(round(r[37]))
            obj_spd = float(math.sqrt(r[33] ** 2 + r[34] ** 2 + r[35] ** 2))
            err_mm = 1000.0 * math.dist(r[30:32], self._goal)
            if (
                pad == 0
                and sup == 4
                and obj_spd < R44_TV_MAX_OBJ_SPD
                and err_mm <= R44_TV_MAX_ERR_MM
            ):
                if not self._ret_term_views or self._ret_term_views[-1][1] < sample.source:
                    self._ret_term_views = (*self._ret_term_views[-29:], (t, sample.source, err_mm))
            elif pad != 0 or sup != 4 or obj_spd >= 0.025 or err_mm > 13.5:
                self._ret_term_views = ()

        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if self.use_tv and p.phase == "RETRACT" and p.packet[0] == 1 and p.packet[5] > 0:
            self._ret_move1_cid = p.cid
            self._ret_move1_seen = False

    def commit(self, p):
        super().commit(p)
        if p.reason in (
            "R42B_NOSE_BACKOFF_CHECK_B",
            "R42B_NOSE_BACKOFF_PREPLACE_B",
            "R42B_NOSE_BACKOFF_OPEN_A",
            "R42B_NOSE_BACKOFF_PREGRASP_A",
        ):
            self._nose_backoff_count += 1
            self._nose_backoff_last_tick = p.tick
        elif p.reason == "R42A_WG_RETRACT_UNVERIFIED":
            self._wg_retract_unverified = True
            self._wg_retract_active = False

    def _build_coupled_base_recovery(self, before, f, dock: docking.CoupledDock, t_need: float):
        m = super()._build_coupled_base_recovery(before, f, dock, t_need)
        mid_x = 0.5 * (float(m.grasp_xy[0]) + float(m.place_xy[0]))
        new_wps, info = docking_guard.clamp_station_waypoints(m.walk_wps, mid_x)
        if info is not None:
            m.walk_wps = new_wps
            self.shadow.append(
                dict(
                    kind="r42b_dock_guard",
                    stage="cd_waypoint_clamp",
                    tick=int(f["tick"]),
                    **info,
                )
            )
        return m

    def _safe_retract_step(self, before, row, source):
        """Strict G.2 WG v2 handoff: OP_RELEASE ONLY on proven active completion + wrist >= 70 mm."""
        t = int(row[0])
        box = self._wg_retract_box or windup.TABLE_A_BOX
        wrist_mm = windup.wrist_lower_box(
            (row[8], row[9], row[10]),
            (row[11], row[12], row[13], row[14]),
            box,
        )
        if (
            row[29]
            or row[4] != 2
            or t >= DEADLINE_CMD_CUTOFF_TICK
            or self._halted
            or self._unresolved
        ):
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_HALT"
        if self._writing is not None or self._pending is not None or bool(row[7]):
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_WAIT"

        if self._wg_retract_cid is not None:
            if not self._wg_retract_seen_active:
                if (t - self._wg_retract_sent_tick) < WG_ACTIVE_WAIT_CAP_TICKS:
                    return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_WAIT_ACTIVE"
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

    def _start_nose_backoff(self, before, row, reason_tag: str, *, station: str):
        t = int(row[0])
        self._common.unpack_feed(row)
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m.base_reposition_count += 1
        if station == "B":
            target_x = float(before.place_xy[0]) if hasattr(before, "place_xy") else 0.425
            safe_x = docking_guard.safe_station_dock_x(target_x)
            safe_y = float(np.clip(float(row[16]), 0.72, 1.22))
            dest_yaw = float(m.station_b_yaw)
            dest_phase = "CHECK_ALIGN_B"
            is_carry = True
        else:
            target_x = float(before.grasp_xy[0]) if hasattr(before, "grasp_xy") else 0.435
            safe_x = docking_guard.safe_station_dock_x(target_x)
            safe_y = float(np.clip(float(row[16]), -0.30, 0.16))
            dest_yaw = 0.0
            dest_phase = "OPEN_GRIP"
            is_carry = False
        dock_xy = np.array([safe_x, safe_y], dtype=np.float64)
        m._decide(
            t,
            "R42B_DOCK_GUARD",
            reason_tag.lower(),
            station=station,
            base_x_mm=round(float(row[15]) * 1000.0, 2),
            margin_cons_mm=round(docking_guard.conservative_nose_margin_mm(float(row[15])), 2),
            safe_dock_x_mm=round(safe_x * 1000.0, 2),
        )
        m.walk_wps = [(dock_xy, dest_yaw)]
        m.walk_wp_idx = 0
        m.walk_dest_phase = dest_phase
        m.walk_is_carry = is_carry
        m.walk_cancel_sent = False
        m.carry_lost_ticks = 0
        m._go("WALK_EXEC", t)
        self.shadow.append(
            dict(
                kind="r42b_dock_guard",
                stage=reason_tag.lower(),
                station=station,
                tick=t,
                base_x_mm=round(float(row[15]) * 1000.0, 2),
                margin_cons_mm=round(docking_guard.conservative_nose_margin_mm(float(row[15])), 2),
                safe_dock_x_mm=round(safe_x * 1000.0, 2),
                safe_dock_y_mm=round(safe_y * 1000.0, 2),
            )
        )
        return m, IDLE, 0, reason_tag

    def _tv_evidence_ready(self, row, source: int, age_ms: float) -> tuple[bool, dict]:
        """Exact frozen R43 R2 TV readiness check (39.40 s / 86 mm / command-id tracked)."""
        t = int(row[0])
        if (
            self._ret_start_ee_z is None
            or self._ret_move1_cid is None
            or not self._ret_move1_seen
            or int(round(row[6])) != self._ret_move1_cid
            or bool(row[7])
            or self._writing is not None
            or self._pending is not None
            or self._applied != self._version
        ):
            return False, {}
        fresh = bool(
            0.0 <= float(row[1]) - float(row[2]) <= 0.025
            and t - source == 3
            and 0.0 <= age_ms <= 30.000001
        )
        if not fresh or not (eligible(row) and stance_clear(row)):
            return False, {}
        if len(self._ret_term_views) < R44_TV_MIN_FRESH_FRAMES:
            return False, {}
        span_ticks = self._ret_term_views[-1][0] - self._ret_term_views[0][0]
        if span_ticks < R44_TV_MIN_SPAN_TICKS:
            return False, {}
        pad = int(round(row[36]))
        sup = int(round(row[37]))
        obj_spd = float(math.sqrt(row[33] ** 2 + row[34] ** 2 + row[35] ** 2))
        err_mm = 1000.0 * math.dist(row[30:32], self._goal)
        if pad != 0 or sup != 4 or obj_spd >= R44_TV_MAX_OBJ_SPD or err_mm > R44_TV_MAX_ERR_MM:
            return False, {}
        rise_mm = (float(row[10]) - self._ret_start_ee_z) * 1000.0
        dist_mm = 1000.0 * math.dist(row[8:11], row[30:33])
        wb = windup.wrist_lower_box(row[8:11], row[11:15], windup.TABLE_B_BOX)
        wrist_b_mm = float(wb) if wb is not None else -999.0
        ok = (
            rise_mm >= R44_TV_MIN_RISE_MM
            and dist_mm >= R44_TV_MIN_DIST_MM
            and wrist_b_mm >= R44_TV_MIN_WRIST_B_MM
        )
        return ok, dict(
            err_mm=round(err_mm, 2),
            rise_mm=round(rise_mm, 2),
            dist_mm=round(dist_mm, 2),
            wrist_b_mm=round(wrist_b_mm, 2),
            n_views=len(self._ret_term_views),
            span_ticks=span_ticks,
            cid=self._ret_move1_cid,
        )

    def _apply_deadline_guard(self, before, out_m, out_pkt, out_wait, out_reason, t: int):
        if t >= DEADLINE_CMD_CUTOFF_TICK and out_pkt[0] != 0:
            self.shadow.append(
                dict(
                    kind="r43_deadline_guard",
                    tick=t,
                    blocked_op=int(out_pkt[0]),
                    blocked_cid=int(out_pkt[1]),
                    orig_reason=out_reason,
                )
            )
            return deepcopy(before), IDLE, 0, "R43_DEADLINE_CMD_CUTOFF"
        return out_m, out_pkt, out_wait, out_reason

    def _choose_core(self, before, after, row, packet, source, age_ms):
        if self._wg_retract_unverified:
            return deepcopy(before), IDLE, 0, "R42A_WG_RETRACT_UNVERIFIED_HOLD"
        if self._wg_retract_active:
            out_m, out_pkt, out_wait, out_reason = self._safe_retract_step(before, row, source)
            return self._apply_deadline_guard(
                before, out_m, out_pkt, out_wait, out_reason, int(row[0])
            )

        t = int(row[0])
        bx, by = float(row[15]), float(row[16])
        byaw = float(row[FEED_BASE_YAW_IDX])
        station_now = docking_guard.station_for_y(by)
        margin_cons = docking_guard.conservative_nose_margin_mm(bx)
        can_backoff = (
            self._nose_backoff_count < MAX_NOSE_BACKOFFS_PER_EPISODE
            and (t - self._nose_backoff_last_tick) >= 40
            and eligible(row)
            and stance_clear(row)
        )

        if (
            station_now == "B"
            and before.phase == "CHECK_ALIGN_B"
            and after.phase == "PRE_PLACE"
            and margin_cons < docking_guard.CHECK_ALIGN_MIN_CONS_MM
            and can_backoff
        ):
            return self._start_nose_backoff(before, row, "R42B_NOSE_BACKOFF_CHECK_B", station="B")

        if (
            station_now == "A"
            and before.phase == "OPEN_GRIP"
            and after.phase == "PRE_GRASP"
            and margin_cons < docking_guard.CHECK_ALIGN_MIN_CONS_MM
            and can_backoff
        ):
            return self._start_nose_backoff(before, row, "R42B_NOSE_BACKOFF_OPEN_A", station="A")

        if (
            station_now in ("A", "B")
            and (
                (station_now == "B" and before.phase == "PRE_PLACE")
                or (station_now == "A" and before.phase == "PRE_GRASP")
            )
            and packet[0] == 1
            and margin_cons < docking_guard.PRE_ARM_MIN_CONS_MM
            and eligible(row)
            and stance_clear(row)
        ):
            if can_backoff:
                tag = (
                    "R42B_NOSE_BACKOFF_PREPLACE_B"
                    if station_now == "B"
                    else "R42B_NOSE_BACKOFF_PREGRASP_A"
                )
                return self._start_nose_backoff(before, row, tag, station=station_now)
            if margin_cons < docking_guard.HARD_ABORT_CONS_MM:
                self.shadow.append(
                    dict(
                        kind="r42b_dock_guard",
                        stage=f"prearm_hard_hold_{station_now.lower()}",
                        station=station_now,
                        tick=t,
                        base_x_mm=round(bx * 1000.0, 2),
                        margin_cons_mm=round(margin_cons, 2),
                    )
                )
                return deepcopy(before), IDLE, 0, "R42B_NOSE_HARD_HOLD"

        out_m, out_pkt, out_wait, out_reason = super()._choose_core(
            before, after, row, packet, source, age_ms
        )

        # ---- Switch 1: Horizon-Gated Urgent Vertical Retract (RT: V_RT, R2 ONLY) ----
        if (
            self.use_rt
            and t >= R44_URGENT_RETRACT_TICK
            and before.phase == "RETRACT"
            and before.sub_iters == 0
            and out_m.phase == "RETRACT"
            and out_pkt[0] == 1
            and out_pkt[5] > 0
            and int(round(row[36])) == 0
            and eligible(row)
            and stance_clear(row)
        ):
            nx = math.cos(float(before.station_b_yaw))
            ny = math.sin(float(before.station_b_yaw))
            ref_z = float(
                np.clip(
                    (R44_RETRACT_TARGET_Z_M - float(row[10])) * 1.45,
                    R44_RETRACT_REF_Z_MIN_M,
                    R44_RETRACT_REF_Z_MAX_M,
                )
            )
            ref_vec = np.array(
                [-R44_RETRACT_BACK_M * nx, -R44_RETRACT_BACK_M * ny, ref_z],
                dtype=np.float64,
            )
            new_pkt = self._common.move_pkt(
                int(out_pkt[1]),
                int(out_pkt[2]),
                ref_vec,
                R44_RETRACT_DUR_S,
                out_m.token,
            )
            self.shadow.append(
                dict(
                    kind="r43_clean_retract",
                    tick=t,
                    source=source,
                    cid=int(out_pkt[1]),
                    ee_z_mm=round(float(row[10]) * 1000.0, 2),
                    orig_ref=[round(float(out_pkt[3 + i]) * 1000.0, 1) for i in range(3)],
                    orig_dur=round(float(out_pkt[6]), 3),
                    new_ref=[round(float(ref_vec[i]) * 1000.0, 1) for i in range(3)],
                    new_dur=R44_RETRACT_DUR_S,
                )
            )
            return self._apply_deadline_guard(
                before, out_m, new_pkt, out_wait, "R43_RT_CLEAN_RETRACT", t
            )

        # ---- Switch 2: Evidence-Gated Terminal Verification (TV: V_TV_MF, R2 ONLY) ----
        if self.use_tv:
            # 2a. Skip redundant 2nd RETRACT move (motion-changing sub-step, logged separately!)
            if before.phase == "RETRACT" and out_m.phase == "RETRACT" and out_pkt[0] == 1:
                tv_ok, tv_diag = self._tv_evidence_ready(row, source, age_ms)
                if tv_ok:
                    m_tv = deepcopy(before)
                    m_tv.stale_wait_ticks = 0
                    m_tv._decide(t, "R43_TV", "skip_retract_move2", **tv_diag)
                    m_tv._go("VERIFY_TERMINAL", t)
                    self.shadow.append(
                        dict(
                            kind="r43_term_verify",
                            stage="skip_ret2",
                            tick=t,
                            source=source,
                            **tv_diag,
                        )
                    )
                    return m_tv, IDLE, 0, "R43_TV_SKIP_RET2"

            # 2b. Fast DONE in VERIFY_TERMINAL (early claim sub-step, logged separately!)
            if (
                before.phase == "VERIFY_TERMINAL"
                and out_m.phase == "VERIFY_TERMINAL"
                and out_pkt[0] == 0
            ):
                tv_ok, tv_diag = self._tv_evidence_ready(row, source, age_ms)
                if tv_ok:
                    m_done = deepcopy(before)
                    m_done.stale_wait_ticks = 0
                    m_done.claimed_success = True
                    m_done.done_tick = t
                    m_done._decide(t, "R43_TV", "fast_verify_pass", **tv_diag)
                    m_done._go("DONE", t)
                    self.shadow.append(
                        dict(
                            kind="r43_term_verify",
                            stage="fast_done",
                            tick=t,
                            source=source,
                            **tv_diag,
                        )
                    )
                    return m_done, IDLE, 0, "R43_TV_FAST_DONE"

        # ---- Switch 3: Multi-Frame Fallback DONE Safety Gate (MF: V_TV_MF, R2 ONLY) ----
        if (
            self.use_mf
            and before.phase == "VERIFY_TERMINAL"
            and out_m.phase == "DONE"
            and out_pkt[0] == 0
            and t < R44_MF_BYPASS_TICK
        ):
            two_clean = (
                len(self._verify_views) >= 2
                and max(v[2] for v in self._verify_views[-2:]) <= R44_MF_MAX_ERR_MM
            )
            if not two_clean:
                self.shadow.append(
                    dict(
                        kind="r43_mf_hold",
                        tick=t,
                        source=source,
                        n_views=len(self._verify_views),
                        last_errs=[round(v[2], 2) for v in self._verify_views[-2:]],
                    )
                )
                return deepcopy(before), IDLE, 0, "R43_MF_HOLD_DONE"

        # ---- Shared Symmetric Table A+B Docking Guard (byaw = row[42]) ----
        if out_m.phase == "WALK_EXEC" and out_m.walk_wps:
            target_x = (
                float(out_m.place_xy[0])
                if out_m.walk_dest_phase in ("CHECK_ALIGN_B", "PRE_PLACE")
                else float(out_m.grasp_xy[0])
            )
            new_wps, info = docking_guard.clamp_station_waypoints(out_m.walk_wps, target_x)
            if info is not None:
                out_m.walk_wps = new_wps
                self.shadow.append(
                    dict(
                        kind="r42b_dock_guard",
                        stage="waypoint_clamp",
                        tick=t,
                        phase=before.phase,
                        dest=out_m.walk_dest_phase,
                        **info,
                    )
                )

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
                    tag = "R42B_DOCK_EARLY_CANCEL"
                else:
                    pkt_stop = IDLE
                    tag = "R42B_DOCK_EARLY_DONE"
                self.shadow.append(
                    dict(
                        kind="r42b_dock_guard",
                        stage="early_stop",
                        tick=t,
                        orig_vx=round(float(out_pkt[3]), 4),
                        orig_vy=round(float(out_pkt[4]), 4),
                        orig_dur=round(float(out_pkt[6]), 3),
                        **guard,
                    )
                )
                return self._apply_deadline_guard(before, m_stop, pkt_stop, 0, tag, t)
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
                        kind="r42b_dock_guard",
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
                return self._apply_deadline_guard(
                    before, out_m, new_pkt, out_wait, "R42B_DOCK_CLAMP_WALK", t
                )

        return self._apply_deadline_guard(before, out_m, out_pkt, out_wait, out_reason, t)
