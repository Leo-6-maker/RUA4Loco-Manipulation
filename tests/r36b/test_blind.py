"""R36 anonymous scoring. Generated arrays only, no simulator imports."""

import json
from pathlib import Path

import numpy as np
import pytest

from research.r36b import blind as b

GOALS = [(0, (0.425, 0.90))]
JAW = [(5, 0.0), (80, 0.044)]
ARM = [(30, -0.05), (100, 0.06)]


def body(n=340):
    s = np.zeros((n, 64))
    s[:, 0] = np.arange(n)
    s[:, 1] = s[:, 0] * b.DT
    s[:, 4] = 15
    s[:, 10] = 0.35
    s[:, 49:51] = GOALS[0][1]
    s[:, 51] = 0.52
    s[:, 61] = 4
    s[:11, 61] = 1
    s[9:84, 59] = 3
    s[84:86, 59] = 2
    s[11:60, 61] = 0
    s[20:44, 51] = 0.58
    s[83:, 45:47] = 0.044
    s[104:, 17] = 0.6
    s[90:94, 7] = 1
    s[90:93, 61] = 0
    return s


def trial(s, goals=GOALS, jaw=JAW, arm=ARM, stops=(), ended=True):
    return b._score(s, 0, goals, jaw, arm, stops, ended)


@pytest.fixture
def short(monkeypatch):
    monkeypatch.setattr(b, "LIMIT", 340)
    return body()


def test_ordered_first_grasp_and_detachment(short):
    r = trial(short)
    assert r["at42"] is True and r["primary_credit"] == 1
    assert r["attempts"][0]["lift_runs"] == [[20, 44]]
    assert r["dual_lift_step"] == 20 and r["first_window_end"] == 193
    assert r["recoveries"] == 0 and r["release_b_trigger_step"] == 80
    (release,) = r["releases"]
    assert [
        release[k]
        for k in [
            "last_down_arm_step",
            "open_step",
            "aperture_increase_step",
            "dual_loss_step",
            "pad_loss_step",
            "wrench_step",
            "b_return_step",
            "first_up_arm_step",
            "first_tcp_above_up_start",
        ]
    ] == [30, 80, 84, 84, 86, 90, 93, 100, 104]
    assert not b.at_tick(r, 38) and b.at_tick(r, 39)
    assert r == trial(short, jaw=JAW[:1] + [(45, 0.0)] + JAW[1:] + [(85, 0.044)])
    json.dumps(r, allow_nan=False)


def test_touch_after_open_is_not_a_second_grasp_or_a_placement(short):
    short[96:101, 59] = 1
    short[105:112, 59] = 3
    r = trial(short)
    assert r["recoveries"] == 0 and r["first_window_end"] == 212 and r["at42"]
    assert r["releases"][0]["recontact_step"] == 96
    assert r["releases"][0]["final_clear_step"] == 112
    assert r["releases"][0]["first_pad_under_or_after_wrench"] == 96
    short[240, 59] = 1
    assert not trial(short)["at42"]


def test_precontact_and_trigger_threshold(short):
    short[1:4, 59] = 1
    short[4:9, 59] = 3
    r = trial(short)
    (a,) = r["attempts"]
    assert a["preclose_pad_runs"] == [[1, 5]] and a["preclose_dual_runs"] == [[4, 5]]
    assert a["dual_step"] == 5 and a["unsupported_step"] == 11
    short[80, 50] = 0.45
    assert trial(short)["release_b_trigger_step"] is None
    short[80, 50] = 0.451
    assert trial(short)["release_b_trigger_step"] == 80
    # The event-relative force in plant34 uses the immediately preceding target.
    assert trial(short, jaw=[JAW[0], (50, 0.025), JAW[1]])["release_b_trigger_step"] is None


def test_no_splicing_of_lift_windows(short):
    short[20:44, 59] = 1
    short[25, 59] = 3
    short[25, 61] = 1
    r = trial(short)
    assert r["dual_lift_step"] is None and not r["at42"]
    short[25, 61] = 0
    assert trial(short)["at42"]
    short[53, 59] = 0
    r = trial(short)
    assert r["attempts"][0]["loss_before_open_step"] == 53 and not r["at42"]
    assert r["geometry_window_42"]  # retain weaker historical observation


def test_distinct_recovery_chain_required(short):
    extra = JAW + [(200, 0.0), (225, 0.044)]
    # A real first delivery, then attempted B regrasp but no new lift.
    short[207:230, 59] = 3
    r = trial(short, jaw=extra)
    assert b.at_tick(r, 39) and not b.at_tick(r, 41)
    assert r["geometry_window_42"] and not r["physical_window_42"]
    assert r["reason"] == "no_last_chain"
    assert r["last_valid_release_step"] == 80 and r["final_release_step"] == 225
    short[211:214, 51] = 0.585
    short[211:214, 61] = 0
    r = trial(short, jaw=extra)
    assert r["at42"] and r["final_release_step"] == 225
    assert r["recoveries"] == r["b_regrasp_closes"] == 1
    assert r["attempts"][1]["lift_step"] == 211
    assert not trial(short, jaw=extra[:-1])["at42"]
    assert not trial(short, jaw=extra[:1])["at42"]
    assert not trial(short, jaw=[])["at42"]


