"""Negative controls use generated arrays only. No plant or physical launch."""

import json
import math

import numpy as np
import pytest

from research.r35b.b4 import contact as c


def test_precontact_and_real_shrink_are_not_receiver_timestamps():
    s = np.zeros((16, 64))
    s[:8, 45:47] = 0.044
    s[3, 59] = 1
    s[5:9, 59] = s[10:15, 59] = 3
    s[4:6, 61] = 1
    s[4:6, 51] = 0.6
    s[8, 51] = 0.58
    d = c.contact_steps(s, 2, 14, 7)
    assert d["preclose_contact"] and d["first_single_step"] == 3 and d["dual_step"] == 5
    assert d["shrink_step"] == 9  # first qpos decrease is stored post-step in row 8
    assert d["first_lift_step"] == 8 and d["simultaneous_lift_ms"] == 2
    assert d["dual_runs"] == [[5, 9], [10, 14]]
    assert d["no_pads_after_dual_before_open_step"] == 9 and d["release_pad_loss_step"] == 15


def test_initial_grasp_cannot_substitute_for_regrasp():
    s = np.zeros((25, 64))
    s[:3, 59] = s[11:14, 59] = s[15:, 59] = 3
    s[:, 51] = 0.580
    s[11, 61] = 4
    s[14:16, 51] = 0.579
    expected = [[12, 14], [16, 20]]
    assert c.intervals(c.lift_mask(s), 10, 20) == expected
    s[10:, 59] = 2
    assert not c.intervals(c.lift_mask(s), 10, 20)


def test_missing_dual_retained_without_access_to_labels(tmp_path, monkeypatch):
    s = np.zeros((c.ORIGIN + 10, 64))
    s[:, 59] = 1
    s[:, 0] = np.arange(len(s))
    s[:, 1] = s[:, 0] * 0.002
    s.astype("<f8").tofile(tmp_path / "states.bin")
    (tmp_path / "events.csv").write_text("step,event,id,grip\n5752,grip,11,0\n")
    ctx = dict(
        drive=None,
        goal=np.zeros(3),
        endpoint=None,
        close_tick=0,
        proposal_busy=0,
        last_drive_id=None,
        last_drive_tick=None,
        desc_proposals=0,
        desc_drive=0,
        desc_rejected=0,
        desc_no_event=0,
        not_received=[],
        feed={},
        drives=np.zeros((1, 24)),
    )
    monkeypatch.setattr(c, "_arm_context", lambda *_: ctx)
    d = c.score_contact(tmp_path)
    assert d["outcome"] == "no_dual" and d["dual_error_mm"] is None and d["over_6mm"] is None
    assert d["shrink_step"] is None and d["at42"] is None


def test_observed_goal_and_capped_damped_endpoint_are_distinct():
    f = np.zeros(52)
    f[30:33] = [0.435, 0, 0.522]
    f[48] = 1
    assert np.allclose(c.grasp_goal(f), [0.435, 0, 0.531])
    f[49] = 1
    assert np.allclose(c.grasp_goal(f), [0.435, 0, 0.533])
    dx, dy, dz, dt = c.delta(f, c.grasp_goal(f))
    assert math.hypot(dx, dy, dz) == pytest.approx(0.14)
    assert dt == pytest.approx(0.14 / 0.11)


def test_unchanged_endpoint_cannot_hide_wrong_trajectory_or_drive():
    s = np.zeros((1, 64))
    d = np.zeros((1, 24))
    p = np.zeros(12)
    d[0, 6] = 51
    d[0, 8] = p[6] = 0.5
    d[0, 9] = p[3] = 0.01
    u = np.arange(51) / 50
    knots = np.zeros((51, 4))
    knots[:, 0] = 0.5 * u
    knots[:, 1] = 0.01 * u**3 * (10 - 15 * u + 6 * u**2)
    assert np.allclose(c._drive(s, d, knots, {0}, 0, p), [0.01, 0, 0])
    with pytest.raises(ValueError, match="unverified"):
        c._drive(s, d, knots, set(), 0, p)
    knots[30, 1] += 0.001
    with pytest.raises(ValueError, match="installed target"):
        c._drive(s, d, knots, {0}, 0, p)
    s[0, 39] = 0.2
    with pytest.raises(ValueError, match="unverified"):
        c._drive(s, d, knots, {0}, 0, p)


