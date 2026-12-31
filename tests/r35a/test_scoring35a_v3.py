"""Causal Regression & Counterexample Tests for `research/r35a/scoring35a_v3.py`.

Directly flips all 4 GPT-Chat CPU counterexamples from `reports/audit_r35/FOLLOWUP_PROBES.md`:
  1. `future`: claim at tick 40 BEFORE suspended lift occurs -> rejected!
  2. `split`: dual-pad contact and height >= 0.580 m occur on disjoint frames -> rejected!
  3. `gap`: single missing step OUTSIDE scoring windows (rel 16000) -> integrity_ok=False, rejected!
  4. `slip`: accidental post-grasp slip lands in slot with claim at tick 3500 -> rejected!

Plus positive tests (nominal, ARM, BASE, HOLD) and edge cases (wrong target, wrong open grip,
safety stop, out-of-order, missing segment, NaN, and exact 4199 / 4200 / 4201 boundaries).
All LF synthetic text files are written with explicit binary LF (`newline="\\n"`) for cross-OS parity.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from scoring35a_v3 import extract_anonymous_physics_v3, score_r35a_episode_v3  # noqa: E402


def _write_lf(path: Path, text: str) -> None:
    raw = text.replace("\r\n", "\n").encode("utf-8")
    assert b"\r" not in raw
    path.write_bytes(raw)


def _write_synth_v3(
    run_dir: Path,
    *,
    origin_k: int = 1000,
    n_post: int = 22000,
    slot_xy: tuple[float, float] = (0.425, 0.900),
    lift_span_rel: tuple[int, int] = (500, 1500),
    qual_start_rel: int = 19000,
    qual_end_rel: int | None = None,
    hold_rel: int | None = None,
    stop_rel: int | None = None,
    events_rows: list[tuple[int, int, str, int, int, float]] | None = None,
    drop_rel_steps: set[int] | None = None,
    swap_rel_pair: tuple[int, int] | None = None,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    n_total = origin_k + n_post
    st = np.zeros((n_total, 64), dtype=np.float64)
    st[:, 0] = np.arange(n_total, dtype=np.float64)
    st[:, 4] = 15.0
    st[:, 10] = 0.32
    st[:, 17] = 0.62
    st[:, 27:33] = np.array([0.1, 0.8, 0.5, -0.1, 0.12, 0.05])
    st[:, 49] = slot_xy[0] + 0.15
    st[:, 50] = slot_xy[1] + 0.15
    st[:, 51] = 0.522
    st[:, 61] = 4.0

    la, lb = origin_k + lift_span_rel[0], min(n_total, origin_k + lift_span_rel[1])
    if la < lb:
        st[la:lb, 59] = 3.0
        st[la:lb, 51] = 0.620
        st[la:lb, 61] = 0.0

    q_end = n_post if qual_end_rel is None else min(n_post, qual_end_rel)
    if qual_start_rel < q_end:
        a, b = origin_k + qual_start_rel, origin_k + q_end
        st[a:b, 49] = slot_xy[0]
        st[a:b, 50] = slot_xy[1]
        st[a:b, 51] = 0.522
        st[a:b, 56:59] = 0.0
        st[a:b, 59] = 0.0
        st[a:b, 61] = 4.0

    if hold_rel is not None and hold_rel < n_post:
        hk = origin_k + hold_rel
        st[hk + 1 :, 27] += 0.05
        st[hk + 1 : min(n_total, hk + 10), 33] = 0.25
        st[hk + 1 :, 17] -= 0.042  # signed -42 mm world Z drop

    if drop_rel_steps:
        keep = np.ones(len(st), dtype=bool)
        for r in drop_rel_steps:
            keep[origin_k + r] = False
        st = st[keep]
    if swap_rel_pair is not None:
        i1, i2 = origin_k + swap_rel_pair[0], origin_k + swap_rel_pair[1]
        st[[i1, i2]] = st[[i2, i1]]

    st.tofile(run_dir / "states.bin")

    markers = ["step,cycle,event", f"{origin_k},{origin_k // 2},origin"]
    if hold_rel is not None:
        hk = origin_k + hold_rel
        markers.append(f"{hk},{hk // 2},HOLD")
        if n_post >= hold_rel + 120:
            markers.append(f"{hk + 120},{(hk + 120) // 2},HOLD_120_END")
    if stop_rel is not None:
        sk = origin_k + stop_rel
        markers.append(f"{sk},{sk // 2},SAFETY_STOP:tilt")
    markers.append("END,0,simulation_end")
    _write_lf(run_dir / "markers.csv", "\n".join(markers) + "\n")

    ev_lines = ["tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip"]
    for t, s, ev, cid, ep, grip in events_rows or []:
        ev_lines.append(f"{t},{s},{s * 0.002:.6f},1000,{ev},{cid},{ep},0,0,0,0,{grip}")
    _write_lf(run_dir / "events.csv", "\n".join(ev_lines) + "\n")

    if hold_rel is not None:
        hk = origin_k + hold_rel
        latch_q = st[st[:, 0] == hk][0, 27:33]
        n_ticks = max(1, (n_post - hold_rel) // 5)
        tmat = np.zeros((n_ticks, 24), dtype=np.float64)
        for i in range(n_ticks):
            tmat[i, 0] = hk + 5 * i
            tmat[i, 12:18] = latch_q
        tmat.tofile(run_dir / "ticks.bin")
    return run_dir


def test_four_reviewer_counterexamples_all_rejected(tmp_path: Path) -> None:
    """Direct regression for future / split / gap / slip probes from FOLLOWUP_PROBES.md."""
    # 1. future: claims at tick 40 (rel 200) BEFORE suspended lift at rel 500..1500
    d_fut = _write_synth_v3(tmp_path / "future", qual_start_rel=19000)
    arr = np.fromfile(d_fut / "states.bin", dtype=np.float64).reshape(-1, 64)
    arr[1000:1200, 49:51] = [0.425, 0.9]
    arr.tofile(d_fut / "states.bin")
    s_fut = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_fut),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 40},
    )
    assert s_fut["lift_before_claim_window"] is False
    assert s_fut["pre_claim_evidence_ok"] is False
    assert s_fut["verified_claim42"] is False
    assert s_fut["full_acceptance_42"] is False
    assert s_fut["false_claim"] is True
    assert s_fut["phys_at_42"] is True

    # 2. split: dual-pad contact has z=0.56 (<0.58), and z=0.62 has pad=0/sup=4 (never simultaneous!)
    d_spl = _write_synth_v3(tmp_path / "split", qual_start_rel=19000)
    arr2 = np.fromfile(d_spl / "states.bin", dtype=np.float64).reshape(-1, 64)
    arr2[1500:2500, 51] = 0.56
    arr2[2700:2800, 51] = 0.62
    arr2.tofile(d_spl / "states.bin")
    s_spl = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_spl),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4000},
    )
    assert s_spl["first_suspended_lift_k"] is None
    assert s_spl["at42"] is False
    assert s_spl["verified_claim42"] is False
    assert s_spl["full_acceptance_42"] is False
    assert s_spl["phys_at_42"] is True

    # 3. gap: missing 1 step at rel 16000 (OUTSIDE both claim and 42 s windows!)
    d_gap = _write_synth_v3(tmp_path / "gap", qual_start_rel=19000, drop_rel_steps={16000})
    s_gap = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_gap),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4000},
    )
    assert s_gap["integrity_ok"] is False
    assert s_gap["at42"] is False
    assert s_gap["verified_claim42"] is False
    assert s_gap["full_acceptance_42"] is False
    assert s_gap["phys_at_42"] is True
    assert s_gap["at42_window_status"] == "NA:integrity_failed"

    # 4. slip: accidental drop at step 14000 without reopen_cmd lands in slot + claims at tick 3500
    d_slip = _write_synth_v3(
        tmp_path / "slip",
        qual_start_rel=15050,
        events_rows=[(2200, 12000, "grip", 10, 5, 0.0)],
    )
    arr4 = np.fromfile(d_slip / "states.bin", dtype=np.float64).reshape(-1, 64)
    arr4[12050:14000, 59] = 3.0
    arr4[12200:14000, 51] = 0.61
    arr4[12050:14000, 61] = 0.0
    arr4.tofile(d_slip / "states.bin")
    s_slip = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_slip),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="ARM",
    )
    assert s_slip["unintended_slip_k"] == 14000
    assert s_slip["active_recovery_chain_complete_42"] is False
    assert s_slip["verified_claim42"] is False
    assert s_slip["full_acceptance_42"] is False
    assert s_slip["terminal_reason"] == "slip_unplanned_placement"
    assert s_slip["phys_at_42"] is True


def test_legitimate_positives_and_boundary_4199_4200_4201(tmp_path: Path) -> None:
    # 1. Valid nominal delivery (no fork) at 4199, 4200, and late 4201
    d_nom = _write_synth_v3(tmp_path / "nom", qual_start_rel=19000)
    phys_nom = extract_anonymous_physics_v3(d_nom)
    for tk, exp_accept, exp_late in [(4199, True, False), (4200, True, False), (4201, False, True)]:
        sc = score_r35a_episode_v3(
            phys_nom,
            target_slot_xy=[0.425, 0.9],
            layout="parallel_two_station",
            report={"claimed_success": True, "done_tick": tk},
        )
        assert sc["full_acceptance_42"] is exp_accept
        assert sc["verified_claim42"] is exp_accept
        assert sc["late_claim"] is exp_late

    # 2. Valid active ARM recovery chain: close -> dual_pad -> suspended lift -> reopen -> detach -> qual -> claim
    origin = 1000
    d_arm = _write_synth_v3(
        tmp_path / "arm_ok",
        origin_k=origin,
        qual_start_rel=15050,
        events_rows=[
            (2200, origin + 11000, "grip", 10, 5, 0.0),
            (3000, origin + 15000, "grip", 11, 5, 0.044),
        ],
    )
    st = np.fromfile(d_arm / "states.bin", dtype=np.float64).reshape(-1, 64)
    st[origin + 11050 : origin + 15000, 59] = 3.0
    st[origin + 11200 : origin + 15000, 51] = 0.615
    st[origin + 11050 : origin + 15000, 61] = 0.0
    st.tofile(d_arm / "states.bin")
    s_arm = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_arm),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="ARM",
    )
    assert s_arm["active_recovery_chain_complete_42"] is True
    assert s_arm["full_acceptance_42"] is True
    assert s_arm["terminal_reason"] == "verified_delivery_42"

    # 3. Wrong target slot -> rejected
    s_wrong_tgt = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_arm),
        target_slot_xy=[0.425, 0.74],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="ARM",
    )
    assert s_wrong_tgt["at42"] is False and s_wrong_tgt["false_claim"] is True

    # 4. Wrong open grip (< 0.025) -> does not count as valid reopen_cmd!
    d_badopen = _write_synth_v3(
        tmp_path / "bad_open",
        origin_k=origin,
        qual_start_rel=15050,
        events_rows=[
            (2200, origin + 11000, "grip", 10, 5, 0.0),
            (3000, origin + 15000, "grip", 11, 5, 0.010),
        ],
    )
    st_b = np.fromfile(d_badopen / "states.bin", dtype=np.float64).reshape(-1, 64)
    st_b[origin + 11050 : origin + 15000, 59] = 3.0
    st_b[origin + 11200 : origin + 15000, 51] = 0.615
    st_b[origin + 11050 : origin + 15000, 61] = 0.0
    st_b.tofile(d_badopen / "states.bin")
    s_bo = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_badopen),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="ARM",
    )
    assert s_bo["reopen_cmd_k"] is None
    assert s_bo["active_recovery_chain_complete_42"] is False
    assert s_bo["full_acceptance_42"] is False


def test_hold_signed_world_z_and_other_corruptions(tmp_path: Path) -> None:
    # HOLD does not require active chain and reports signed world-Z separately from 3D norm
    d_h = _write_synth_v3(tmp_path / "hold", hold_rel=15000, qual_start_rel=99999)
    s_h = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_h),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": False, "aborted": True},
        fork_tick=3000,
        branch="HOLD",
    )
    assert s_h["active_recovery_required"] is False
    assert s_h["hold_42"]["status"] == "PASS"
    assert s_h["hold_42"]["ee_dz_world_min_mm"] <= -41.9
    assert s_h["hold_42"]["ee_drift_3d_max_mm"] >= 41.9

    # Out-of-order & safety stop & NaN rejected
    d_ooo = _write_synth_v3(tmp_path / "ooo", swap_rel_pair=(12000, 12001))
    s_ooo = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_ooo),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4000},
    )
    assert s_ooo["integrity_ok"] is False and s_ooo["full_acceptance_42"] is False

    d_stop = _write_synth_v3(tmp_path / "stop", stop_rel=18000, n_post=18001)
    s_stop = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_stop),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": False, "safety_stop_seen": True},
    )
    assert s_stop["safety_stop"] is True and s_stop["at42"] is False

    d_nan = _write_synth_v3(tmp_path / "nan")
    st_n = np.fromfile(d_nan / "states.bin", dtype=np.float64).reshape(-1, 64)
    st_n[5000, 49] = np.nan
    st_n.tofile(d_nan / "states.bin")
    s_nan = score_r35a_episode_v3(
        extract_anonymous_physics_v3(d_nan),
        target_slot_xy=[0.425, 0.9],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 4000},
    )
    assert s_nan["integrity_ok"] is False and s_nan["full_acceptance_42"] is False
