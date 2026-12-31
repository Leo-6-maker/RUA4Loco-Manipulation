"""R41-B Execution Harness policy: R41APolicy + shared WG v2 safe-retract-before-release.

All R41-B arms (A, F, C) inherit identical WG v2, S30, R41A_BOUNDED30 stance fix,
C2, R1, G1, H1, and frozen System0.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict

import numpy as np

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r40 import windup
from research.r41a.policy import ARM_CONFIGS, R41APolicy
from research.r41a.stance_fix import stance_clear
from rua.harness.mobile import IDLE

from . import windup_v2


def select(request, arm: str) -> R41BPolicy:
    check(arm in ARM_CONFIGS, f"unregistered R41-B arm: {arm}")
    return R41BPolicy(request, arm)


class R41BPolicy(R41APolicy):
    """R41APolicy upgraded with shared WG v2 (active safe retract prior to OP_RELEASE)."""

    def __init__(self, request, arm: str):
        super().__init__(request, arm)
        self._binding["effect"].update(
            wg_version="WG_V2_SAFE_RETRACT",
            r41b_policy=sha(__file__),
            r41b_windup_v2=sha(windup_v2.__file__),
        )
        # Committed-only state for mode=2 safe-retract-before-OP_RELEASE (async-safe!)
        self._wg_retract_active: bool = False
        self._wg_retract_box: (
            tuple[tuple[float, float, float], tuple[float, float, float]] | None
        ) = None
        self._wg_retract_steps: int = 0
        self._wg_retract_cid: int | None = None
        self._wg_retract_sent_tick: int = -1
        self._wg_retract_seen_active: bool = False
        self._wg_retract_pending_box: (
            tuple[tuple[float, float, float], tuple[float, float, float]] | None
        ) = None

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        r = frame.row
        if self._wg_retract_cid is not None and r and int(r[6]) == self._wg_retract_cid:
            self._wg_retract_seen_active = True
        return sample

    def sent(self, p, evidence):
        super().sent(p, evidence)
        if p.reason == "R41B_WG_SAFE_LIFT":
            self._wg_retract_cid = p.cid
            self._wg_retract_sent_tick = p.tick
            self._wg_retract_seen_active = False

    def commit(self, p):
        super().commit(p)
        if p.reason == "R41B_WG_RETRACT_ENTER":
            self._wg_retract_active = True
            self._wg_retract_box = self._wg_retract_pending_box or windup.TABLE_A_BOX
            self._wg_retract_steps = 0
            self._wg_retract_cid = None
            self._wg_retract_sent_tick = -1
            self._wg_retract_seen_active = False
        elif p.reason == "R41B_WG_SAFE_LIFT":
            self._wg_retract_steps += 1
        elif p.reason == "R41B_WG_SAFE_RELEASE":
            self._wg_retract_active = False
            self._wg_retract_cid = None
            self._wg_retract_seen_active = False

    def withdraw(self, p, reason):
        if p.reason == "R41B_WG_RETRACT_ENTER":
            self._wg_retract_pending_box = None
        super().withdraw(p, reason)

    def _safe_retract_step(self, before, row, source):
        """Lift arm in active mode=2 to wrist clearance >= 70 mm before issuing OP_RELEASE."""
        t = int(row[0])
        box = self._wg_retract_box or windup.TABLE_A_BOX
        wrist_mm = windup.wrist_lower_box(
            (row[8], row[9], row[10]),
            (row[11], row[12], row[13], row[14]),
            box,
        )
        if row[29] or row[4] != 2 or t >= 4200:
            return deepcopy(before), IDLE, 0, "R41B_WG_RETRACT_HALT"
        # Wait until any in-flight upward lift is confirmed active AND finishes (async-safe!)
        if self._writing is not None or self._pending is not None or row[7]:
            return deepcopy(before), IDLE, 0, "R41B_WG_RETRACT_WAIT"
        if self._wg_retract_cid is not None:
            if not self._wg_retract_seen_active and (t - self._wg_retract_sent_tick) < 120:
                return deepcopy(before), IDLE, 0, "R41B_WG_RETRACT_WAIT_ACTIVE"
        # Once wrist >= 70 mm (or max 2 upward lifts finished), issue clean OP_RELEASE
        if (
            wrist_mm is not None and wrist_mm >= windup_v2.SAFE_RETRACT_MIN_WRIST_MM
        ) or self._wg_retract_steps >= windup_v2.SAFE_RETRACT_MAX_STEPS:
            if not (eligible(row) and stance_clear(row)):
                return deepcopy(before), IDLE, 0, "R41B_WG_RETRACT_WAIT_STANCE"
            m = deepcopy(before)
            out = m._abort_hold(
                t,
                int(row[5]),
                "r41b_windup_safe_retract_abort",
                wrist_clear_mm=round(wrist_mm if wrist_mm is not None else -999.0, 2),
                retract_steps=self._wg_retract_steps,
            )
            self.shadow.append(
                dict(
                    kind="wg_safe_retract",
                    action="release",
                    tick=t,
                    source=source,
                    wrist_clear_mm=round(wrist_mm if wrist_mm is not None else -999.0, 2),
                    steps=self._wg_retract_steps,
                )
            )
            return m, out, 0, "R41B_WG_SAFE_RELEASE"
        # Still below 70 mm clearance -> issue upward mode=2 lift (+85 mm)
        if not (eligible(row) and stance_clear(row)):
            return deepcopy(before), IDLE, 0, "R41B_WG_RETRACT_WAIT_STANCE"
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
            "R41B_WG",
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

    def _evaluate_wg(self, before, row, packet, source):
        """WG v2 guard during DESCEND_GRASP / REGRASP_B_DESCEND."""
        t = int(row[0])
        ready = bool(
            eligible(row)
            and stance_clear(row)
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
        decision = windup_v2.decide_windup_v2(metrics)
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
        if decision == "CLOSE_GRIP":
            m = deepcopy(before)
            m.stale_wait_ticks = 0
            next_phase = "CLOSE_GRIP" if before.phase == "DESCEND_GRASP" else "REGRASP_B_CLOSE"
            m._decide(
                t,
                "R41B_WG",
                "close_grip",
                windup_debt_mm=round(metrics.windup_debt_mm, 2),
                projected_debt_mm=round(metrics.projected_debt_mm, 2),
                wrist_clear_mm=round(metrics.wrist_clear_mm or -999.0, 2),
            )
            m._go(next_phase, t)
            return m, IDLE, 0, "R41B_WG_CLOSE"
        # SAFE_RETRACT_ABORT: commit IDLE enter first, then lift +85 mm in mode=2 before release!
        self._wg_retract_pending_box = box
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m._decide(
            t,
            "R41B_WG",
            "enter_safe_retract_abort",
            windup_debt_mm=round(metrics.windup_debt_mm, 2),
            projected_debt_mm=round(metrics.projected_debt_mm, 2),
            wrist_clear_mm=round(metrics.wrist_clear_mm or -999.0, 2),
        )
        return m, IDLE, 0, "R41B_WG_RETRACT_ENTER"

    def _choose_core(self, before, after, row, packet, source, age_ms):
        if self._wg_retract_active:
            return self._safe_retract_step(before, row, source)
        return super()._choose_core(before, after, row, packet, source, age_ms)