def test_reference_rotation_does_not_create_slip():
    s = np.zeros((3, 64))
    s[0, 49] = s[1, 50] = 0.010
    s[1, 18:27] = np.eye(3).ravel()
    s[2, 18:27] = [0, -1, 0, 1, 0, 0, 0, 0, 1]
    aligned, same = c.slip(s, 1, 3)
    assert aligned == 0 and same > 0


def test_claim_window_uses_prior_simultaneous_lift_and_strict_speed():
    end = c.ORIGIN + 120
    s = np.zeros((end + 1, 64))
    s[end - 100 : end, 61] = 4
    s[end - 100 : end, 49:51] = c.GOAL
    s[end - 101, 59] = 3
    s[end - 102, 51] = 0.58
    assert not c.window(s, end)["passed"]
    s[end - 101, 51] = 0.58
    assert c.window(s, end)["passed"]
    s[end - 1, 56] = 0.015
    assert not c.window(s, end)["passed"]
    assert c.window(s, end + 2) is None


def test_compact_evidence_recounts_primary_and_pre_lift_controls():
    assert c.digest(c.REPORT / "close_recount.csv") == c.CLOSE_SHA
    r = c.table(c.REPORT / "episodes.csv")
    p = c.table(c.REPORT / "prelift.csv")
    sample = c.table(c.REPORT / "samples.csv")
    assert len({x["run_id"] for x in r}) == len(r) == len(p) == 24
    exceptions = []
    for x, y in zip(r, p, strict=True):
        assert x["run_id"] == y["run_id"]
        (dual,) = [v for v in sample if v["run_id"] == x["run_id"] and v["event"] == "first_dual"]
        assert dual["step"] == x["dual_step"] and dual["pad"] == "3"
        e = math.dist(json.loads(x["goal_mm"]), json.loads(dual["tcp_mm"]))
        assert e == pytest.approx(float(x["dual_error_mm"]), abs=2e-9)
        assert str(e > 6) == x["over_6mm"]
        if e > 6:
            exceptions.append(x["run_id"])
        assert (int(y["unsupported_frames"]) > 2) == (x["close_interval_ms"] == "70")
        assert json.loads(x["at42"])["passed"] and json.loads(x["at_claim"])["passed"]
    assert exceptions == ["b3_xr_40_1_R0"]
    g = c.read_json(c.REPORT / "regrasp.json")
    assert len(g) == 3 and all(x["lift_runs"] == [[20537, 21521]] for x in g)


def test_same_interval_speed_uses_previous_velocity_and_encoder():
    j = c.ORIGIN + 1
    s = np.zeros((j + 1, 64))
    s[j, 15] = 0.002
    s[j - 1, 49] = 0.001
    s[j - 1, 56] = 0.5
    s[j, 56] = -1.0
    s[j - 2, 45:47] = 0.02
    s[j - 1, 45:47] = 0.018
    ctx = dict(feed={}, drives=np.zeros((1, 24)), goal=np.zeros(3), endpoint=None)
    d = c.snapshot(s, j, ctx)
    assert d["relative_speed_mm_s"] == 2000
    assert d["aligned_relative_speed_mm_s"] == 500
    assert d["aligned_qvel_fd_diff_mm_s"] == 0
    assert d["aligned_aperture_mm"] == pytest.approx(41.048)
    assert d["aperture_mm"] == pytest.approx(37.048)
    samples = c.table(c.REPORT / "samples.csv")
    assert max(float(x["aligned_qvel_fd_diff_mm_s"]) for x in samples) < 4e-11
    v = [float(x["aligned_relative_speed_mm_s"]) for x in samples if x["event"] == "first_dual"]
    assert min(v) == pytest.approx(127.0034)
    assert max(v) == pytest.approx(153.6817)
