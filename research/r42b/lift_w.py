"""Isolated Stage D / L single-variable candidate: `L_LIFT_W` (`REGRASP_B_LIFT -> CHECK_ALIGN_B`).

Strictly keeps ALL 7 frozen S/C/X files untouched.
Single registered variable (`R42B_LIFT_W_V1`):
  - During `REGRASP_B_LIFT`, once the 1st upward lift move has completed (`sub_iters >= 1`),
    when base `V` proposes a redundant 2nd `+31 mm / 0.45 s` trim lift (`out_pkt[0] == 1`),
    if the arm is idle, stance clear, feedback fresh, gripper closed with visible pad contact
    force intact (`FEED[44] > 0.05 N`), AND visible geometry already exceeds the blind 580 mm
    lift gate (`ee_z >= 600 mm` and `visible_obj_z >= 585 mm`), hand off directly to
    `CHECK_ALIGN_B` (preserving all nose-margin and drop-detection checks) instead of paying
    the ~520 ms trim lift that `PRE_PLACE` immediately reverses (`dz = -13 to -17 mm`).
  - All other rules (`W, EO, PD, MV, CD, T, REC, S30, BOUNDED30, WG v2, SAFE_DOCK_V2`),
    speeds, skills, and safety thresholds remain 100% identical to frozen `V`.
"""

from __future__ import annotations

import sys
from copy import deepcopy

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r39.stance import eligible
from research.r41a.stance_fix import stance_clear
from rua.harness.mobile import IDLE

from . import policy, runner

LIFT_W_MIN_EE_Z_M = 0.600
LIFT_W_MIN_OBJ_Z_M = 0.585
LIFT_W_MAX_GRIP_M = 0.028
LIFT_W_MIN_PAD_FORCE_N = 0.05


class R42BLiftWPolicy(policy.R42BPolicy):
    """Frozen R42-B `V` + single-variable `REGRASP_B_LIFT -> CHECK_ALIGN_B` geometry-gated handoff."""

    def __init__(self, request):
        super().__init__(request, "V")
        self.method = "L"
        self._binding["effect"].update(
            method="L",
            r42b_lift_w=True,
            r42b_lift_w_spec="REGRASP_B_LIFT_TO_CHECK_ALIGN_B_EE600_OBJ585",
            r42b_lift_w_module=sha(__file__),
        )

    def _choose_core(self, before, after, row, packet, source, age_ms):
        out_m, out_pkt, out_wait, out_reason = super()._choose_core(
            before, after, row, packet, source, age_ms
        )
        if (
            before.phase == "REGRASP_B_LIFT"
            and before.sub_iters >= 1
            and out_m.phase == "REGRASP_B_LIFT"
            and out_pkt[0] == 1
            and not bool(row[7])
            and eligible(row)
            and stance_clear(row)
            and 0.0 <= float(row[1]) - float(row[2]) <= 0.025
            and 0.5 * (float(row[24]) + float(row[25])) <= LIFT_W_MAX_GRIP_M
            and float(row[44]) > LIFT_W_MIN_PAD_FORCE_N
            and float(row[10]) >= LIFT_W_MIN_EE_Z_M
            and float(row[32]) >= LIFT_W_MIN_OBJ_Z_M
        ):
            t = int(row[0])
            m_go = deepcopy(before)
            m_go._decide(
                t,
                "R42B_LIFT_W",
                "handoff_to_check_align_b",
                sub_iters=before.sub_iters,
                ee_z_mm=round(float(row[10]) * 1000.0, 2),
                vis_obj_z_mm=round(float(row[32]) * 1000.0, 2),
                pad_force_n=round(float(row[44]), 3),
            )
            m_go._go("CHECK_ALIGN_B", t)
            self.shadow.append(
                dict(
                    kind="r42b_lift_w_handoff",
                    tick=t,
                    source=source,
                    sub_iters=before.sub_iters,
                    ee_z_mm=round(float(row[10]) * 1000.0, 2),
                    vis_obj_z_mm=round(float(row[32]) * 1000.0, 2),
                    pad_force_n=round(float(row[44]), 3),
                    skipped_dz_mm=round(float(out_pkt[5]) * 1000.0, 2),
                    skipped_dur_s=round(float(out_pkt[6]), 3),
                )
            )
            return m_go, IDLE, 0, "R42B_LIFT_W_HANDOFF"
        return out_m, out_pkt, out_wait, out_reason


def select_dl(request, arm: str) -> policy.R42BPolicy:
    if arm == "V":
        return policy.select(request, "V")
    if arm == "L":
        return R42BLiftWPolicy(request)
    raise ValueError(f"unregistered R42-B D/L arm: {arm}")


if __name__ == "__main__":
    check(
        len(sys.argv) == 2 and sys.argv[1] in ("D", "L"),
        "usage: python -m research.r42b.lift_w <D|L>",
    )
    if not runner.run_stage(sys.argv[1], selector=select_dl):
        raise SystemExit(1)
