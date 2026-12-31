"""Frozen G0 expansion and compact synthetic pre-drain timing examples."""

import csv
import io
import json
from collections import Counter

import pytest

from research.r36b import allocation as a


def test_locked_arms_and_inputs():
    cells = a.allocations()
    blocks = list(csv.DictReader(io.StringIO((a.INPUTS / "PILOT32.csv").read_text())))
    assert len(cells) == 160 == len({x["run_id"] for x in cells})
    assert [c["order"] for c in cells] == list(range(1, 161))
    assert all(c["physical_authorized"] == 0 for c in cells)
    assert Counter(c["arm"] for c in cells) == dict.fromkeys(("S", "00", "10", "01", "11"), 32)
    for i, b in enumerate(blocks):
        rows = cells[5 * i : 5 * i + 5]
        assert [x["arm"] for x in rows] == [b[f"arm_{p}"] for p in range(1, 6)]
        assert all(x["block_id"] == b["block_id"] for x in rows)
        assert rows[0]["origin_step"] == 5750 + int(b["shift"]) * 5 // 2
        assert rows[0]["relative_rl_phase"] == (int(b["phase"]) - int(b["shift"])) % 4
        for key in (
            "script_sha256",
            "phase",
            "shift",
            "vision_seed",
            "delay_ms",
            "template",
            "origin_step",
        ):
            assert len({x[key] for x in rows}) == 1
    assert json.loads((a.INPUTS / "allocation.json").read_text()) == a.projection()


def test_design_drift_stops(tmp_path, monkeypatch):
    for name in ("PILOT32.csv", "T1_S2_MATRIX.json"):
        (tmp_path / name).write_bytes((a.INPUTS / name).read_bytes())
    monkeypatch.setattr(a, "INPUTS", tmp_path)
    pilot = tmp_path / "PILOT32.csv"
    pilot.write_bytes(pilot.read_bytes().replace(b",01,S", b",1,S", 1))
    with pytest.raises(ValueError, match="PILOT32"):
        a.allocations()


def test_clock_and_goal_schedule():
    assert a.active_goal("F4", 1059) == (0.425, 1.18)
    assert a.active_goal("F4", 1060) == (0.425, 0.74)
    assert a.goal_version("F4", 1061) == 2
    assert a.active_goal("SL", 4200) == (0.425, 1.12)
    for template in ("F1", "F2", "F3", "F6"):
        assert a.active_goal(template, 1060) == (0.425, 0.9)
        assert a.goal_version(template, 4200) == 1
    with pytest.raises(ValueError):
        a.active_goal("F4", -1)


def sample(n=600):
    states = [[0.0] * 64 for _ in range(n)]
    for i, r in enumerate(states):
        r[0] = i
        r[1] = i * 0.002
        r[11] = 1.0
    return states, [dict(step="5", event="origin")]


def event(t, name, grip=0.044):
    return dict(step=5 + t * 5, tick=t, event=name, grip=grip)


def test_slip_zero_offset_has_209_active_steps():
    lines = a._templates()["SL"]
    states, markers = sample()
    markers.append(dict(step=10, event="walk_start"))
    states[10][59] = 3
    states[10][51] = 0.61
    for k in range(11, 220):
        states[k][7] = 12.0
    for k in range(220, 255):
        states[k][7] = 9.0
    e = [event(1, "walk")]
    slip, force, release = a.disturbance_rows(states, e, markers, lines, 5)
    assert (
        slip["anchor_step"],
        slip["first_step"],
        slip["end_exclusive"],
        slip["active_steps"],
    ) == (10, 11, 220, 209)
    assert force["observed_offset"] == 210
    assert force["impulse_xyz_ns"][1] == pytest.approx(-0.042)
    assert release["status"] == "not_triggered"
    assert release["impulse_xyz_ns"] == [0.0, 0.0, 0.0]
    states[10][7] = 4.0
    with pytest.raises(ValueError, match="bit mismatch at 10"):
        a.disturbance_rows(states, e, markers, lines, 5)


def test_release_anchor_is_first_qualifying_receive_and_keeps_incomplete_force():
    states, markers = sample(500)
    e = [
        event(0, "grip"),
        event(1, "grip", 0.0),
        event(3, "grip"),
        event(4, "grip", 0.0),
        event(5, "grip"),
    ]
    states[20][50] = 0.9
    states[30][50] = 0.92
    for k in range(480, 500):
        states[k][7] = 1
    states[484][61] = 4
    states[490][59] = 1
    (force,) = a.disturbance_rows(states, e, markers, a._templates()["F2"], 5)
    assert force["anchor_step"] == 20 and force["first_step"] == 480
    assert force["status"] == "partial" and force["active_steps"] == 20
    assert force["force_retouch_step"] == 484 and force["force_repad_step"] == 490
    assert force["impulse_xyz_ns"][1] == pytest.approx(1.32 * 20 * 0.002)
    e[2]["tick"] = 2
    with pytest.raises(ValueError, match="event clock"):
        a.disturbance_rows(states, e, markers, a._templates()["F2"], 5)


def test_stop_b_uses_prior_sensor_site():
    states, markers = sample()
    markers.extend([dict(step="20", event="walk_end"), dict(step="37", event="cancel_walk")])
    states[20][9] = 0.6
    states[36][9] = 0.6
    for k in range(57, 167):
        states[k][7] = 1.0
    gust, release = a.disturbance_rows(states, [], markers, a._templates()["F3"], 5)
    assert gust["anchor_step"] == 37
    assert gust["impulse_xyz_ns"] == [0.0, -11.0, 0.0]
    assert release["status"] == "not_triggered"
