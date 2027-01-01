"""R45 Execution Progress-Aware Harness policy: single-factor REGRASP_B_DESCEND stall early-close.

Strictly preserves 100% frozen System0, WBC, RL, OCS2, G1 skills, public XR chain, and frozen R44
`V` baseline (`use_rt=False`, `use_tv=False`, `use_mf=False`, `byaw=row[42]`, `R42B_SAFE_DOCK_V2`,
`R42A_STRICT_WG_V2`, `R41A_BOUNDED30`, `S30`, `C2`, `R1`, `G1`, `H1`).

ONLY intervenes inside `REGRASP_B_DESCEND` AFTER frozen `WG v2` returns `KEEP` and AFTER at least
2 confirmed downward commands (`len(down_steps) >= 2`), strictly on deployable observations
(`VisionFrame.row`: proprioceptive `ee_z=row[10]` + delayed noisy vision `row[30:38]`):

  - `V`         : Exact frozen baseline (0 interventions).
  - `V_Cap2`    : Blind 2-command cap (`len(down_steps) >= 2` -> immediate `REGRASP_B_CLOSE`).
  - `V_DS`      : Progress-aware stall early-close (`actual_drop_mm < 2.5` AND deployable vision
                  geometry gate `dz_vis <= 24 mm`, `xy_vis <= 22 mm`, `sup_vis == 4`, `pad == 0`).
  - `V_DS_Ratio`: Stage `D` diagnostic arm — command-gain stall early-close (`cmd_dz_mm >= 5.0`
                  AND `actual_drop_mm / cmd_dz_mm < 0.25` AND same deployable vision geometry gate).
"""

from __future__ import annotations

import math
from copy import deepcopy

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r41a.stance_fix import stance_clear
from research.r44.policy import R44Policy
from rua.harness.mobile import IDLE

R45_ARMS = ("V", "V_Cap2", "V_DS", "V_DS_Ratio")
R45_MAIN_ARMS = ("V", "V_Cap2", "V_DS")

# Frozen R45 REGRASP_B_DESCEND stall early-close constants (pre-registered)
R45_MIN_CONFIRMED_DOWN_CMDS = 2
R45_STALL_DROP_MM = 2.5
R45_STALL_GAIN_RATIO = 0.25
R45_MIN_CMD_DZ_FOR_RATIO_MM = 5.0
R45_VIS_MAX_DZ_MM = 24.0
R45_VIS_MAX_XY_MM = 22.0
R45_VIS_REQ_SUPPORT = 4


def select(request, arm: str) -> R45Policy:
    check(arm in R45_ARMS, f"unregistered R45 arm: {arm}")
    return R45Policy(request, arm)


