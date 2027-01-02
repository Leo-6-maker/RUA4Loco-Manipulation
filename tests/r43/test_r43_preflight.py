"""Zero-physics preflight & unit tests for R43 Execution Harness (`B`, `V`, `R`, `Y`)."""

from __future__ import annotations

import csv
import hashlib
import math
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from research.r34 import common34
from research.r36b.vision import VisionFrame
from research.r42b import export_manifest as r42b_manifest
from research.r43 import design, policy, yaw_probe
from rua.harness.mobile import IDLE

ROOT = Path(__file__).resolve().parents[2]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _make_feed(
    *,
    tick: int = 100,
    bx: float = 0.0,
    by: float = 1.12,
    vy_lin: float = 0.0,
    base_yaw: float = 0.0,
    ee_xyz: tuple[float, float, float] = (0.425, 1.12, 0.545),
    obj_xyz: tuple[float, float, float] = (0.425, 1.12, 0.522),
    obj_vel: tuple[float, float, float] = (0.0, 0.0, 0.0),
    pad: int = 0,
    sup: int = 4,
    active_cid: int = 1000,
    arm_busy: int = 0,
    walking: int = 0,
) -> tuple[float, ...]:
    row = [0.0] * 52
    row[0] = float(tick)
    row[1] = tick * 0.01
    row[2] = tick * 0.01
    row[3] = float(tick * 10_000_000)
    row[4] = 2.0
    row[5] = 1.0
    row[6] = float(active_cid)
    row[7] = float(arm_busy)
    row[8], row[9], row[10] = ee_xyz
    row[11], row[12], row[13], row[14] = 0.0, 0.0, 0.0, 1.0
    row[15], row[16], row[17] = bx, by, 0.30
    row[24], row[25] = 0.044, 0.044
    row[28] = 15.0
    row[30], row[31], row[32] = obj_xyz
    row[33], row[34], row[35] = obj_vel
    row[36] = float(pad)
    row[37] = float(sup)
    row[38] = float(walking)
    row[40] = float(vy_lin)
    row[41] = 0.0
    row[42] = float(base_yaw)
    row[43] = 0.005
    row[45] = 60.0
    row[51] = 1.0
    return tuple(row)


