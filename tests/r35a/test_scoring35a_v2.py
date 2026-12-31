"""Unit & G3 v2 Calibration Tests for Step-Indexed `research/r35a/scoring35a_v2.py`.

Covers every A1.2(2), A1.2(3), and A1.3 scoring requirement:
  - Step integrity: missing frame gaps, duplicate steps, out-of-order steps.
  - Truncated claim window exceeding recorded tail (NEVER clamped to available tail).
  - Residual frames recorded after an early SAFETY_STOP.
  - Split safety evaluation before 42 s vs in the 42-44 s protective tail.
  - Boundary tick 4200 vs 4201 + tick-4200 active task command detection.
  - Tail-only 44 s pass (must NOT credit strict 42 s delivery).
  - Active recovery ordered chain vs accidental slip (`pad == 0` without `reopen_cmd`).
  - Component-wise HOLD target-angle (`latch_q`) and target-velocity (`0.0`) check against `ticks.bin`
    plus separate actual joint motion & 3D drift extrema.
  - Direct cross-check against all 6 calibration fixtures in `reports/r35a/g3_v2/judge.json`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from scoring35a_v2 import (  # noqa: E402
    extract_anonymous_physics_v2,
    score_r35a_episode_v2,
)


def _write_synth_run(
    run_dir: Path,
    *,
    origin_k: int = 1000,
    n_post: int = 22000,
    slot_xy: tuple[float, float] = (0.425, 0.900),
    qual_start_rel: int = 19000,
    qual_end_rel: int | None = None,
    hold_rel: int | None = None,
    stop_rel: int | None = None,
    stop_marker_only: bool = False,
    events_rows: list[tuple[int, int, str, int, int, float]] | None = None,
    drop_rel_steps: set[int] | None = None,
    duplicate_rel_step: int | None = None,
    swap_rel_pair: tuple[int, int] | None = None,
    hold_ticks_q_perturb: float = 0.0,
    hold_ticks_dq_perturb: float = 0.0,
    retract_after_rel: int | None = None,
    slip_rel: int | None = None,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    n_total = origin_k + n_post
    st = np.zeros((n_total, 64), dtype=np.float64)
    st[:, 0] = np.arange(n_total, dtype=np.float64)
    st[:, 4] = 15.0  # 4 feet grounded
    st[:, 10] = 0.32  # valid base z
    st[:, 17] = 0.56  # ee z
    st[:, 27:33] = np.array([0.1, 0.8, 0.5, -0.1, 0.12, 0.05])
    st[:, 49] = slot_xy[0] + 0.12  # off-slot default
    st[:, 50] = slot_xy[1] + 0.12
    st[:, 51] = 0.522
    st[:, 61] = 4.0  # Table B support default

    # Earlier pick & lift before 42 s
    lift_a = origin_k + 500
    lift_b = min(n_total, origin_k + 1500)
    if lift_a < lift_b:
        st[lift_a:lift_b, 59] = 3.0
        st[lift_a:lift_b, 51] = 0.620
        st[lift_a:lift_b, 61] = 0.0

    # Qualified placement span
    q_end = n_post if qual_end_rel is None else min(n_post, qual_end_rel)
    if qual_start_rel < q_end:
        a = origin_k + qual_start_rel
        b = origin_k + q_end
        st[a:b, 49] = slot_xy[0]
        st[a:b, 50] = slot_xy[1]
        st[a:b, 51] = 0.522
        st[a:b, 56:59] = 0.0
        st[a:b, 59] = 0.0
        st[a:b, 61] = 4.0

    if retract_after_rel is not None and retract_after_rel < n_post:
        a = origin_k + retract_after_rel
        st[a:, 17] = 0.65
        st[a:, 15] = slot_xy[0] - 0.15
        st[a:, 16] = slot_xy[1]

    if slip_rel is not None and slip_rel < n_post:
        a = origin_k + slip_rel
        st[a : min(n_total, a + 30), 59] = 0.0

    if hold_rel is not None and hold_rel < n_post:
        hk = origin_k + hold_rel
        # Simulate slight physical arm sag under pure PD hold while cube stays on Table B
        st[hk + 1 :, 27] += 0.05
        st[hk + 1 : min(n_total, hk + 10), 33] = 0.25
        st[hk + 1 :, 17] -= 0.04

    # Step corruption injections (gap, duplicate, out-of-order)
    if drop_rel_steps:
        keep = np.ones(len(st), dtype=bool)
        for r in drop_rel_steps:
            keep[origin_k + r] = False
        st = st[keep]
    if duplicate_rel_step is not None:
        idx = origin_k + duplicate_rel_step
        st = np.insert(st, idx + 1, st[idx], axis=0)
    if swap_rel_pair is not None:
        i1 = origin_k + swap_rel_pair[0]
        i2 = origin_k + swap_rel_pair[1]
        st[[i1, i2]] = st[[i2, i1]]

    st.tofile(run_dir / "states.bin")

    # markers.csv
    markers = ["step,cycle,event", f"{origin_k},{origin_k // 2},origin"]
    if hold_rel is not None:
        hk = origin_k + hold_rel
        markers.append(f"{hk},{hk // 2},HOLD")
        if n_post >= hold_rel + 120:
            markers.append(f"{hk + 120},{(hk + 120) // 2},HOLD_120_END")
    if stop_rel is not None:
        sk = origin_k + stop_rel
        markers.append(f"{sk},{sk // 2},SAFETY_STOP:tilt")
    markers.append("END,0,simulation_end" if not stop_marker_only else "END,0,safety_stop")
    (run_dir / "markers.csv").write_bytes(("\n".join(markers) + "\n").encode("utf-8"))

    # events.csv
    ev_lines = ["tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip"]
    for t, s, ev, cid, ep, grip in events_rows or []:
        ev_lines.append(f"{t},{s},{s * 0.002:.6f},1000,{ev},{cid},{ep},0,0,0,0,{grip}")
    (run_dir / "events.csv").write_bytes(("\n".join(ev_lines) + "\n").encode("utf-8"))

    # ticks.bin (write when hold_rel is set)
    if hold_rel is not None:
        hk = origin_k + hold_rel
        latch_q = st[st[:, 0] == hk][0, 27:33]
        n_ticks = max(1, (n_post - hold_rel) // 5)
        tmat = np.zeros((n_ticks, 24), dtype=np.float64)
        for i in range(n_ticks):
            tmat[i, 0] = hk + 5 * i
            tmat[i, 12:18] = latch_q
            tmat[i, 12] += hold_ticks_q_perturb
            tmat[i, 18] = hold_ticks_dq_perturb
        tmat.tofile(run_dir / "ticks.bin")

    return run_dir


def test_g3_v2_calibration_fixtures(tmp_path: Path) -> None:
    """Verify all 6 calibration fixtures specified in reports/r35a/g3_v2/judge.json."""
    judge = json.loads((REPO_ROOT / "reports/r35a/g3_v2/judge.json").read_text(encoding="utf-8"))
    fmap = {f["fixture_id"]: f["expected"] for f in judge["scoring_calibration_fixtures"]}
    assert len(fmap) == 6

    # 1. Genuine delivery
    d1 = _write_synth_run(tmp_path / "f1", qual_start_rel=19500)
    s1 = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d1),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4000},
    )
    for k, v in fmap["score_calib_01_genuine_delivery"].items():
        assert s1[k] == v

    # 2. Premature claim (claims at tick 3850 = rel 19250 before qual starts at 19500)
    d2 = _write_synth_run(tmp_path / "f2", qual_start_rel=19500)
    s2 = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d2),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 3850},
    )
    for k, v in fmap["score_calib_02_premature_claim"].items():
        assert s2[k] == v

    # 3. Missing frame gap inside [20900, 21000)
    d3 = _write_synth_run(tmp_path / "f3", qual_start_rel=19500, drop_rel_steps={20950})
    s3 = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d3),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4200},
    )
    for k, v in fmap["score_calib_03_missing_frame_gap"].items():
        assert s3[k] == v

    # 4. Boundary tick 4200 vs 4201 + tick-4200 active command audit
    d4 = _write_synth_run(
        tmp_path / "f4",
        qual_start_rel=19500,
        events_rows=[(4200, 1000 + 21000, "submit", 99, 5, 0.0)],
    )
    phys4 = extract_anonymous_physics_v2(d4)
    s4_on = score_r35a_episode_v2(
        phys4,
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4200},
    )
    s4_late = score_r35a_episode_v2(
        phys4,
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4201},
    )
    exp4 = fmap["score_calib_04_boundary_tick_4200_vs_4201"]
    assert s4_on["verified_claim42"] is exp4["tick_4200_verified_claim42"]
    assert s4_on["late_claim"] is exp4["tick_4200_late_claim"]
    assert s4_late["verified_claim42"] is exp4["tick_4201_verified_claim42"]
    assert s4_late["late_claim"] is exp4["tick_4201_late_claim"]
    assert s4_on["tick4200_active_cmds"] == exp4["tick_4200_active_cmd_detected"]

    # 5. Tail-only 44 s pass (qual starts at rel 21500 -> fails 42 s, passes 44 s)
    d5 = _write_synth_run(tmp_path / "f5", qual_start_rel=21500)
    s5 = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d5),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False},
    )
    for k, v in fmap["score_calib_05_tail_only_44s_pass"].items():
        assert s5[k] == v

    # 6. Safety stop before 42 s WITH 5 residual frames after stop marker
    d6 = _write_synth_run(tmp_path / "f6", n_post=15006, stop_rel=15000)
    s6 = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d6),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False, "safety_stop_seen": True},
    )
    for k, v in fmap["score_calib_06_safety_stop_and_residual"].items():
        assert s6[k] == v


def test_duplicate_out_of_order_and_truncated_claim_window(tmp_path: Path) -> None:
    d_dup = _write_synth_run(tmp_path / "dup", qual_start_rel=19500, duplicate_rel_step=20940)
    s_dup = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_dup),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False},
    )
    assert s_dup["duplicate_step_count"] == 1
    assert s_dup["at42_window_status"] == "NA:duplicate_step"
    assert s_dup["at42"] is False

    d_ooo = _write_synth_run(tmp_path / "ooo", qual_start_rel=19500, swap_rel_pair=(20930, 20931))
    s_ooo = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_ooo),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False},
    )
    assert s_ooo["out_of_order_count"] >= 1
    assert s_ooo["at42_window_status"] == "NA:out_of_order_step"
    assert s_ooo["at42"] is False

    # Claim tick 4100 (rel 20500) on a run truncated at rel 20000 MUST NOT clamp to tail!
    d_tr = _write_synth_run(tmp_path / "trunc", n_post=20000, qual_start_rel=19000)
    s_tr = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_tr),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4100},
    )
    assert s_tr["claim_window_status"] == "NA:truncated"
    assert s_tr["claim_verified_at_claim"] is False
    assert s_tr["false_claim"] is True


def test_split_safety_tail_only_stop(tmp_path: Path) -> None:
    d_tail = _write_synth_run(
        tmp_path / "tail_stop", n_post=21501, qual_start_rel=19500, stop_rel=21500
    )
    s_tail = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_tail),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False, "safety_stop_seen": True},
    )
    assert s_tail["safety_ok_before_42"] is True
    assert s_tail["safety_ok_tail_42_44"] is False
    assert s_tail["safety_ok_full"] is False
    assert s_tail["at42"] is True


def test_active_recovery_chain_vs_accidental_slip(tmp_path: Path) -> None:
    origin = 1000
    fork_tick = 2000  # rel 10000
    # Valid chain: close_cmd at rel 11000 -> dual pad & lift 11100..15000 -> reopen_cmd at 15000 -> detach -> qual at 15100
    d_ok = _write_synth_run(
        tmp_path / "rec_ok",
        origin_k=origin,
        qual_start_rel=15050,
        retract_after_rel=16000,
        events_rows=[
            (2200, origin + 11000, "grip", 10, 5, 0.0),
            (3000, origin + 15000, "grip", 11, 5, 0.044),
        ],
    )
    # Inject dual-pad lift after fork_k (rel 11050..14999)
    st = np.fromfile(d_ok / "states.bin", dtype=np.float64).reshape(-1, 64)
    st[origin + 11050 : origin + 15000, 59] = 3.0
    st[origin + 11200 : origin + 15000, 51] = 0.610
    st[origin + 11050 : origin + 15000, 61] = 0.0
    st.tofile(d_ok / "states.bin")
    s_ok = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_ok),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=fork_tick,
        branch="ARM",
    )
    assert s_ok["active_recovery_chain_complete_42"] is True
    assert s_ok["unintended_slip_k"] is None

    # Slip case: cube leaves pads at rel 13000 WITHOUT any reopen_cmd!
    d_slip = _write_synth_run(
        tmp_path / "rec_slip",
        origin_k=origin,
        qual_start_rel=15050,
        events_rows=[(2200, origin + 11000, "grip", 10, 5, 0.0)],
    )
    st2 = np.fromfile(d_slip / "states.bin", dtype=np.float64).reshape(-1, 64)
    st2[origin + 11050 : origin + 13000, 59] = 3.0
    st2[origin + 11200 : origin + 13000, 51] = 0.610
    st2[origin + 11050 : origin + 13000, 61] = 0.0
    st2.tofile(d_slip / "states.bin")
    s_slip = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_slip),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False},
        fork_tick=fork_tick,
        branch="ARM",
    )
    assert s_slip["unintended_slip_k"] == origin + 13000
    assert s_slip["reopen_cmd_k"] is None
    assert s_slip["active_recovery_chain_complete_42"] is False


def test_hold_ticks_component_wise_latch_and_actual_motion(tmp_path: Path) -> None:
    d_ok = _write_synth_run(tmp_path / "hold_ok", hold_rel=15000, qual_start_rel=99999)
    s_ok = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_ok),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False, "aborted": True},
        fork_tick=3000,
        branch="HOLD",
    )
    assert s_ok["hold_ticks"].target_q_exact_zero is True
    assert s_ok["hold_ticks"].target_dq_exact_zero is True
    # Actual physical arm sag & joint drift are reported separately from zero commanded velocity!
    assert s_ok["hold_42"]["actual_arm_q_max_drift_rad"] >= 0.049
    assert s_ok["hold_42"]["ee_drift_3d_max_mm"] >= 39.0
    assert s_ok["hold_44"]["status"] == "PASS"

    # Perturbing even ONE joint target angle in ticks.bin must fail target_q_exact_zero
    d_bad = _write_synth_run(
        tmp_path / "hold_bad", hold_rel=15000, qual_start_rel=99999, hold_ticks_q_perturb=1e-6
    )
    s_bad = score_r35a_episode_v2(
        extract_anonymous_physics_v2(d_bad),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": False, "aborted": True},
        fork_tick=3000,
        branch="HOLD",
    )
    assert s_bad["hold_ticks"].target_q_exact_zero is False
    assert s_bad["hold_ticks"].target_q_max_abs_err >= 9e-7
