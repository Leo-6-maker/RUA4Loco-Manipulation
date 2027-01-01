"""Concise offline preflight & mechanism isolation tests for R45 (0 physics starts)."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

import pytest

from research.r37.provider import Applied
from research.r45 import d_replay, design, policy, recount
from rua.harness.mobile import MobileRequest

ROOT = Path(__file__).resolve().parents[2]


def _make_row(
    *,
    tick: int = 3300,
    ee_x: float = 0.57,
    ee_y: float = 0.96,
    ee_z: float = 0.538,
    obj_x: float = 0.57,
    obj_y: float = 0.96,
    obj_z: float = 0.520,
    sup: int = 4,
    pad: int = 0,
    cid: int = 22,
    epoch: int = 1,
) -> tuple[float, ...]:
    row = [0.0] * 52
    row[0] = float(tick)
    row[1] = tick * 0.01
    row[2] = tick * 0.01 - 0.005
    row[3] = float(tick * 10_000_000)
    row[4] = 2.0  # active mode
    row[5] = float(epoch)
    row[6] = float(cid)
    row[7] = 0.0  # arm idle
    row[8], row[9], row[10] = ee_x, ee_y, ee_z
    row[11], row[12], row[13], row[14] = 0.0, 0.0, 0.0, 1.0  # identity quat (wrist well clear)
    row[15], row[16], row[17] = 0.14, 0.96, 0.32  # base safely docked at Table B
    row[24], row[25] = 0.044, 0.044  # gripper open
    row[26], row[27], row[28] = 0.0, 0.0, 15.0  # all 4 feet bitmask (0b1111)
    row[29] = 0.0  # not protected
    row[30], row[31], row[32] = obj_x, obj_y, obj_z
    row[36] = float(pad)
    row[37] = float(sup)
    row[38] = 0.0  # walk_busy = 0
    row[42] = 0.0  # base_yaw
    row[45] = 60.0  # settled stance steps (>= 55 required by standing())
    return tuple(row)


def _setup_regrasp_policy(
    arm: str,
    *,
    phase: str = "REGRASP_B_DESCEND",
    prev_start_z: float,
    prev_cmd_dz: float = -0.022,
    first_start_z: float = 0.620,
    first_cmd_dz: float = -0.100,
    tick: int = 3300,
) -> tuple[policy.R45Policy, object, object, tuple[float, ...]]:
    req = MobileRequest(task_id="r45_unit_test", goal_xy=(0.57, 0.96), max_retries=3)
    pol = policy.select(req, arm)
    m = pol._model
    m.phase = phase
    m.phase_enter_tick = tick - 120
    m.sub_iters = 2
    m.cid = 22
    m.grasp_xy = (0.57, 0.96)
    m.grasp_z = 0.520
    pol._applied = pol._version
    pol._pending = None
    pol._writing = None
    pol._unresolved = False
    pol._halted = False
    pol._grasp_phase = phase
    pol._grasp_scope = pol.scope
    pol._grasp_steps = (
        Applied(
            21, 1, pol._version, tick - 100, tick - 99, 1000, first_start_z, first_cmd_dz, tick - 90
        ),
        Applied(
            22, 1, pol._version, tick - 50, tick - 49, 2000, prev_start_z, prev_cmd_dz, tick - 40
        ),
    )
    return pol, m


def test_default_deny_launch_lock_and_sha_integrity():
    assert design.LAUNCH_AUTHORIZED is False
    with pytest.raises(RuntimeError, match="NOT authorized"):
        design.assert_authorized(stage="M", needed_cells=1, require_host_plant=False)
    assert design.verify_policy_lock() == design.POLICY_SHA256
    assert design.verify_matrix_locks() == design.BLOCKS_SHA256


def test_matrix_balance_counts_and_zero_prior_seed_collisions():
    idx = design.all_cells_index()
    assert len(idx) == design.MAX_TOTAL_CELLS == 412

    m_blocks = design.load_blocks("M")
    t_blocks = design.load_blocks("T")
    d_blocks = design.load_blocks("D")
    assert len(m_blocks) == 96
    assert len(t_blocks) == 20
    assert len(d_blocks) == 16

    # Exact M stratification: 2 delays x 4 rel_rl x 6 arm perms x 2 reps = 96
    m_strata = Counter(
        (int(b["xr_added_ms"]), int(b["relative_rl_phase"]), b["arm_1"], b["arm_2"], b["arm_3"])
        for b in m_blocks
    )
    assert len(m_strata) == 48 and set(m_strata.values()) == {2}

    # Exact T stratification: 5 templates x 2 delays x 2 reps = 20
    t_strata = Counter((b["template"], int(b["xr_added_ms"])) for b in t_blocks)
    assert len(t_strata) == 10 and set(t_strata.values()) == {2}

    # Exact D stratification: 8 at 0 ms + 8 at 40 ms, 4 arms
    d_delays = Counter(int(b["xr_added_ms"]) for b in d_blocks)
    assert d_delays == {0: 8, 40: 8}
    assert all(
        (b["arm_1"], b["arm_2"], b["arm_3"], b["arm_4"]) == ("V", "V_Cap2", "V_DS", "V_DS_Ratio")
        for b in d_blocks
    )

    # Zero vision_seed collisions with all prior R41-R44 blocks
    prior_seeds: set[int] = set()
    for p in ROOT.glob("research/r4*/blocks*.csv"):
        if p.parent.name == "r45":
            continue
        with p.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("vision_seed"):
                    prior_seeds.add(int(r["vision_seed"]))
    new_seeds = [int(b["vision_seed"]) for b in (*m_blocks, *t_blocks)]
    assert len(new_seeds) == len(set(new_seeds))
    assert not (set(new_seeds) & prior_seeds)


def test_policy_isolation_moving_partial_stall_and_guards():
    down_pkt = (1.0, 23.0, 1.0, 0.0, 0.0, -0.011, 0.45, 0.044, 1.0, 0.0, 0.0, 0.0)

    def _run(
        arm: str,
        *,
        prev_start_z: float,
        ee_z: float = 0.538,
        obj_z: float = 0.520,
        sup: int = 4,
        phase: str = "REGRASP_B_DESCEND",
    ):
        pol, m = _setup_regrasp_policy(arm, phase=phase, prev_start_z=prev_start_z)
        row = _make_row(ee_z=ee_z, obj_z=obj_z, sup=sup)
        out_m, out_pkt, _, reason = pol._choose_core(m, m, row, down_pkt, 3297, 30.0)
        return out_m.phase, int(out_pkt[0]), reason

    # 1. Moving descent (actual_drop = 8.5 mm, gain = 0.386): ONLY V_Cap2 early-closes
    assert _run("V", prev_start_z=0.5465)[:2] == ("REGRASP_B_DESCEND", 1)
    assert _run("V_Cap2", prev_start_z=0.5465) == ("REGRASP_B_CLOSE", 0, "R45_V_CAP2_EARLY_CLOSE")
    assert _run("V_DS", prev_start_z=0.5465)[:2] == ("REGRASP_B_DESCEND", 1)
    assert _run("V_DS_Ratio", prev_start_z=0.5465)[:2] == ("REGRASP_B_DESCEND", 1)

    # 2. Partial stiction (actual_drop = 3.5 mm, gain = 0.159): V_Cap2 & V_DS_Ratio fire; V & V_DS continue
    assert _run("V", prev_start_z=0.5415)[:2] == ("REGRASP_B_DESCEND", 1)
    assert _run("V_Cap2", prev_start_z=0.5415)[0] == "REGRASP_B_CLOSE"
    assert _run("V_DS", prev_start_z=0.5415)[:2] == ("REGRASP_B_DESCEND", 1)
    assert _run("V_DS_Ratio", prev_start_z=0.5415) == (
        "REGRASP_B_CLOSE",
        0,
        "R45_V_DS_RATIO_EARLY_CLOSE",
    )

    # 3. WBC saturation stall (actual_drop = 0.6 mm, gain = 0.027): V_Cap2, V_DS, V_DS_Ratio fire; V never fires
    assert _run("V", prev_start_z=0.5386)[:2] == ("REGRASP_B_DESCEND", 1)
    assert _run("V_Cap2", prev_start_z=0.5386)[0] == "REGRASP_B_CLOSE"
    assert _run("V_DS", prev_start_z=0.5386) == ("REGRASP_B_CLOSE", 0, "R45_V_DS_EARLY_CLOSE")
    assert _run("V_DS_Ratio", prev_start_z=0.5386)[0] == "REGRASP_B_CLOSE"

    # 4. Vision geometry guard (dz_vis = 35 mm > 24 mm): V_DS & V_DS_Ratio abstain; blind V_Cap2 still fires
    assert _run("V_DS", prev_start_z=0.5386, ee_z=0.555, obj_z=0.520)[:2] == (
        "REGRASP_B_DESCEND",
        1,
    )
    assert _run("V_DS_Ratio", prev_start_z=0.5386, ee_z=0.555, obj_z=0.520)[:2] == (
        "REGRASP_B_DESCEND",
        1,
    )
    assert _run("V_Cap2", prev_start_z=0.5386, ee_z=0.555, obj_z=0.520)[0] == "REGRASP_B_CLOSE"

    # 5. Strict phase isolation: Table A DESCEND_GRASP is NEVER touched by R45
    for arm in policy.R45_ARMS:
        ph, op, rsn = _run(arm, prev_start_z=0.5386, phase="DESCEND_GRASP")
        assert not (rsn or "").startswith("R45_"), (
            f"{arm} unexpectedly fired in DESCEND_GRASP: {rsn}"
        )

    # 6. WG v2 safety priority: 3 confirmed down cmds + high windup debt + low wrist fires WG v2 FIRST
    pol, m = _setup_regrasp_policy(
        "V_DS",
        phase="REGRASP_B_DESCEND",
        prev_start_z=0.5256,
        prev_cmd_dz=-0.060,
        first_start_z=0.545,
        first_cmd_dz=-0.060,
    )
    pol._grasp_steps = (
        Applied(20, 1, pol._version, 3185, 3186, 500, 0.560, -0.060, 3190),
        *pol._grasp_steps,
    )
    row = _make_row(ee_z=0.525, obj_z=0.520)
    out_m, out_pkt, _, rsn = pol._choose_core(m, m, row, down_pkt, 3297, 30.0)
    assert rsn.startswith("R41B_WG_"), f"expected WG v2 priority, got {rsn}"
    assert not any(e.get("kind") == "r45_regrasp_early_close" for e in pol.shadow)


def test_r44_errata_fixes_token_idx8_and_recount_false_done(tmp_path):
    # Erratum #3: CmdPacket.token is index 8 (NOT 11!)
    pkt = (1.0, 7.0, 1.0, 0.0, 0.0, -0.02, 0.5, 0.044, 999.0, 0.1, 0.2, 0.3)
    patched = d_replay.patch_packet_token(pkt, 777777)
    assert patched[8] == 777777.0
    assert patched[11] == 0.3

    # Erratum #2: recount internal_false_done excludes ABORTED runs (counts ONLY DONE & at42=0)
    m_blocks = design.load_blocks("M")
    b0 = m_blocks[0]
    rows = [
        dict(
            stage="M",
            block_id=b0["block_id"],
            arm="V",
            run_id="r_abort",
            delay_ms=b0["xr_added_ms"],
            at42="0",
            measured_exit42="0",
            delivered_exit42="0",
            full_acceptance="0",
            J="0",
            final_phase="ABORTED",
            done_tick="3100",
            safety_stop="0",
            collision="0",
            floor_drop="0",
            false_public="0",
        ),
        dict(
            stage="M",
            block_id=b0["block_id"],
            arm="V_DS",
            run_id="r_done_false",
            delay_ms=b0["xr_added_ms"],
            at42="0",
            measured_exit42="0",
            delivered_exit42="0",
            full_acceptance="0",
            J="0",
            final_phase="DONE",
            done_tick="3250",
            safety_stop="0",
            collision="0",
            floor_drop="0",
            false_public="0",
        ),
    ]
    _, counters = recount.validate_stage_rows("M", m_blocks, rows)
    assert counters["internal_false_done"] == 1

    # Stage D sync diagnostic MUST reject fabricated J / full_acceptance
    d_blocks = design.load_blocks("D")
    db0 = d_blocks[0]
    bad_d = [
        dict(
            stage="D",
            block_id=db0["block_id"],
            arm="V",
            run_id="d_bad",
            delay_ms=db0["xr_added_ms"],
            at42="1",
            measured_exit42="1",
            delivered_exit42="1",
            full_acceptance="1",
            J="1",
            final_phase="DONE",
        )
    ]
    with pytest.raises(ValueError, match="NA"):
        recount.validate_stage_rows("D", d_blocks, bad_d)

    # Pure-stdlib recount handles both empty pre-launch dirs and sealed ledgers cleanly
    empty_out = recount.recount_all(tmp_path)
    assert empty_out["stages"]["M"]["status"] == "not_started"
    out = recount.recount_all()
    assert out["stages"]["M"]["status"] in ("not_started", "present")
    assert out["stages"]["D"]["planned_blocks"] == 16


@pytest.mark.skipif(
    not (Path.home() / "rua-experiments/r44-agy-v1-G2/ledger.csv").is_file(),
    reason="host-only sealed R44 G2 trajectories not present on CI",
)
def test_host_stage_d_all_16_prefixes_preflight_clean():
    d_cells = [c for c in design.expand_stage("D") if c["arm"] == "V"]
    assert len(d_cells) == 16
    for cell in d_cells:
        res = d_replay.inspect_source_prefix(cell)
        assert res["ok"] is True, (
            f"{cell['block_id']} ({cell['source_block_id']}) failed: {res['reason']}"
        )
        assert res["fork_phase"] == "REGRASP_B_PRE"
        assert res["n_prefix_cmds"] > 0
