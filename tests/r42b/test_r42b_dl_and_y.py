"""Zero-physics preflight tests for isolated R42-B Stage D/L (`L_LIFT_W`) and Stage Y (`yaw_probe`)."""

from __future__ import annotations

import hashlib
import math
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from research.r42b import design, lift_w, yaw_probe

ROOT = Path(__file__).resolve().parents[2]

# Exact frozen S/C/X SHA-256s locked at 7d3685e3fa8f28717c191ea776dc991bb846c4cf (MUST NEVER DRIFT!)
FROZEN_R42B_SCX_SHA256 = {
    "research/r42b/docking_guard.py": "c0ec7ef21546966d35787527e2023744200bf05f4e8a9a0c29a9667ab9104c01",
    "research/r42b/policy.py": "1f33a245bddccbb9f4cff28471000e6020b2cf8e41e8573b6489bb940f7dda56",
    "research/r42b/design.py": "7bad3920330b54daa6e51b65cc7698ba6ad0a0fffd16a3b508cfd6522fa0a1c7",
    "research/r42b/runtime.py": "7a10b715fe9a4c810c7828d709963a47899e70031d7bbb8f62fc7697b0c8b795",
    "research/r42b/runner.py": "a93d4821adc7c7c9a052dba590746737091e6a2158de204d937130286aabf644",
    "research/r42b/recount.py": "75079cab10aa5df63e9bd27ace9f12fb56eb254c9077729cd103bc2a819cd2cc",
    "research/r42b/blocks.csv": "e898bc39bcbb635bd68cf025faddf3881ffa0c69a632527cad225599355347f7",
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_frozen_scx_hashes_unchanged_when_adding_dl_and_y():
    for rel, expected in FROZEN_R42B_SCX_SHA256.items():
        assert _sha256(ROOT / rel) == expected, f"Frozen S/C/X file changed: {rel}"


def test_lift_w_triggers_above_gate_and_rejects_low_z_counterexample():
    cell = design.expand_stage("D")[0]
    req = design.request_for(cell)
    pv = lift_w.select_dl(req, "V")
    pl = lift_w.select_dl(req, "L")
    assert pv.identity()["effect"]["r42b_lift_w"] is False
    assert pl.identity()["effect"]["method"] == "L"
    assert pl.identity()["effect"]["r42b_lift_w"] is True

    def _row(ee_z: float, obj_z: float, pad_f: float) -> tuple[float, ...]:
        r = [0.0] * 52
        r[0], r[1], r[2], r[4], r[5] = 3638.0, 36.38, 36.37, 2.0, 2.0
        r[7] = 0.0
        r[8], r[9], r[10] = 0.425, 0.90, ee_z
        r[14] = 1.0
        r[15], r[16], r[17] = -0.004, 0.90, 0.31
        r[24], r[25] = 0.014, 0.014  # closed grip on cube
        r[28], r[29], r[38] = 15.0, 0.0, 0.0
        r[30], r[31], r[32] = 0.425, 0.90, obj_z
        r[43], r[44], r[45], r[51] = 0.004, pad_f, 65.0, 1.0
        return tuple(r)

    # Setup model right after 1st lift in REGRASP_B_LIFT (sub_iters=1)
    before = deepcopy(pl._model)
    before.phase = "REGRASP_B_LIFT"
    before.sub_iters = 1
    before.last_cmd_tick = 3511
    before.grasp_xy = np.array([0.425, 0.90], dtype=np.float64)
    before.place_xy = np.array([0.425, 0.90], dtype=np.float64)
    after = deepcopy(before)
    pkt_2nd_lift = (1.0, 1140.0, 2.0, -0.01, -0.008, 0.032, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0)

    # Case 1 (R42A_C03-like target): ee_z=602.7 mm, vis_obj_z=586.5 mm -> L hands off to CHECK_ALIGN_B!
    r_high = _row(0.6027, 0.5865, 15.8)
    m_v, p_v, _, _ = pv._choose_core(before, after, r_high, pkt_2nd_lift, 3635, 10.0)
    m_l, p_l, _, reason_l = pl._choose_core(before, after, r_high, pkt_2nd_lift, 3635, 10.0)
    assert m_v.phase == "REGRASP_B_LIFT" and p_v[0] == 1.0
    assert m_l.phase == "CHECK_ALIGN_B" and p_l[0] == 0.0
    assert reason_l == "R42B_LIFT_W_HANDOFF"
    assert any(s.get("kind") == "r42b_lift_w_handoff" for s in pl.shadow)

    # Case 2 (R42A_C06-like safety counterexample): ee_z=582.1 mm, vis_obj_z=564.0 mm (< 585 mm) -> KEEP 2nd lift!
    r_low = _row(0.5821, 0.5640, 16.0)
    m_l2, p_l2, _, reason_l2 = pl._choose_core(before, after, r_low, pkt_2nd_lift, 3635, 10.0)
    assert m_l2.phase == "REGRASP_B_LIFT" and p_l2[0] == 1.0
    assert reason_l2 != "R42B_LIFT_W_HANDOFF"

    # Case 3 (1st lift not yet issued, sub_iters=0): NEVER skip 1st lift!
    before0 = deepcopy(before)
    before0.sub_iters = 0
    m_l3, p_l3, _, _ = pl._choose_core(before0, after, r_high, pkt_2nd_lift, 3635, 10.0)
    assert m_l3.phase == "REGRASP_B_LIFT" and p_l3[0] == 1.0


def test_yaw_probe_fsm_sequence_and_double_cover_math():
    # Verify quaternion double-cover sign invariance (+q vs -q)
    q0 = np.array([0.0, 0.0, 0.0, 1.0])
    q1 = np.array([0.0, 0.0, math.sin(0.025), math.cos(0.025)])
    assert yaw_probe.quat_world_z_delta_rad(q0, q1) == pytest.approx(0.05, abs=1e-7)
    assert yaw_probe.quat_world_z_delta_rad(q0, -q1) == pytest.approx(0.05, abs=1e-7)
    q_neg = np.array([0.0, 0.0, math.sin(-0.025), math.cos(-0.025)])
    assert yaw_probe.quat_world_z_delta_rad(q0, q_neg) == pytest.approx(-0.05, abs=1e-7)

    def _yrow(tick: int, cid: int, ee_z: float) -> tuple[float, ...]:
        r = [0.0] * 52
        r[0], r[1], r[2], r[4], r[5] = float(tick), tick * 0.01, tick * 0.01 - 0.01, 2.0, 1.0
        r[6], r[7] = float(cid), 0.0
        r[8], r[9], r[10] = 0.36, 0.0, ee_z
        r[14] = 1.0
        r[15], r[16], r[17] = 0.005, 0.0, 0.31
        r[24], r[25] = 0.044, 0.044
        r[28], r[29], r[38], r[43], r[44], r[45], r[51] = 15.0, 0.0, 0.0, 0.004, 0.0, 65.0, 1.0
        return tuple(r)

    # Full sequence for Y1 (+1): preset -> +0.05 rad -> -0.05 rad -> DONE_DIAGNOSTIC (never claimed_success!)
    fsm = yaw_probe.YawPrimitiveFSM("Y1", +1, 999)
    ph0, pkt0 = fsm.step(_yrow(20, 0, 0.55))
    assert (
        ph0 == "PRESET_LIFT"
        and pkt0[0] == 1.0
        and pkt0[5] == pytest.approx(0.10)
        and pkt0[9] == 0.0
    )
    ph1, pkt1 = fsm.step(_yrow(130, int(pkt0[1]), 0.65))
    assert (
        ph1 == "SEG1_YAW"
        and pkt1[0] == 1.0
        and pkt1[3:6] == (0.0, 0.0, 0.0)
        and pkt1[9] == pytest.approx(+0.05)
    )
    ph2, pkt2 = fsm.step(_yrow(250, int(pkt1[1]), 0.65))
    assert (
        ph2 == "SEG2_RETURN"
        and pkt2[0] == 1.0
        and pkt2[3:6] == (0.0, 0.0, 0.0)
        and pkt2[9] == pytest.approx(-0.05)
    )
    ph3, pkt3 = fsm.step(_yrow(380, int(pkt2[1]), 0.65))
    assert ph3 == "DONE_DIAGNOSTIC" and pkt3[0] == 0.0
    assert fsm.claimed_success is False
