"""R43 Execution Harness policy: B vs V vs R with fixed byaw=row[42], deadline guard, and R43_RA.

SHARED FIXES & SAFETY INVARIANTS ACROSS ALL ARMS (`B`, `V`, `R`):
  1. Fixes GPT-Chat's verified `byaw = float(row[42])` field index bug (`row[40]` was `lin_vel[1]`).
  2. Adds arm-neutral `DEADLINE_CMD_CUTOFF_TICK = 4192` (80 ms guard before 4200 read-only cutoff)
     preventing late `rx_tick >= 4200` hardware packets under 40 ms async delay (R42-B STOP #251)
     while still permitting `IDLE` `DONE` claims up to tick 4199.
  3. Preserves identical symmetric Table A+B `R42B_SAFE_DOCK_V2` and strict `R42A_STRICT_WG_V2`
     (which achieved 0 / 251 safety stops across all 6 templates in R42-B).

CANDIDATE ARM `R` (`V + R43_RA`: Clean Retract & Evidence-Gated Terminal Acceptance):
  1. Vertical-Priority Single-Shot Clean Retract (`RT`):
     On Move #1 of `RETRACT` (empty gripper, `pad_contacts == 0`, standing), emits an adaptive
     vertical-priority lift (`ref_z = clip((0.625 - ee_z) * 1.45, 0.140, 0.185)`,
     `ref_xy = -0.020 * [cos(yaw_b), sin(yaw_b)]`, `dur = 0.72 s`), strictly within frozen
     `plant34.cpp` bounds (`|ref| <= 0.30 m`, `dur in [0.40, 4.00] s`). Saves ~0.55 s on 1st-drop
     `EO` recovery AND clears `measured_exit42` in one move (~0.72 s vs ~1.85 s two moves).
  2. Evidence-Gated Fast Terminal Acceptance (`TV`):
     Tracks continuous clean deployable fresh visual frames across `RETRACT` & `VERIFY_TERMINAL`.
     Once `RETRACT` Move #1 is confirmed active & idle (`!arm_busy`) and `EO` did not trigger, if
     ALL 5 strict physical safety & withdrawal gates hold continuously (`>= 3` fresh frames spanning
     `>= 200 ms`, `pad==0`, `sup==4`, `obj_spd < 0.012 m/s`, `xy_err <= 12.5 mm`, `rise >= 50 mm`,
     `dist >= 90 mm`, `wrist_b >= 30 mm`), transitions cleanly `RETRACT -> VERIFY_TERMINAL` (skipping
     redundant Move #2) and declares `DONE` on the next fresh tick (skipping blind 350 ms sleep).
  3. Multi-Frame `VERIFY_TERMINAL` Safety Gate (`MF`):
     On fallback standard `VERIFY_TERMINAL -> DONE` (`xy_err in (12.5, 15.0]` mm), requires
     `>= 2` fresh views with `max(last 2 err_mm) <= 14.5 mm` (until tick 4195) to prevent
     single-frame noisy internal false `DONE` (e.g., R42-B `C19`).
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

R43_ARMS = ("B", "V", "R", "R2")
FEED_BASE_YAW_IDX = 42  # plant34.cpp:L692 `feed[42] = base_yaw;` (row[40] is lin_vel[1]!)
DEADLINE_CMD_CUTOFF_TICK = 4192  # 80 ms prior to 42.00 s cutoff -> eliminates 40 ms late race
WG_ACTIVE_WAIT_CAP_TICKS = 120
MAX_NOSE_BACKOFFS_PER_EPISODE = 2

# R43_RA constants — all strictly inside frozen plant34.cpp & retreat.py bounds
R43_RETRACT_TARGET_Z_M = 0.625
R43_RETRACT_BACK_M = 0.020
R43_RETRACT_REF_Z_MIN_M = 0.140
R43_RETRACT_REF_Z_MAX_M = 0.185
R43_RETRACT_DUR_S = 0.72
# Horizon gate for R2: only apply fast 0.72 s retract when t_rem <= 2.60 s (recovery infeasible;
# preserves passive finger-caging discovered in Stage S-v1 during early post-release slip!)
R43_URGENT_RETRACT_TICK = 3940

R43_TV_MIN_FRESH_FRAMES = 3
R43_TV_MIN_SPAN_TICKS = 20  # >= 200 ms continuous clean stability (matches blind 200 ms window!)
R43_TV_MAX_ERR_MM = 12.5  # 2.5 mm margin below 15.0 mm blind grader
R43_TV_MAX_OBJ_SPD = 0.012
R43_TV_MIN_RISE_MM = 50.0  # +10 mm margin above retreat.RISE_MM (40 mm)
R43_TV_MIN_DIST_MM = 90.0  # arm R threshold (preserved for S-v1 replay)
R43_TV_MIN_DIST_R2_MM = 86.0  # +6 mm margin above retreat.CLEAR_MM (80 mm) for R2
R43_TV_MIN_WRIST_B_MM = 30.0  # +10 mm margin above retreat.WRIST_MM (20 mm)
R43_MF_MAX_ERR_MM = 14.5
R43_MF_BYPASS_TICK = 4195


def select(request, arm: str) -> R43Policy:
    check(arm in R43_ARMS, f"unregistered R43 arm: {arm}")
    return R43Policy(request, arm)


class R43Policy(R41BPolicy):
    """Unified R43 policy for arms B (baseline), V (frozen R42-B V + fixes), and R (V + R43_RA)."""

    def __init__(self, request, arm: str):
        check(arm in R43_ARMS, f"unregistered R43 arm: {arm}")
        base_arm = "B" if arm == "B" else "V"
        super().__init__(request, base_arm)
        self.arm_r43 = arm
        self.use_r43_ra = arm in ("R", "R2")
        self.urgent_retract_only = arm == "R2"
        self.method = arm
        self._binding["effect"].update(
            method=arm,
            r43_base_arm=base_arm,
            r43_common_dock="R42B_SAFE_DOCK_V2_FIXED_BYAW42",
            r43_byaw_feed_idx=FEED_BASE_YAW_IDX,
            r43_deadline_cutoff_tick=DEADLINE_CMD_CUTOFF_TICK,
            r43_wg_handoff="R42A_STRICT_WG_V2",
            r43_ra_enabled=self.use_r43_ra,
            r43_urgent_retract_only=self.urgent_retract_only,
            r43_urgent_retract_tick=R43_URGENT_RETRACT_TICK if self.urgent_retract_only else None,
            r43_policy=sha(__file__),
            r42b_docking_guard=sha(docking_guard.__file__),
        )
        # Committed/ingested-only state (100% deterministic replay!)
        self._base_x_hist: list[tuple[int, float]] = []
        self._nose_backoff_count: int = 0
        self._nose_backoff_last_tick: int = -1000
        self._wg_retract_unverified: bool = False
        self._wg_retract_unverified_reason: str = ""

        # R43_RA committed/ingested state (arm "R" only; NEVER mutated speculatively in _choose_core)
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

        if not self.use_r43_ra:
            return sample

        # Track RETRACT -> VERIFY_TERMINAL fresh-frame evidence buffer purely in ingest()!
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
                and obj_spd < R43_TV_MAX_OBJ_SPD
                and err_mm <= R43_TV_MAX_ERR_MM
            ):
                if not self._ret_term_views or self._ret_term_views[-1][1] < sample.source:
                    self._ret_term_views = (*self._ret_term_views[-29:], (t, sample.source, err_mm))
            elif pad != 0 or sup != 4 or obj_spd >= 0.025 or err_mm > 13.5:
                self._ret_term_views = ()

        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if self.use_r43_ra and p.phase == "RETRACT" and p.packet[0] == 1 and p.packet[5] > 0:
            if self.urgent_retract_only or self._ret_move1_cid is None:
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
        """Strict G.2 WG v2 handoff: OP_RELEASE ONLY on proven active completion + fresh wrist >= 70 mm."""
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
        """Shared clean backward reposition to safe dock X on Table A or Table B."""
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
        """Check ALL 5 strict physical withdrawal & stability gates for R43_TV fast acceptance."""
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
        if len(self._ret_term_views) < R43_TV_MIN_FRESH_FRAMES:
            return False, {}
        span_ticks = self._ret_term_views[-1][0] - self._ret_term_views[0][0]
        if span_ticks < R43_TV_MIN_SPAN_TICKS:
            return False, {}
        pad = int(round(row[36]))
        sup = int(round(row[37]))
        obj_spd = float(math.sqrt(row[33] ** 2 + row[34] ** 2 + row[35] ** 2))
        err_mm = 1000.0 * math.dist(row[30:32], self._goal)
        if pad != 0 or sup != 4 or obj_spd >= R43_TV_MAX_OBJ_SPD or err_mm > R43_TV_MAX_ERR_MM:
            return False, {}
        rise_mm = (float(row[10]) - self._ret_start_ee_z) * 1000.0
        dist_mm = 1000.0 * math.dist(row[8:11], row[30:33])
        wb = windup.wrist_lower_box(row[8:11], row[11:15], windup.TABLE_B_BOX)
        wrist_b_mm = float(wb) if wb is not None else -999.0
        min_dist = R43_TV_MIN_DIST_R2_MM if self.urgent_retract_only else R43_TV_MIN_DIST_MM
        ok = (
            rise_mm >= R43_TV_MIN_RISE_MM
            and dist_mm >= min_dist
            and wrist_b_mm >= R43_TV_MIN_WRIST_B_MM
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
        """Arm-neutral 80 ms deadline cutoff blocking late hardware packets while allowing IDLE DONE."""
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
        bx = float(row[15])
        by = float(row[16])
        byaw = float(row[FEED_BASE_YAW_IDX])  # FIXED: row[42] = base_yaw (NOT row[40] lin_vel[1]!)
        station_now = docking_guard.station_for_y(by)
        margin_cons = docking_guard.conservative_nose_margin_mm(bx)
        can_backoff = (
            self._nose_backoff_count < MAX_NOSE_BACKOFFS_PER_EPISODE
            and (t - self._nose_backoff_last_tick) >= 40
            and eligible(row)
            and stance_clear(row)
        )

        # Symmetric post-settle nose-margin recheck on Table B (CHECK_ALIGN_B) and Table A (OPEN_GRIP)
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

        # Symmetric pre-arm nose-margin recheck on Table B (PRE_PLACE) and Table A (PRE_GRASP)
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

        # ---- R43_RA (arms "R" / "R2"): Clean Retract + Evidence-Gated Terminal Acceptance + MF Guard ----
        if self.use_r43_ra:
            # 1. Vertical-Priority Single-Shot Clean Retract on Move #1 of RETRACT
            #    For R2 (horizon-gated): ONLY when t >= R43_URGENT_RETRACT_TICK (t_rem <= 2.60 s) so
            #    early releases preserve passive finger-caging during post-release slip impulses!
            retract_horizon_ok = (not self.urgent_retract_only) or (t >= R43_URGENT_RETRACT_TICK)
            if (
                retract_horizon_ok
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
                        (R43_RETRACT_TARGET_Z_M - float(row[10])) * 1.45,
                        R43_RETRACT_REF_Z_MIN_M,
                        R43_RETRACT_REF_Z_MAX_M,
                    )
                )
                ref_vec = np.array(
                    [-R43_RETRACT_BACK_M * nx, -R43_RETRACT_BACK_M * ny, ref_z],
                    dtype=np.float64,
                )
                new_pkt = self._common.move_pkt(
                    int(out_pkt[1]),
                    int(out_pkt[2]),
                    ref_vec,
                    R43_RETRACT_DUR_S,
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
                        new_dur=R43_RETRACT_DUR_S,
                    )
                )
                return self._apply_deadline_guard(
                    before, out_m, new_pkt, out_wait, "R43_RT_CLEAN_RETRACT", t
                )

            # 2a. Evidence-Gated Skip of Redundant 2nd RETRACT Move (after EO declined recovery!)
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

            # 2b. Evidence-Gated Fast DONE in VERIFY_TERMINAL (eliminates blind 350 ms sleep!)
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

            # 2c. Multi-Frame Safety Gate on Fallback Standard VERIFY_TERMINAL -> DONE (blocks C19 false DONE!)
            if (
                before.phase == "VERIFY_TERMINAL"
                and out_m.phase == "DONE"
                and out_pkt[0] == 0
                and t < R43_MF_BYPASS_TICK
            ):
                two_clean = (
                    len(self._verify_views) >= 2
                    and max(v[2] for v in self._verify_views[-2:]) <= R43_MF_MAX_ERR_MM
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

        # ---- Shared Symmetric Table A+B Docking Guard (with FIXED byaw = row[42]!) ----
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