def test_exact_deadline_excludes_both_earlier_and_later_records():
    s = body(b.LIMIT + 300)
    s[b.LIMIT :, 59] = 3
    s[20899, 59] = 1
    r = trial(s)
    assert r["at42"] and b.at_tick(r, 4200)
    s[20900, 59] = 2
    s[b.LIMIT :, 59] = 0
    assert not trial(s)["at42"]
    with pytest.raises(ValueError, match="claim tick"):
        b.at_tick(r, 4201)


def test_f4_effective_target_only_and_source_version_bound():
    s = body(b.LIMIT)
    schedule = [(0, (0.425, 1.18)), (1060, (0.425, 0.740))]
    s[:5300, 50] = 1.18
    s[5300:, 50] = 0.740
    result = trial(s, goals=schedule)
    assert result["at42"] and result["goal_tick"] == 1060
    assert result["releases"][0]["goal_tick"] == 0
    assert b.at_tick(result, 1059) and not b.at_tick(result, 1060)
    assert not b.at_tick(result, 1079) and b.at_tick(result, 1080)
    assert not trial(s, goals=schedule[:1])["at42"]
    partial = trial(s[:4100], goals=schedule)
    assert partial["goal_tick"] == 0 and len(partial["goal_history"]) == 1
    assert partial["primary_credit"] == 0 and b.at_tick(partial, 1060) is None


@pytest.mark.parametrize(
    "goals",
    [
        [],
        [(1, (0.0, 0.0))],
        [(0, (0.0, float("nan")))],
        GOALS + GOALS,
        GOALS + [(4200, (1.0, 2.0))],
    ],
)
def test_no_unbound_goals(short, goals):
    with pytest.raises(ValueError):
        trial(short, goals=goals)


def test_geometry_boundary_speed_and_missing_window(short):
    short[:, 49] = 0.015
    goals = [(0, (0.0, 0.9))]
    assert trial(short, goals=goals)["at42"]
    short[252, 56] = 0.015
    assert not trial(short, goals=goals)["at42"]
    short[252, 56] = 0.014999
    short[252, 49] = 0.015001
    assert not trial(short, goals=goals)["at42"]
    for r in (trial(short[:-1]), trial(short, ended=False)):
        assert r["at42"] is None and not r["primary_credit"]


@pytest.mark.parametrize(
    "column,value", [(4, 14), (5, 1), (6, 1), (10, 0.16), (10, 0.5), (62, 28.1), (63, 100.1)]
)
def test_independent_safety(short, column, value):
    short[240, column] = value
    r = trial(short)
    assert r["physical_window_42"] and not r["at42"] and r["violation_step"] == 240
    assert b.at_tick(r, 39) and not b.at_tick(r, 55)


def test_locomotion_and_missing_stop_frame(short):
    short[3, 4] = 10
    short[3, 7] = 8
    assert trial(short)["at42"]
    r = trial(short[:-1], stops=[(339, "table_collision")])
    assert r["collision_step"] == 339 and r["at42"] is None and not r["primary_credit"]
    short[40, 61] = 2
    assert trial(short)["floor_step"] == 40


def test_load_raw_projection_ignores_other_channels(tmp_path, monkeypatch, short):
    origin = 5685
    full = np.vstack([np.zeros((origin, 64)), short])
    full[:, 0] = np.arange(len(full))
    full[:, 1] = full[:, 0] * b.DT
    full.astype("<f8").tofile(tmp_path / "states.bin")
    head = "step,cycle,event\n"
    originrow = f"{origin},2274,origin\n"
    end = "END,2410,simulation_end\n"
    (tmp_path / "markers.csv").write_text(head + originrow + end)
    header = "step,tick,sim_time,event,dz,grip,id\n"
    events = header + "".join(
        f"{k + origin},{k // 5},{(k + origin) * 0.002},grip,0,{w},{i}\n"
        for i, (k, w) in enumerate(JAW)
    )
    (tmp_path / "events.csv").write_text(events)
    (tmp_path / "result.json").write_text("forbidden")
    old = Path.open

    def reject(self, *args, **kwargs):
        assert self.name in b.FILES
        return old(self, *args, **kwargs)

    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "open", reject)
        r = b.score(tmp_path, GOALS)
    assert r["at42"] and r["first_window_end"] == origin + 193
    (tmp_path / "events.csv").write_text(events + "5790,21,11.58,busy,0,0,1000\n")
    assert r == b.score(tmp_path, GOALS)
    (tmp_path / "markers.csv").write_text(head + originrow + originrow + end)
    with pytest.raises(ValueError, match="origin"):
        b.score(tmp_path, GOALS)
    (tmp_path / "markers.csv").write_text(head + originrow + end)
    with (tmp_path / "states.bin").open("ab") as f:
        f.write(b"x")
    with pytest.raises(ValueError, match="partial"):
        b.score(tmp_path, GOALS)
