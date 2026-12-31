"""CPU-only onset/offset and truncation counterexamples from the G0 review."""

import numpy as np
import pytest

from research.r36b import allocation
from research.r36b.g1.contact import contact_rows, disturbance_rows


def _states(n=1000):
    s = np.zeros((n, 64))
    s[:, 0] = np.arange(n)
    s[:, 1] = s[:, 0] * 0.002
    return s


def _release(s, *, close=800):
    jaw = [(40, 0.0), (100, 0.044)]
    if close is not None:
        jaw.append((close, 0.0))
    s[100:150, 59] = 3
    s[100:120, 61] = 4
    s[100, 50] = 0.9
    s[560:624, 7] = 1
    script = allocation._templates()["F2"]
    ev = [dict(event="grip", step=k, tick=(k - 5) // 5, grip=w) for k, w in jaw]
    marker = [dict(event="origin", step=5)]
    (old,) = allocation.disturbance_rows(s, ev, marker, script, 5)
    rows = disturbance_rows(s, ev, marker, script, 5)
    new = contact_rows(s, jaw, 5, rows)
    return old, new["disturbances"][0], new["releases"][0]


@pytest.mark.parametrize("onset", [800, 810])
def test_new_grasp_never_counts_as_passive(onset):
    s = _states()
    s[onset:900, 59] = 3
    s[onset:830, 61] = 4
    s[830:850, 51] = 0.590
    old, row, r = _release(s)
    assert old["release_repad_step"] == old["force_repad_step"] == onset
    assert row["force_repad_step"] is row["release_repad_step"] is None
    assert row["force_retouch_step"] is row["release_retouch_step"] is None
    assert r["passive_end_exclusive"] == r["next_close_step"] == 800
    assert r["after_close_first_pad"] == onset
    assert r["subsequent_lift_runs"] == [[830, 850]]
    assert r["subsequent_lift_ms"] == 40


def test_continuity_is_not_rise_and_edges_are_half_open():
    s = _states()
    s[500:570, 59] = 1
    s[610:634, 59] = 3
    s[799:802, 59] = 1
    s[560:580, 61] = 4
    s[624:650, 61] = 4
    _, row, r = _release(s)
    assert r["pad"]["loss_step"] == 150
    assert r["pad"]["runs"][-1] == [799, 800]
    assert row["release_repad_step"] == 500 and row["force_repad_step"] == 610
    assert row["force_retouch_step"] == 560  # exactly the first active row
    assert row["exposure"]["pad"] == dict(
        continuous_at_onset=True,
        before=dict(steps=110, rises=[500]),
        during=dict(steps=24, rises=[610]),
        after=dict(steps=11, rises=[799]),
    )
    assert row["exposure"]["table_b"]["after"] == dict(steps=26, rises=[624])


def test_before_force_reclose_and_absent_at_open():
    s = _states()
    s[610:620, 59] = 1
    _, row, r = _release(s, close=400)
    assert row["active_steps"] == 64 and row["exposure"] is None
    assert row["force_repad_step"] is None and r["after_close_first_pad"] == 610
    s[100:150, 59] = 0
    r = contact_rows(s, [(40, 0.0), (100, 0.044)], 5, [])["releases"][0]
    assert r["pad"]["rises"] == [610] and r["pad"]["return_step"] is None
    assert r["cut"] == "short_record"


def test_deadline_before_close_excludes_post_budget_and_drain():
    s = _states(21100)
    s[21005:21015, 59] = 1
    s[21005:21015, 61] = 4
    old, row, r = _release(s, close=21025)
    assert old["force_repad_step"] == 21005 and row["force_repad_step"] is None
    assert r["passive_end_exclusive"] == 21005 and r["cut"] == "deadline"
    assert r["next_close_step"] is None


def test_sl_unchanged_script_expected_209_active_and_two_wrenches():
    s = _states()
    s[30, 59] = 3
    s[30, 51] = 0.60
    s[31:240, 7] = 4
    s[240:275, 7] = 1
    s[400, 50] = 0.9
    s[860:920, 7] = 1
    events = [
        dict(event="grip", step=20, tick=3, grip=0.0),
        dict(event="walk", step=30, tick=5),
        dict(event="grip", step=400, tick=79, grip=0.044),
    ]
    markers = [dict(event="origin", step=5), dict(event="walk_start", step=30)]
    lines = allocation._templates()["SL"]
    slip, carry, release = disturbance_rows(s, events, markers, lines, 5)
    assert slip["configured_steps"] == 210
    assert slip["expected_steps"] == slip["active_steps"] == 209
    assert slip["first_step"] == 31 and slip["end_exclusive"] == 240
    assert slip["impulse_xyz_ns"] is None
    assert carry["impulse_xyz_ns"] == pytest.approx([0, -0.042, 0])
    assert release["impulse_xyz_ns"] == pytest.approx([0, -0.186, 0])
    assert release["anchor_step"] == 400 and release["first_step"] == 860
    partial = disturbance_rows(s[:200], events[:2], markers, lines, 5)
    assert [r["status"] for r in partial] == ["partial", "outside_record", "not_triggered"]
    assert partial[0]["active_steps"] == 169
    assert partial[2]["impulse_xyz_ns"] == [0, 0, 0]
    s[30, 7] = 4
    with pytest.raises(ValueError, match="mismatch at 30"):
        disturbance_rows(s, events, markers, lines, 5)
