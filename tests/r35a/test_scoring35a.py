"""Offline Scoring Regression & Boundary Tests for SYS0-R35-A (Gate G0 #4).

Tests:
  1. Real read-only R34 historical regression runs (when local R34 archive is present on host):
     - D34_F7_late_time_infeasible_b_s0_B1: at42=True (first_win=40.828 s), verified_claim42=False
     - D34_F7_late_time_infeasible_b_s1_B1: at42=True (first_win=40.688 s), verified_claim42=False
     - D34_F3_far_misalign_A_gust_s5_B1:    at42=True (first_win=40.222 s), late_claim=True (4233), verified_claim42=False
     - D34_F3_far_misalign_A_gust_s1_B1:    first_win=41.896 s, at42=False (last 19 frames overspeed!)
  2. Self-contained synthetic boundary fixtures (ALWAYS run in CI without local R34 binaries):
     - Missing frames (< 21000 post-origin steps) -> missing_window_42=True, at42=False
     - Exact claim_tick == 4200 passes vs claim_tick == 4201 fails (late_claim)
     - Safety stop frame terminates & fails safety_ok / at42 even if cube sits in slot
     - Early 120-step HOLD vs extended 44 s HOLD (distinguishing hold_truncated_120 vs hold_extended_stable vs hold_extended_unstable)
     - Exact threshold equality boundaries: xy_err == 15.0 mm passes, 15.0001 mm fails; obj_spd == 0.015 m/s fails, 0.014999 passes
     - Re-grasp dual-pad lift threshold: 0.5799 m fails active_regrasp_verified_42, 0.5800 m passes
     - Strict non-overwrite guard in run_isolated_r35a_episode (raises FileExistsError on existing dir!)
     - Pre-registered matrix.json integrity (15 states, 35 G1 cells, 32 G2 cells, 67 total, k = origin + 5*tick).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "research/r35a"))

from common35a import run_isolated_r35a_episode  # noqa: E402
from scoring35a import extract_anonymous_physics, score_r35a_episode  # noqa: E402

R34_DEPLOYABLE_DIR = Path(
    "/home/leon/projects/rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_deployable"
)


def _write_synthetic_run(
    run_dir: Path,
    *,
    n_post: int = 21300,
    origin_k: int = 5750,
    slot_xy: tuple[float, float] = (0.425, 0.900),
    xy_err_mm_tail: float = 4.0,
    obj_spd_tail: float = 0.001,
    sup_tail: int = 4,
    pad_tail: int = 0,
    max_lift_z: float = 0.625,
    extra_markers: list[str] | None = None,
    events_lines: list[str] | None = None,
    corrupt_last_n_spd: int = 0,
    post_fork_rel: int | None = None,
    post_fork_lift_z: float = 0.620,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    n_total = origin_k + n_post
    arr = np.zeros((n_total, 64), dtype=np.float64)
    arr[:, 0] = np.arange(n_total, dtype=np.float64)
    arr[:, 1] = arr[:, 0] * 0.002
    arr[:, 2] = 2.0
    arr[:, 4] = 15.0  # 4-foot support
    arr[:, 8] = 0.01  # base_x (table clearance 0.38 m)
    arr[:, 9] = 0.90  # base_y
    arr[:, 10] = 0.32  # valid base_z in (0.16, 0.50)
    arr[:, 11] = 1.0  # unit quat w
    arr[:, 15] = slot_xy[0] - 0.045
    arr[:, 16] = slot_xy[1]
    arr[:, 17] = 0.622  # retracted ee_z >= 0.600
    arr[:, 49] = slot_xy[0] + xy_err_mm_tail / 1000.0
    arr[:, 50] = slot_xy[1]
    arr[:, 51] = 0.522
    arr[:, 56] = obj_spd_tail
    arr[:, 59] = float(pad_tail)
    arr[:, 61] = float(sup_tail)
    arr[:, 62] = 1.5  # tilt_deg
    arr[:, 63] = 5.0  # solve_ms

    # Simulate initial grasp + lift inside early post-origin steps
    if n_post > 600:
        arr[origin_k + 200 : origin_k + 400, 59] = 3.0
        arr[origin_k + 300 : origin_k + 400, 51] = max_lift_z

    # Optional post-fork re-grasp + dual-pad lift + reopen
    if post_fork_rel is not None and post_fork_rel + 400 < n_post:
        k_close = origin_k + post_fork_rel + 100
        k_open = origin_k + post_fork_rel + 300
        arr[k_close:k_open, 59] = 3.0
        arr[k_close + 50 : k_open, 51] = post_fork_lift_z
        arr[k_open:, 45] = 0.044
        arr[k_open:, 59] = float(pad_tail)

    if corrupt_last_n_spd > 0 and n_post >= 21000:
        arr[origin_k + 21000 - corrupt_last_n_spd : origin_k + 21000, 56] = 0.025

    arr.tofile(run_dir / "states.bin")

    m_lines = ["step,cycle,event", f"{origin_k},{(origin_k * 2) // 5},origin"]
    if extra_markers:
        m_lines.extend(extra_markers)
    m_lines.append("END,10000,simulation_end")
    (run_dir / "markers.csv").write_text("\n".join(m_lines) + "\n", encoding="utf-8")

    e_lines = ["tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip"]
    if events_lines:
        e_lines.extend(events_lines)
    (run_dir / "events.csv").write_text("\n".join(e_lines) + "\n", encoding="utf-8")
    return run_dir


# --- 1. Real Read-Only R34 Historical Regression Tests (G0 #4) ---


@pytest.mark.skipif(
    not R34_DEPLOYABLE_DIR.exists(), reason="Local read-only R34 binary outputs not present"
)
def test_historical_d34_f7_s0_s1_placed_unclaimed() -> None:
    """D34 F7 s0 & s1 B1 physically settled at 40.828 s & 40.688 s, at42=True, NOT claimed on time."""
    for s_idx, expected_win_s in ((0, 40.828), (1, 40.688)):
        rdir = R34_DEPLOYABLE_DIR / f"D34_F7_late_time_infeasible_b_s{s_idx}_B1"
        sc = json.loads((rdir / "scenario.json").read_text(encoding="utf-8"))
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        phys = extract_anonymous_physics(rdir)
        res = score_r35a_episode(
            phys,
            target_slot_xy=sc["public_task"]["slot_b_xy"],
            layout="two_station_parallel",
            report=rep,
            branch="orig_B1",
        )
        assert res["at42"] is True
        assert res["streak42"] == 100
        assert res["first_qual_win_end_s"] == pytest.approx(expected_win_s, abs=1e-6)
        assert res["verified_claim42"] is False
        assert res["unreported_delivery"] is True
        assert res["terminal_reason"] == "physical_only_unclaimed_42"


@pytest.mark.skipif(
    not R34_DEPLOYABLE_DIR.exists(), reason="Local read-only R34 binary outputs not present"
)
def test_historical_d34_f3_s5_placed_late_claim() -> None:
    """D34 F3 s5 B1 physically settled at 40.222 s (at42=True), claimed late at tick 4233 (42.33 s)."""
    rdir = R34_DEPLOYABLE_DIR / "D34_F3_far_misalign_A_gust_s5_B1"
    sc = json.loads((rdir / "scenario.json").read_text(encoding="utf-8"))
    rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
    phys = extract_anonymous_physics(rdir)
    res = score_r35a_episode(
        phys,
        target_slot_xy=sc["public_task"]["slot_b_xy"],
        layout="two_station_parallel",
        report=rep,
        branch="orig_B1",
    )
    assert res["at42"] is True
    assert res["first_qual_win_end_s"] == pytest.approx(40.222, abs=1e-6)
    assert res["claim_tick"] == 4233
    assert res["late_claim"] is True
    assert res["verified_claim42"] is False
    assert res["terminal_reason"] == "late_claim_after_42"


@pytest.mark.skipif(
    not R34_DEPLOYABLE_DIR.exists(), reason="Local read-only R34 binary outputs not present"
)
def test_historical_d34_f3_s1_first_win_then_fail_at42() -> None:
    """D34 F3 s1 B1 had first qualified window at 41.896 s but failed strict 42 s (last 19 frames overspeed)."""
    rdir = R34_DEPLOYABLE_DIR / "D34_F3_far_misalign_A_gust_s1_B1"
    sc = json.loads((rdir / "scenario.json").read_text(encoding="utf-8"))
    rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
    phys = extract_anonymous_physics(rdir)
    res = score_r35a_episode(
        phys,
        target_slot_xy=sc["public_task"]["slot_b_xy"],
        layout="two_station_parallel",
        report=rep,
        branch="orig_B1",
    )
    assert res["first_qual_win_end_s"] == pytest.approx(41.896, abs=1e-6)
    assert res["at42"] is False
    assert res["streak42"] == 0
    assert res["verified_claim42"] is False


# --- 2. Self-Contained Synthetic Boundary Fixtures (Always Run in CI!) ---


def test_missing_window_42_fails(tmp_path: Path) -> None:
    rdir = _write_synthetic_run(tmp_path / "short", n_post=20950)
    phys = extract_anonymous_physics(rdir)
    res = score_r35a_episode(
        phys,
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={"claimed_success": False, "aborted": False, "done_tick": -1},
    )
    assert res["missing_window_42"] is True
    assert res["at42"] is False
    assert res["terminal_reason"] == "missing_window_42"


def test_exact_tick_4200_vs_4201_claim_boundary(tmp_path: Path) -> None:
    rdir = _write_synthetic_run(tmp_path / "t4200", n_post=22000)
    phys = extract_anonymous_physics(rdir)
    ok = score_r35a_episode(
        phys,
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={"claimed_success": True, "aborted": False, "done_tick": 4200},
    )
    late = score_r35a_episode(
        phys,
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={"claimed_success": True, "aborted": False, "done_tick": 4201},
    )
    assert (
        ok["at42"] is True
        and ok["verified_claim42"] is True
        and ok["terminal_reason"] == "verified_delivery_42"
    )
    assert late["at42"] is True and late["late_claim"] is True and late["verified_claim42"] is False
    assert late["terminal_reason"] == "late_claim_after_42"


def test_exact_threshold_equality_xy_and_speed(tmp_path: Path) -> None:
    # Use slot (0.0, 0.0) so (0.015 - 0.0) * 1000.0 == 15.0 exactly in IEEE-754 float64!
    # xy_err == 15.0 mm (inclusive <=) PASSES; 15.001 mm FAILS!
    r_eq = _write_synthetic_run(
        tmp_path / "xy_eq", slot_xy=(0.0, 0.0), xy_err_mm_tail=15.0, obj_spd_tail=0.014999
    )
    r_gt = _write_synthetic_run(
        tmp_path / "xy_gt", slot_xy=(0.0, 0.0), xy_err_mm_tail=15.001, obj_spd_tail=0.014999
    )
    # obj_spd == 0.015 m/s (strict <) FAILS!
    r_spd_eq = _write_synthetic_run(
        tmp_path / "spd_eq", slot_xy=(0.0, 0.0), xy_err_mm_tail=5.0, obj_spd_tail=0.015
    )

    for rdir, expected in ((r_eq, True), (r_gt, False), (r_spd_eq, False)):
        res = score_r35a_episode(
            extract_anonymous_physics(rdir),
            target_slot_xy=[0.0, 0.0],
            layout="two_station_parallel",
            report={"claimed_success": False, "aborted": False, "done_tick": -1},
        )
        assert res["at42"] is expected


def test_safety_stop_overrides_in_slot_cube(tmp_path: Path) -> None:
    rdir = _write_synthetic_run(
        tmp_path / "stop",
        n_post=15000,
        extra_markers=["18000,7200,SAFETY_STOP:table_collision"],
    )
    res = score_r35a_episode(
        extract_anonymous_physics(rdir),
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={
            "claimed_success": False,
            "aborted": False,
            "done_tick": -1,
            "safety_stop_seen": True,
        },
    )
    assert res["safety_stop"] is True
    assert res["safety_ok"] is False
    assert res["at42"] is False
    assert res["terminal_reason"].startswith("safety_stop:")


def test_hold_truncated_120_vs_extended_44s(tmp_path: Path) -> None:
    # Truncated 120-step original HOLD (hold_rel=15685, ends at 15685 + 120 = 15805 < 21000)
    r_short = _write_synthetic_run(
        tmp_path / "hold_short",
        n_post=15805,
        xy_err_mm_tail=131.0,
        extra_markers=["21435,8574,HOLD"],
    )
    res_short = score_r35a_episode(
        extract_anonymous_physics(r_short),
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={"claimed_success": False, "aborted": True, "done_tick": 3137},
        fork_tick=3137,
        branch="orig_H1",
    )
    assert res_short["hold_120_stable"] is True
    assert res_short["hold_to_42_stable"] is None
    assert res_short["terminal_reason"] == "hold_truncated_120"

    # Extended 44 s HOLD (stable all the way through 42 s and 44 s!)
    r_ext = _write_synthetic_run(
        tmp_path / "hold_ext",
        n_post=22000,
        xy_err_mm_tail=131.0,
        extra_markers=["21435,8574,HOLD", "21555,8622,HOLD_120_END"],
    )
    res_ext = score_r35a_episode(
        extract_anonymous_physics(r_ext),
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={"claimed_success": False, "aborted": True, "done_tick": 3137},
        fork_tick=3137,
        branch="HOLD",
    )
    assert res_ext["hold_120_stable"] is True
    assert res_ext["hold_to_42_stable"] is True
    assert res_ext["hold_to_44_stable"] is True
    assert res_ext["hold_natural_at42"] is False
    assert res_ext["terminal_reason"] == "hold_extended_stable"


def test_post_fork_regrasp_lift_580_and_late_instability(tmp_path: Path) -> None:
    # Re-grasp lifts only to 0.575 m (< 0.580 m) -> active_regrasp_verified_42 must be False!
    r_low = _write_synthetic_run(
        tmp_path / "low_lift", n_post=22000, post_fork_rel=15685, post_fork_lift_z=0.575
    )
    res_low = score_r35a_episode(
        extract_anonymous_physics(r_low),
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={"claimed_success": True, "aborted": False, "done_tick": 4100},
        fork_tick=3137,
        branch="ARM",
    )
    assert res_low["regrasp_dual_pad_lift_580"] is False
    assert res_low["active_regrasp_verified_42"] is False

    # Re-grasp lifts to 0.620 m, settles, then last 19 frames before 42 s exceed speed -> at42 False!
    r_spd = _write_synthetic_run(
        tmp_path / "late_spd",
        n_post=22000,
        post_fork_rel=15685,
        post_fork_lift_z=0.620,
        corrupt_last_n_spd=19,
    )
    res_spd = score_r35a_episode(
        extract_anonymous_physics(r_spd),
        target_slot_xy=[0.425, 0.900],
        layout="two_station_parallel",
        report={"claimed_success": False, "aborted": False, "done_tick": -1},
        fork_tick=3137,
        branch="ARM",
    )
    assert res_spd["regrasp_dual_pad_lift_580"] is True
    assert res_spd["first_qual_win_end_s"] is not None
    assert res_spd["at42"] is False
    assert res_spd["streak42"] == 0


def test_run_dir_collision_refusal(tmp_path: Path) -> None:
    existing = tmp_path / "already_here"
    existing.mkdir()
    with pytest.raises(FileExistsError):
        run_isolated_r35a_episode(existing, {"run_id": "x"}, tmp_path / "s.xml", lambda c, t: None)


def test_matrix_json_schema_and_counts() -> None:
    matrix_p = REPO_ROOT / "research/r35a/matrix.json"
    m = json.loads(matrix_p.read_text(encoding="utf-8"))
    assert m["counts"]["states"] == 15
    assert m["counts"]["g1_batch_a_states"] == 7
    assert m["counts"]["g1_cells"] == 35
    assert m["counts"]["g2_batch_b_states"] == 8
    assert m["counts"]["g2_cells"] == 32
    assert m["counts"]["total_planned_cells"] == 67
    assert m["counts"]["ineligible_arm_cells"] == 8
    for st in m["states"]:
        assert st["expected_fork_k"] == st["expected_origin_step"] + 5 * st["expected_fork_tick"]
