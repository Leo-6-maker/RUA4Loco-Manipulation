"""Zero-physics offline preflight tests for R44 pre-lock design, switches, matrices, and guard."""

from __future__ import annotations

import csv
import math
from collections import Counter
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from research.r34 import common34
from research.r36b.vision import VisionFrame
from research.r44 import design, policy, recount
from rua.harness.mobile import IDLE, MobileRequest

ROOT = Path(__file__).resolve().parents[2]


def _make_clean_retract_row(
    tick: int,
    *,
    ee_z: float = 0.610,
    obj_x: float = 0.425,
    obj_y: float = 1.120,
    obj_z: float = 0.522,
    active_cid: int = 1001,
    arm_busy: float = 0.0,
    base_yaw: float = 0.0,
) -> list[float]:
    row = [0.0] * 52
    row[0] = float(tick)
    row[1] = tick * 0.01
    row[2] = tick * 0.01
    row[3] = float(tick * 10_000_000)
    row[4] = 2.0  # mode == 2
    row[5] = 1.0  # epoch
    row[6] = float(active_cid)
    row[7] = float(arm_busy)
    row[8], row[9], row[10] = 0.380, 1.120, ee_z
    row[11], row[12], row[13], row[14] = 0.0, 0.0, 0.0, 1.0
    row[15], row[16], row[17] = -0.008, 1.120, 0.30
    row[24], row[25] = 0.044, 0.044
    row[28] = 15.0
    row[29] = 0.0
    row[30], row[31], row[32] = obj_x, obj_y, obj_z
    row[33], row[34], row[35] = 0.0, 0.0, 0.0
    row[36] = 0.0  # pad_contacts == 0
    row[37] = 4.0  # obj_support == 4 (Table B)
    row[38] = 0.0  # walk_active == 0
    row[42] = base_yaw
    row[43] = 0.005
    row[45] = 60.0
    row[51] = 1.0
    return row


def _make_frame(row: list[float]) -> VisionFrame:
    t = int(round(row[0]))
    src = t - 3
    ns = t * 10_000_000
    return VisionFrame(
        row=tuple(row),
        tick=t,
        source_tick=src,
        lag_ticks=3,
        vision_age_ms=30.0,
        drop_age_ms=0.0,
        proprio_age_ms=0.0,
        dropped=False,
        missing=False,
        gap=0,
        protected=False,
        arrival_ns=ns,
        visible_ns=ns,
        source_arrival_ns=src * 10_000_000,
        source_visible_ns=src * 10_000_000,
        source_capture_s=src * 0.01,
        source_packet_ns=src * 10_000_000,
        packet_ns=ns,
        capture_s=t * 0.01,
        sim_s=t * 0.01,
    )


def test_r44_launch_hard_blocked_until_formal_authorization():
    assert design.LAUNCH_AUTHORIZED is False
    with pytest.raises(RuntimeError, match="NOT authorized"):
        design.assert_authorized()


