import math
import runpy
from pathlib import Path

import pytest

H = runpy.run_path(str(Path(__file__).resolve().parents[2] / "research/r35b/b3/hold.py"))
PUBLIC = H["PUBLIC"]
ZERO = (0.0, 0.0, 0.0)
IDENTITY = H["rotation"]((1, 0, 0, 0))
START = (ZERO, IDENTITY, ZERO, IDENTITY, (1.0, 0.0, 0.0))


def test_same_tool_point_rotating_is_not_slip():
    y90 = H["rotation"]((math.sqrt(0.5), 0, math.sqrt(0.5), 0))
    end = (ZERO, IDENTITY, ZERO, y90, (0.0, 0.0, -1.0))
    pieces = H["components"](START, end)
    assert pieces["tcp_local_change_mm"] < 1e-9
    assert pieces["tool_turn_z_mm"] == pytest.approx(-1000)
    assert pieces["relative_z_mm"] == pytest.approx(0)


def test_slip_is_distinct_from_base_and_arm_motion():
    end = ((0, 0, 0.1), IDENTITY, (0, 0, -0.2), IDENTITY, (1, 0, -0.204))
    parts = H["components"](START, end)
    for key, expected in {
        "base_z_mm": 100,
        "arm_z_mm": -300,
        "relative_z_mm": -4,
        "cube_aligned_z_mm": -204,
    }.items():
        assert parts[key] == pytest.approx(expected)


def test_replay_population_pd_contacts_and_motion():
    assert H["verify"](PUBLIC) == dict(runs=3, states=360, drives=144, new_starts=0)
    rows = H["read"](PUBLIC / "hold.csv")
    for case in H["HOLD"]:
        result = H["summary"]([r for r in rows if r["run_id"] == case])
        assert result["unsupported_both_pads"] == result["four_feet"] == 120
        assert result["peak_latch_error_nm"] < 1e-8
        assert result["peak_stale_solver_error_nm"] > 4
        assert result["peak_relative_mm"] < 0.2
        assert result["last"]["vertical_speed_raw_mm_s"] < -15


@pytest.mark.parametrize("field", ["step", "tcp_z_mm", "arm_z_mm", "latch_error_nm"])
def test_bad_latch_or_missing_motion_cannot_pass(field):
    rows = H["read"](PUBLIC / "hold.csv")[:120]
    rows[0][field] = "2"
    with pytest.raises(ValueError):
        H["summary"](rows)


def test_incomplete_or_swapped_records(tmp_path):
    with pytest.raises(ValueError):
        H["summary"](H["read"](PUBLIC / "hold.csv")[1:120])
    (tmp_path / "hold.json").write_text("{}")
    with pytest.raises(ValueError):
        H["verify"](tmp_path)
