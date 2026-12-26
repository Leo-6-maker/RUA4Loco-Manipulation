"""Negative controls for the historical scorer. Synthetic records, no simulation."""

import json
from pathlib import Path
from runpy import run_path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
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


def test_historical_label_overrides_physics(tmp_path):
    records(tmp_path)
    assert legacy(tmp_path) is True
    assert legacy(tmp_path, expect_refusal=True) is False