def test_r44_matrix_locks_counts_balance_and_zero_seed_collisions():
    locks = design.verify_matrix_locks()
    assert locks == design.BLOCKS_SHA256

    # G1: 16 historical states x 4 arms = 64 cells; 4 anchors; balanced 2 x 4 x 2
    g1_blocks = design.load_blocks("G1")
    g1_cells = design.expand_stage("G1")
    assert len(g1_blocks) == 16
    assert len(g1_cells) == 64
    assert sum(int(b["is_anchor"]) for b in g1_blocks) == 4
    assert all(int(b["selected_from_r43_history"]) == 1 for b in g1_blocks)
    g1_strata = Counter((int(b["xr_added_ms"]), b["detach_bucket"]) for b in g1_blocks)
    assert len(g1_strata) == 8 and set(g1_strata.values()) == {2}
    assert {c["arm"] for c in g1_cells} == {"V", "V_RT", "V_TV_MF", "R2"}

    # G2: 144 fresh SL blocks x 3 arms = 432 cells; exact 2 delays x 4 phases x 6 perms x 3 reps
    g2_blocks = design.load_blocks("G2")
    g2_cells = design.expand_stage("G2")
    assert len(g2_blocks) == 144
    assert len(g2_cells) == 432
    assert len({c["run_id"] for c in g2_cells}) == 432
    g2_delay_phase = Counter(
        (int(b["xr_added_ms"]), int(b["relative_rl_phase"])) for b in g2_blocks
    )
    assert len(g2_delay_phase) == 8 and set(g2_delay_phase.values()) == {18}
    g2_perms = Counter((b["arm_1"], b["arm_2"], b["arm_3"]) for b in g2_blocks)
    assert len(g2_perms) == 6 and set(g2_perms.values()) == {24}

    # G3: 20 fresh nominal blocks x 3 arms = 60 cells; 5 templates x 2 delays x 2 reps
    g3_blocks = design.load_blocks("G3")
    g3_cells = design.expand_stage("G3")
    assert len(g3_blocks) == 20
    assert len(g3_cells) == 60
    g3_td = Counter((b["template"], int(b["xr_added_ms"])) for b in g3_blocks)
    assert len(g3_td) == 10 and set(g3_td.values()) == {2}

    # Total cap = 556 and zero seed collisions with G2/G3 internal or prior R42-B
    assert len(g1_cells) + len(g2_cells) + len(g3_cells) == design.MAX_TOTAL_CELLS == 556
    g23_seeds = [int(b["vision_seed"]) for b in g2_blocks + g3_blocks]
    assert len(g23_seeds) == len(set(g23_seeds)) == 164
    prior = set()
    for p in ROOT.glob("research/r4*/blocks*.csv"):
        if p.parent.name == "r44":
            continue
        with p.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("vision_seed"):
                    prior.add(int(r["vision_seed"]))
    assert not (set(g23_seeds) & prior), "R44 G2/G3 seed collision with prior study!"


def test_r44_5_arm_switch_isolation_and_frozen_constants():
    assert policy.FEED_BASE_YAW_IDX == 42
    assert policy.DEADLINE_CMD_CUTOFF_TICK == 4192
    assert policy.R44_URGENT_RETRACT_TICK == 3940
    assert policy.R44_TV_MIN_DIST_MM == 86.0

    req = MobileRequest(task_id="r44-switch-test", goal_xy=(0.425, 1.120), max_retries=3)
    expected = {
        "B": ("B", False, False, False),
        "V": ("V", False, False, False),
        "V_RT": ("V", True, False, False),
        "V_TV_MF": ("V", False, True, True),
        "R2": ("V", True, True, True),
    }
    for arm, (base_arm, rt, tv, mf) in expected.items():
        pol = policy.select(req, arm)
        eff = pol.identity()["effect"]
        assert eff["method"] == arm
        assert eff["r44_base_arm"] == base_arm
        assert eff["r44_rt_enabled"] is rt
        assert eff["r44_tv_enabled"] is tv
        assert eff["r44_mf_enabled"] is mf