def _make_frame(row: tuple[float, ...], *, source_tick: int | None = None) -> VisionFrame:
    t = int(round(row[0]))
    src = (t - 3) if source_tick is None else source_tick
    ns = t * 10_000_000
    return VisionFrame(
        row=row,
        tick=t,
        source_tick=src,
        lag_ticks=t - src,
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


def test_r42b_all_9_locked_files_remain_unchanged():
    for rel, expected in r42b_manifest.FROZEN_SCX_SHA256.items():
        assert _sha256(ROOT / rel) == expected, f"R42-B frozen file changed: {rel}"
    for rel, expected in r42b_manifest.LOCKED_DLY_SHA256.items():
        assert _sha256(ROOT / rel) == expected, f"R42-B locked D/L/Y file changed: {rel}"


def test_byaw_feed_index_matches_unpack_feed_and_prevents_false_early_stop():
    """Verify policy.FEED_BASE_YAW_IDX == 42 matches common34.unpack_feed['base_yaw'] (NOT row[40])."""
    row = _make_feed(tick=500, bx=0.005, by=1.12, vy_lin=0.0, base_yaw=0.25, walking=1)
    unpacked = common34.unpack_feed(row)
    assert math.isclose(row[policy.FEED_BASE_YAW_IDX], unpacked["base_yaw"], abs_tol=0.0)
    assert policy.FEED_BASE_YAW_IDX == 42
    assert row[40] == 0.0 and row[42] == 0.25

    cell = design.expand_stage("C")[0]
    req = design.request_for(cell)
    pol = policy.select(req, "B")
    pol._model.phase = "WALK_EXEC"
    pol._model.walk_wps = [(np.array([-0.006, 1.12]), 0.0)]
    pol._model.walk_wp_idx = 0
    pol._model.walk_dest_phase = "CHECK_ALIGN_B"
    pol._applied = 1
    pol._version = 1
    pol.ingest(_make_frame(row), 1)

    before = deepcopy(pol._model)
    after = deepcopy(pol._model)
    walk_pkt = common34.walk_pkt(1010, 1, 0.12, 0.0, 0.0, 0.28, before.token)
    _m, out_pkt, _w, reason = pol._choose_core(before, after, row, walk_pkt, 497, 30.0)
    # With real base_yaw=0.25 > 0.09, MUST NOT early_stop (must clamp forward vx to 0.0 instead!)
    assert reason == "R42B_DOCK_CLAMP_WALK"
    assert out_pkt[0] == 5 and out_pkt[3] == 0.0


def test_deadline_cutoff_blocks_hw_cmds_but_allows_idle_done_for_all_arms():
    cell = design.expand_stage("C")[0]
    req = design.request_for(cell)
    for arm in ("B", "V", "R", "R2"):
        pol = policy.select(req, arm)
        before = deepcopy(pol._model)
        after = deepcopy(pol._model)
        pkt_move = common34.move_pkt(1137, 1, np.array([0.0, 0.0, 0.05]), 0.5, before.token)
        # At tick 4192 (>= cutoff), hardware packet MUST be blocked to IDLE!
        m_blk, p_blk, _w, rsn = pol._apply_deadline_guard(
            before, after, pkt_move, 0, "move", policy.DEADLINE_CMD_CUTOFF_TICK
        )
        assert p_blk == IDLE
        assert rsn == "R43_DEADLINE_CMD_CUTOFF"
        # At tick 4199, IDLE DONE declaration MUST STILL be permitted!
        after_done = deepcopy(before)
        after_done.phase = "DONE"
        after_done.claimed_success = True
        after_done.done_tick = 4199
        m_ok, p_ok, _w2, rsn2 = pol._apply_deadline_guard(
            before, after_done, IDLE, 0, "R43_TV_FAST_DONE", 4199
        )
        assert p_ok == IDLE
        assert m_ok.phase == "DONE" and m_ok.claimed_success is True
        assert rsn2 == "R43_TV_FAST_DONE"


def test_r43_ra_clean_retract_and_evidence_gated_verify_only_on_arm_r():
    cell = design.expand_stage("S")[0]
    req = design.request_for(cell)

    pol_v = policy.select(req, "V")
    pol_r = policy.select(req, "R")
    assert pol_v.identity()["effect"]["method"] == "V"
    assert pol_v.identity()["effect"]["r43_ra_enabled"] is False
    assert pol_r.identity()["effect"]["method"] == "R"
    assert pol_r.identity()["effect"]["r43_ra_enabled"] is True

    # Setup RETRACT Move #1 test: arm R emits 0.72 s vertical-priority retract; arm V stays default!
    row0 = _make_feed(tick=3800, ee_xyz=(0.425, 1.12, 0.540), obj_xyz=(0.425, 1.12, 0.522))
    for pol in (pol_v, pol_r):
        pol._model.phase = "RETRACT"
        pol._model.phase_enter_tick = 3800
        pol._model.sub_iters = 0
        pol._model.last_cmd_tick = 3765
        pol._applied = 1
        pol._version = 1
        pol.ingest(_make_frame(row0), 1)

    def _dummy_retract_pkt(pol):
        return common34.move_pkt(1200, 1, np.array([-0.080, 0.0, 0.115]), 1.27, pol._model.token)

    _mv, pkt_v, _, rsn_v = pol_v._choose_core(
        deepcopy(pol_v._model), deepcopy(pol_v._model), row0, _dummy_retract_pkt(pol_v), 3797, 30.0
    )
    _mr, pkt_r, _, rsn_r = pol_r._choose_core(
        deepcopy(pol_r._model), deepcopy(pol_r._model), row0, _dummy_retract_pkt(pol_r), 3797, 30.0
    )
    assert rsn_v != "R43_RT_CLEAN_RETRACT"
    assert rsn_r == "R43_RT_CLEAN_RETRACT"
    assert pkt_r[0] == 1
    assert math.isclose(pkt_r[6], policy.R43_RETRACT_DUR_S, abs_tol=1e-9)
    assert math.hypot(pkt_r[3], pkt_r[4], pkt_r[5]) <= 0.20  # strictly <= 0.30 m plant34 limit!
    assert pkt_r[5] >= policy.R43_RETRACT_REF_Z_MIN_M

    # Now simulate Move #1 sent (cid=1200) and accumulating >= 3 fresh frames spanning >= 20 ticks
    pol_r._ret_move1_cid = 1200
    for tk, ez in ((3840, 0.575), (3855, 0.595), (3875, 0.618)):
        rf = _make_feed(
            tick=tk,
            ee_xyz=(0.405, 1.12, ez),
            obj_xyz=(0.428, 1.121, 0.522),  # err = 3.16 mm <= 12.5 mm
            active_cid=1200,
            arm_busy=1 if tk < 3875 else 0,
        )
        pol_r.ingest(_make_frame(rf), 1)

    # Check _tv_evidence_ready passes with comfortable margins!
    r_done1 = _make_feed(
        tick=3875,
        ee_xyz=(0.405, 1.12, 0.618),  # rise = 78 mm >= 50, dist = 98.7 mm >= 90
        obj_xyz=(0.428, 1.121, 0.522),
        active_cid=1200,
        arm_busy=0,
    )
    ok, diag = pol_r._tv_evidence_ready(r_done1, 3872, 30.0)
    assert ok is True
    assert diag["rise_mm"] >= 50.0
    assert diag["dist_mm"] >= 90.0
    assert diag["wrist_b_mm"] >= 30.0
    assert diag["err_mm"] <= 12.5

    # Reject if err_mm = 13.0 mm (> 12.5 mm tight safety margin!)
    r_bad_err = _make_feed(
        tick=3876,
        ee_xyz=(0.405, 1.12, 0.618),
        obj_xyz=(0.438, 1.12, 0.522),  # 13.0 mm > 12.5 mm
        active_cid=1200,
        arm_busy=0,
    )
    ok_bad, _ = pol_r._tv_evidence_ready(r_bad_err, 3873, 30.0)
    assert ok_bad is False


def test_r43_blocks_disjoint_balanced_and_single_stop(tmp_path: Path):
    assert design.verify_blocks_file() == design.BLOCKS_SHA256
    rows = design.load_blocks()
    assert len(rows) == 140
    seeds = {int(r["vision_seed"]) for r in rows}
    assert len(seeds) == 140

    # Verify 0 overlap with R42-A & R42-B blocks
    for rel in ("research/r42a/blocks.csv", "research/r42b/blocks.csv"):
        with (ROOT / rel).open(encoding="utf-8", newline="") as fh:
            old = {int(r["vision_seed"]) for r in csv.DictReader(fh)}
        assert len(seeds & old) == 0

    for st, expected_cells in design.STAGE_CELL_COUNTS.items():
        cells = design.expand_stage(st)
        assert len(cells) == expected_cells

    # Verify single STOP halts ALL 5 stages
    ok_win = design.check_window_and_stop(
        "Y", now_utc=datetime(2026, 12, 31, 8, 0, tzinfo=UTC), base=tmp_path
    )
    assert ok_win["remaining_cells"] == 280
    design.stop_marker(base=tmp_path).write_text('{"stopped": true}\n', encoding="utf-8")
    for st in design.STAGES:
        with pytest.raises(ValueError, match="global STOP active"):
            design.check_window_and_stop(
                st, now_utc=datetime(2026, 12, 31, 8, 0, tzinfo=UTC), base=tmp_path
            )


def test_r43_r2_horizon_gate_preserves_early_retract_and_triggers_urgent():
    """Verify R2 keeps standard 1.27 s Move #1 for t < 3940 (finger-caging) & uses 0.72 s at t >= 3940."""
    cell = design.expand_stage("S2")[0]
    req = design.request_for(cell)
    pol_r2 = policy.select(req, "R2")
    assert pol_r2.identity()["effect"]["method"] == "R2"
    assert pol_r2.identity()["effect"]["r43_urgent_retract_only"] is True

    # Early release at tick 2800 (< 3940): R2 MUST NOT override Move #1 (keeps passive finger-caging!)
    r_early = _make_feed(tick=2800, ee_xyz=(0.425, 1.12, 0.540), obj_xyz=(0.425, 1.12, 0.522))
    pol_r2._model.phase = "RETRACT"
    pol_r2._model.phase_enter_tick = 2800
    pol_r2._model.sub_iters = 0
    pol_r2._model.last_cmd_tick = 2765
    pol_r2._applied = 1
    pol_r2._version = 1
    pol_r2.ingest(_make_frame(r_early), 1)
    dummy = common34.move_pkt(1200, 1, np.array([-0.080, 0.0, 0.115]), 1.27, pol_r2._model.token)
    _m1, pkt1, _, rsn1 = pol_r2._choose_core(
        deepcopy(pol_r2._model), deepcopy(pol_r2._model), r_early, dummy, 2797, 30.0
    )
    assert rsn1 != "R43_RT_CLEAN_RETRACT"
    assert math.isclose(pkt1[6], 1.27, abs_tol=1e-6)

    # Urgent terminal horizon at tick 3960 (>= 3940): R2 MUST emit 0.72 s vertical-priority retract!
    r_late = _make_feed(tick=3960, ee_xyz=(0.425, 1.12, 0.540), obj_xyz=(0.425, 1.12, 0.522))
    pol_r2._model.phase_enter_tick = 3960
    pol_r2._model.last_cmd_tick = 3925
    pol_r2.ingest(_make_frame(r_late), 1)
    _m2, pkt2, _, rsn2 = pol_r2._choose_core(
        deepcopy(pol_r2._model), deepcopy(pol_r2._model), r_late, dummy, 3957, 30.0
    )
    assert rsn2 == "R43_RT_CLEAN_RETRACT"
    assert math.isclose(pkt2[6], policy.R43_RETRACT_DUR_S, abs_tol=1e-9)


def test_r43_stage_y_fsm_parity_and_check_proposal():
    from rua.harness.receipts import check_proposal

    fsm = yaw_probe.YawPrimitiveFSM("Y1", 1, 0)
    assert fsm.arm == "Y1" and fsm.yaw_sign == 1 and fsm.claimed_success is False
    # Drive FSM through WAIT_SETTLE -> PRESET_LIFT and validate credential=0 against check_proposal!
    r_wait = _make_feed(tick=15, bx=-0.01, by=0.0, ee_xyz=(0.425, 0.0, 0.56))
    ph, pkt = fsm.step(r_wait)
    assert ph == "PRESET_LIFT"
    assert check_proposal(pkt, 1) == int(pkt[1])
    # Also verify ±0.05 rad yaw packet passes check_proposal with credential=0!
    pkt_yaw = common34.move_pkt(1002, 1, np.zeros(3), 0.8, 0, dyaw_rad=0.05)
    assert check_proposal(pkt_yaw, 1) == 1002