class R45Policy(R44Policy):
    """Unified R45 policy isolating Table-B regrasp descent progress-aware early-close."""

    def __init__(self, request, arm: str):
        check(arm in R45_ARMS, f"unregistered R45 arm: {arm}")
        # Always inherit exact frozen V baseline (NO RT, NO TV, NO MF)
        super().__init__(request, "V")
        self.arm_r45 = arm
        self.method = arm
        self._binding["effect"].update(
            method=arm,
            r45_base_arm="V",
            r45_scope="REGRASP_B_DESCEND_ONLY",
            r45_min_confirmed_down_cmds=R45_MIN_CONFIRMED_DOWN_CMDS,
            r45_stall_drop_mm=R45_STALL_DROP_MM if arm == "V_DS" else None,
            r45_stall_gain_ratio=R45_STALL_GAIN_RATIO if arm == "V_DS_Ratio" else None,
            r45_vis_max_dz_mm=R45_VIS_MAX_DZ_MM if arm in ("V_DS", "V_DS_Ratio") else None,
            r45_vis_max_xy_mm=R45_VIS_MAX_XY_MM if arm in ("V_DS", "V_DS_Ratio") else None,
            r45_policy=sha(__file__),
        )

    def _check_regrasp_early_close(self, before, row, source, age_ms):
        """Evaluate R45 Table-B regrasp descent early-close strictly on deployable `row`."""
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
            and self._grasp_phase == "REGRASP_B_DESCEND"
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
        down_steps = tuple(s for s in self._grasp_steps if s.dz < 0.0)
        if not (ready and complete and len(down_steps) >= R45_MIN_CONFIRMED_DOWN_CMDS):
            return None

        last = down_steps[-1]
        actual_drop_mm = (float(last.start_z) - float(row[10])) * 1000.0
        cmd_dz_mm = abs(float(last.dz)) * 1000.0
        gain = actual_drop_mm / cmd_dz_mm if cmd_dz_mm >= R45_MIN_CMD_DZ_FOR_RATIO_MM else 9.9
        # Strictly deployable VisionFrame.row (proprio row[8:11], noisy/delayed vision row[30:38])
        dz_vis_mm = (float(row[10]) - float(row[32])) * 1000.0
        xy_vis_mm = (
            math.hypot(float(row[8]) - float(row[30]), float(row[9]) - float(row[31])) * 1000.0
        )
        sup_vis = int(round(float(row[37])))
        pad_vis = int(round(float(row[36])))
        vis_geom_ok = bool(
            dz_vis_mm <= R45_VIS_MAX_DZ_MM
            and xy_vis_mm <= R45_VIS_MAX_XY_MM
            and sup_vis == R45_VIS_REQ_SUPPORT
            and pad_vis == 0
        )

        if self.arm_r45 == "V_Cap2":
            fire = True
        elif self.arm_r45 == "V_DS":
            fire = bool(actual_drop_mm < R45_STALL_DROP_MM and vis_geom_ok)
        elif self.arm_r45 == "V_DS_Ratio":
            fire = bool(
                cmd_dz_mm >= R45_MIN_CMD_DZ_FOR_RATIO_MM
                and gain < R45_STALL_GAIN_RATIO
                and vis_geom_ok
            )
        else:
            fire = False

        diag = dict(
            kind="r45_regrasp_eval",
            tick=t,
            source=source,
            arm=self.arm_r45,
            n_down=len(down_steps),
            last_cid=int(last.cid),
            actual_drop_mm=round(actual_drop_mm, 3),
            cmd_dz_mm=round(cmd_dz_mm, 3),
            gain=round(gain, 4),
            dz_vis_mm=round(dz_vis_mm, 2),
            xy_vis_mm=round(xy_vis_mm, 2),
            sup_vis=sup_vis,
            pad_vis=pad_vis,
            vis_geom_ok=vis_geom_ok,
            age_ms=round(float(age_ms), 1) if age_ms is not None else None,
            fire=fire,
        )
        self.shadow.append(diag)
        if not fire:
            return None

        m = deepcopy(before)
        m.stale_wait_ticks = 0
        m._decide(
            t,
            f"R45_{self.arm_r45.upper()}",
            "early_close_regrasp_b",
            n_down=len(down_steps),
            actual_drop_mm=round(actual_drop_mm, 2),
            cmd_dz_mm=round(cmd_dz_mm, 2),
            gain=round(gain, 3),
            dz_vis_mm=round(dz_vis_mm, 2),
            xy_vis_mm=round(xy_vis_mm, 2),
        )
        m._go("REGRASP_B_CLOSE", t)
        ev = dict(diag, kind="r45_regrasp_early_close")
        self.shadow.append(ev)
        return m, IDLE, 0, f"R45_{self.arm_r45.upper()}_EARLY_CLOSE"

    def _choose_core(self, before, after, row, packet, source, age_ms):
        # Always run frozen V (incl. docking guard, WG v2 safe-retract/close, deadline guard) first
        out_m, out_pkt, out_wait, out_reason = super()._choose_core(
            before, after, row, packet, source, age_ms
        )

        # Single-factor R45 intervention: ONLY if frozen V (after WG v2) proposes a 3rd+ downward
        # move inside REGRASP_B_DESCEND. WG v2 CLOSE_GRIP / SAFE_RETRACT_ABORT retains top priority.
        if (
            self.arm_r45 != "V"
            and before.phase == "REGRASP_B_DESCEND"
            and out_m.phase == "REGRASP_B_DESCEND"
            and out_pkt[0] == 1
            and float(out_pkt[5]) < 0.0
        ):
            r45 = self._check_regrasp_early_close(before, row, source, age_ms)
            if r45 is not None:
                m, pkt, wait, reason = r45
                return self._apply_deadline_guard(before, m, pkt, wait, reason, int(row[0]))

        return out_m, out_pkt, out_wait, out_reason
