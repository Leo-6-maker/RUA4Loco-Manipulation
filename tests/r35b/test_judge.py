"""Negative controls for the historical scorer. Synthetic records, no simulation."""

import hashlib
import json
import struct
from pathlib import Path
from runpy import run_path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
judge = run_path(str(ROOT / "research/r35b/judge.py"))
score, compare = judge["score"], judge["compare"]
GOAL = (0.425, 0.900)
ORIGIN = 10
CUTOFF = ORIGIN + 21000


def records(path, frames=CUTOFF + 300):
    """Aligned 500 Hz states and 200 Hz drives with a held, lifted, then placed cube."""
    path.mkdir(exist_ok=True)
    states = np.zeros((frames, 64), dtype="<f8")
    states[:, 0] = np.arange(frames)
    states[:, 1] = states[:, 0] * 0.002
    states[:, 2] = 2
    states[:, 4] = 15
    states[:, 10:12] = 0.3, 1
    states[:, 45:47] = 0.044
    states[:, 49:52] = *GOAL, 0.522
    states[:, 52] = 1
    states[:, 61] = 4
    states[ORIGIN : ORIGIN + 120, [51, 59, 61]] = 0.580, 3, 0
    drives = np.arange(frames * 2 // 5 + 1)
    steps = drives * 5 // 2
    valid = steps < frames
    ticks = np.zeros((valid.sum(), 24), dtype="<f8")
    ticks[:, 0] = steps[valid]
    ticks[:, 1] = drives[valid]
    ticks[:, 2] = ticks[:, 1] + 1
    ticks[:, 3] = 1_000_000
    states[:, 3] = np.searchsorted(ticks[:, 0], states[:, 0], side="right")
    ticks.tofile(path / "ticks.bin")
    states.tofile(path / "states.bin")
    (path / "events.csv").write_text(
        "tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip\n"
    )
    (path / "markers.csv").write_text(
        f"step,cycle,event\n{ORIGIN},4,origin\nEND,{len(ticks)},simulation_end\n"
    )
    return states


def legacy(path, expect_refusal=False):
    scenario = dict(
        id="cpu",
        arm="H1",
        family="synthetic",
        expect_refusal=expect_refusal,
        public_task={"slot_b_xy": GOAL},
    )
    (path / "scenario.json").write_text(json.dumps(scenario))
    (path / "agent_report.json").write_text("{}")
    evaluate = run_path(str(ROOT / "research/r34/evaluator34.py"))["evaluate_r34_episode"]
    return evaluate(path)["physical_success"]


def test_historical_terminal_window_can_accept_late_stability(tmp_path):
    a = records(tmp_path)
    a[CUTOFF - 1, 56] = 0.015
    a.tofile(tmp_path / "states.bin")
    assert legacy(tmp_path) is True
    assert score(tmp_path, GOAL)["at42"] is False


def test_historical_label_overrides_physics(tmp_path):
    records(tmp_path)
    assert legacy(tmp_path) is True
    assert legacy(tmp_path, expect_refusal=True) is False
    assert score(tmp_path, GOAL)["at42"] is True


def test_goal_bound_label_blind_and_half_open_at_42(tmp_path):
    states = records(tmp_path)
    states[CUTOFF - 101, 56] = 0.021
    states[CUTOFF:, 56] = 0.021
    states[CUTOFF:, 8] = 1
    states.tofile(tmp_path / "states.bin")
    (tmp_path / "scenario.json").write_text("poisoned")
    (tmp_path / "agent_report.json").write_text("poisoned")
    result = score(tmp_path, GOAL)
    assert result["at42"] is True
    assert result["goal_sha256"] == hashlib.sha256(struct.pack("<2d", *GOAL)).hexdigest()
    assert result["task_path_m"] == 0
    assert result["max_speed_mm_s"] == 0
    assert result["dual_lift_step"] == ORIGIN
    assert result["control_ok"] is True

    states[CUTOFF - 100, 61] = 1
    states.tofile(tmp_path / "states.bin")
    assert score(tmp_path, GOAL)["at42"] is False


def test_guard_even_after_placement_and_missing_end(tmp_path):
    records(tmp_path, CUTOFF + 1)
    markers = tmp_path / "markers.csv"
    header, end = markers.read_text().split("END,")
    markers.write_text(header)
    assert score(tmp_path, GOAL)["at42"] is None
    markers.write_text(header + f"{CUTOFF + 1},8405,SAFETY_STOP:overdue_solve\nEND," + end)
    result = score(tmp_path, GOAL)
    assert result["at42"] is False
    assert result["physical_window_42"] is True
    assert result["safety_stop"] is True
    assert result["terminal_reason"] == "SAFETY_STOP:overdue_solve"


def test_early_safety_and_incomplete_trace(tmp_path):
    states = records(tmp_path, 20)
    assert score(tmp_path, GOAL)["at42"] is None
    states[18, 4] = 14
    states.tofile(tmp_path / "states.bin")
    assert score(tmp_path, GOAL)["unsafe_step"] == 18
    (tmp_path / "markers.csv").write_text("step,cycle,event\n5,2,SAFETY_STOP:table_collision\n")
    verdict = score(tmp_path, GOAL)
    assert verdict["safety_stop"] and verdict["origin_step"] is None
    assert verdict["at42"] is None


def test_bad_data_not_coerced_to_delivery(tmp_path):
    states = records(tmp_path, 20)
    f = tmp_path / "states.bin"
    f.write_bytes(f.read_bytes()[:-1])
    with pytest.raises(ValueError, match="partial"):
        score(tmp_path, GOAL)
    states[11] = states[12]
    states.tofile(f)
    with pytest.raises(ValueError, match="sample"):
        score(tmp_path, GOAL)
    states[11, 61] = float("nan")
    states.tofile(f)
    with pytest.raises(ValueError, match="nonfinite"):
        score(tmp_path, GOAL)


def append_event(directory, event, k, identity=1, epoch=1, mono=123, duration=0, grip=0):
    with (directory / "events.csv").open("a") as f:
        f.write(
            f"{(k - ORIGIN) // 5},{k},{k * 0.002},{mono},{event},{identity},{epoch},0,0,0,{duration},{grip}\n"
        )


def test_walk_actor_cancel_hold_and_settle(tmp_path):
    hold = 75
    states = records(tmp_path, hold + 120)
    states[11:hold, 7] = 8
    states[hold:, 2] = 3
    states[hold:, 3] = states[hold - 1, 3]
    states[hold:, 15] = np.arange(120) * 1e-5
    states[hold:, 61] = 2
    states.tofile(tmp_path / "states.bin")
    t = np.fromfile(tmp_path / "ticks.bin", dtype="<f8").reshape(-1, 24)
    t[t[:, 0] >= 20, 4] = 1
    t[t[:, 0] == 20, 5:9] = 0.04, 1, 0.04, 0.04
    t[t[:, 0] >= hold, 2:4] = states[hold - 1, 3], 0
    t.tofile(tmp_path / "ticks.bin")
    append_event(tmp_path, "walk", 10, duration=0.21)
    append_event(tmp_path, "cancel", 20, 2, 2)
    append_event(tmp_path, "release", hold, 3, 3)
    (tmp_path / "markers.csv").write_text(
        "step,cycle,event\n10,4,origin\n10,4,walk_start\n20,8,cancel_walk\n20,8,cancel\n"
        f"75,30,HOLD\nEND,{len(t)},simulation_end\n"
    )
    result = score(tmp_path, GOAL)
    assert result["control_ok"] and result["at42"] is None
    assert result["hold_frames"] == 120
    assert result["hold_span_s"] == pytest.approx(0.238)
    assert result["hold_drift_mm"] == pytest.approx(1.19)
    assert result["hold_end_mm_s"] == pytest.approx(5)
    assert result["hold_feet"] and result["hold_floor"]
    assert result["pre_hold_settled_steps"] == 55 and result["settled_step"] == hold
    walk, cancel, release = result["applications"]
    assert walk["evidence"] == "active_actor_at_supersession" and walk["level"] == "inferred"
    assert walk["apply_delay_ms"] == 20
    assert cancel["level"] == release["level"] == "drive"
    assert cancel["apply_step"] == 20 and release["apply_step"] == hold

    states[21, 8] = 0.001
    states[20, 39] = 0.001
    states.tofile(tmp_path / "states.bin")
    result = score(tmp_path, GOAL)
    assert result["settled_step"] is None and result["pre_hold_settled_steps"] == 52
    assert not result["control_ok"]
    assert result["applications"][1]["apply_step"] is None


def test_receipt_and_jaw_inference_are_distinct(tmp_path):
    states = records(tmp_path, 21)
    append_event(tmp_path, "submit", 10, 1, duration=1)
    append_event(tmp_path, "wrong_generation", 10, 2)
    append_event(tmp_path, "grip", 15, 3, grip=0.044)
    append_event(tmp_path, "grip", 15, 4, grip=0.044)
    append_event(tmp_path, "grip", 20, 5, grip=0.0)
    states[20, 7] = 4
    states.tofile(tmp_path / "states.bin")
    result = score(tmp_path, GOAL)
    apps = result["applications"]
    assert [a["level"] for a in apps] == ["unknown", "rejected", "unknown", "inferred", "unknown"]
    assert apps[0]["accepted"] and apps[0]["drive_step"] == ORIGIN
    assert not apps[1]["accepted"]
    assert apps[2]["evidence"] == "same_drain_overlap"
    assert apps[3]["evidence"] == "jaw_pd_consistent"
    assert apps[4]["evidence"] == "slip_override"
    assert result["control_ok"]


def test_sync_parity_includes_signed_zero_and_ignores_wall(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    records(a, 22)
    states = records(b, 22)
    append_event(a, "walk", 10, duration=0.32)
    append_event(b, "walk", 10, mono=456, duration=0.32)
    states[8, 10] = 0.6
    states[10, 63] = 0.4
    states.tofile(b / "states.bin")
    t = np.fromfile(b / "ticks.bin", dtype="<f8").reshape(-1, 24)
    t[4, 3] += 101
    t.tofile(b / "ticks.bin")
    result = compare(a, b)
    assert result["equal"] and result["wall_drive_max_delta_ns"] == 101
    assert result["wall_solve_max_delta_ms"] == 0.4
    states[12, 8] = -0.0
    states[13, 9] = 0.3
    states.tofile(b / "states.bin")
    t[4, 12] = 0.1
    t.tofile(b / "ticks.bin")
    append_event(b, "grip", 20, identity=2)
    result = compare(a, b)
    assert not result["equal"] and result["first_step"] == 12 and result["first_col"] == 8
    assert result["max_abs"] == 0.3 and result["propagation"] == {"8": 12, "9": 13}
    assert result["first_tick_step"] == 10 and result["first_tick_col"] == 12
    assert result["first_event_step"] == 20 and result["first_event_index"] == 1