def test_r44_v_rt_vs_v_tv_mf_live_behavioral_separation():
    """Verify V_RT triggers RT (t>=3940) without TV, while V_TV_MF triggers TV/MF without RT."""
    req = MobileRequest(task_id="r44-sep-test", goal_xy=(0.425, 1.120), max_retries=3)

    # 1. Urgent RT gate at t=3960 (>= 3940): ONLY V_RT and R2 emit 0.72 s vertical retract
    for arm, expect_rt in (("V", False), ("V_RT", True), ("V_TV_MF", False), ("R2", True)):
        pol = policy.select(req, arm)
        pol._model.phase = "RETRACT"
        pol._model.phase_enter_tick = 3960
        pol._model.sub_iters = 0
        pol._model.last_cmd_tick = 3925
        pol._applied = 1
        pol._version = 1
        vf = _make_frame(_make_clean_retract_row(3960, ee_z=0.540, active_cid=1000))
        pol.ingest(vf, 1)
        dummy = common34.move_pkt(1200, 1, np.array([-0.080, 0.0, 0.115]), 1.27, pol._model.token)
        _m, pkt, _, rsn = pol._choose_core(
            deepcopy(pol._model), deepcopy(pol._model), vf.row, dummy, 3957, 30.0
        )
        assert (rsn == "R43_RT_CLEAN_RETRACT") is expect_rt, f"RT mismatch for {arm}: {rsn}"
        if expect_rt:
            assert math.isclose(pkt[6], policy.R44_RETRACT_DUR_S, abs_tol=1e-9)
        else:
            assert math.isclose(pkt[6], 1.27, abs_tol=1e-6)

    # 2. Early t=2800 (< 3940): NONE of the 4 arms override standard 1.27 s retract
    for arm in ("V", "V_RT", "V_TV_MF", "R2"):
        pol = policy.select(req, arm)
        pol._model.phase = "RETRACT"
        pol._model.phase_enter_tick = 2800
        pol._model.sub_iters = 0
        pol._model.last_cmd_tick = 2765
        pol._applied = 1
        pol._version = 1
        vf = _make_frame(_make_clean_retract_row(2800, ee_z=0.540, active_cid=1000))
        pol.ingest(vf, 1)
        dummy = common34.move_pkt(1200, 1, np.array([-0.080, 0.0, 0.115]), 1.27, pol._model.token)
        _m, pkt, _, rsn = pol._choose_core(
            deepcopy(pol._model), deepcopy(pol._model), vf.row, dummy, 2797, 30.0
        )
        assert rsn != "R43_RT_CLEAN_RETRACT"
        assert math.isclose(pkt[6], 1.27, abs_tol=1e-6)

    # 3. TV skip_ret2 + fast_done: trigger ONLY on V_TV_MF and R2 (NEVER on V or V_RT)
    for arm, expect_tv in (("V", False), ("V_RT", False), ("V_TV_MF", True), ("R2", True)):
        pol = policy.select(req, arm)
        pol._model.phase = "RETRACT"
        pol._model.phase_enter_tick = 3960
        pol._model.sub_iters = 1
        pol._model.last_cmd_tick = 3961
        pol._applied = 1
        pol._version = 1
        # First ingest initializes _ret_scope_key and _ret_start_ee_z = 0.540 (just like real RETRACT)
        pol.ingest(_make_frame(_make_clean_retract_row(3960, ee_z=0.540, active_cid=1000)), 1)
        pol._ret_move1_cid = 1001
        vf_fin = None
        for tk, ez in ((3980, 0.590), (3990, 0.610), (4001, 0.630)):
            vf_fin = _make_frame(
                _make_clean_retract_row(
                    tk, ee_z=ez, active_cid=1001, arm_busy=1.0 if tk < 4001 else 0.0
                )
            )
            pol.ingest(vf_fin, 1)
        assert vf_fin is not None
        # 3a. Skip Move #2 in RETRACT
        dummy2 = common34.move_pkt(1201, 1, np.array([-0.050, 0.0, 0.050]), 0.55, pol._model.token)
        m_sk, pkt_sk, _, rsn_sk = pol._choose_core(
            deepcopy(pol._model), deepcopy(pol._model), vf_fin.row, dummy2, 3998, 30.0
        )
        assert (rsn_sk == "R43_TV_SKIP_RET2") is expect_tv, f"TV skip mismatch for {arm}: {rsn_sk}"
        if expect_tv:
            assert m_sk.phase == "VERIFY_TERMINAL" and pkt_sk == IDLE

        # 3b. Fast DONE in VERIFY_TERMINAL
        pol._model.phase = "VERIFY_TERMINAL"
        m_dn, pkt_dn, _, rsn_dn = pol._choose_core(
            deepcopy(pol._model), deepcopy(pol._model), vf_fin.row, IDLE, 3998, 30.0
        )
        assert (rsn_dn == "R43_TV_FAST_DONE") is expect_tv, f"TV done mismatch for {arm}: {rsn_dn}"
        if expect_tv:
            assert m_dn.phase == "DONE" and pkt_dn == IDLE


def test_r44_stdlib_recount_runs_cleanly_prelaunch():
    res = recount.recount_available()
    assert res["blocks_sha256"] == design.BLOCKS_SHA256
    assert res["non_inferiority_at42_margin_pp"] == -5.0
    assert res["stage_g1_diagnostic_only"]["planned_cells"] == 64
    assert res["stage_g2"]["planned_cells"] == 432
    assert res["stage_g3"]["planned_cells"] == 60
