"""Unit & single-variable boundary tests for R41-B Stage Q (EO-RC)."""

from __future__ import annotations

from research.r39 import overlap
from research.r41b import eo_rc, q_policy, q_runner
from research.r41b.policy import R41BPolicy


def _make_row(
    tick: int,
    tcp_z: float,
    obj_xyz: tuple[float, float, float],
    pad: float = 0.0,
) -> tuple[float, ...]:
    row = [0.0] * 52
    row[0] = float(tick)
    row[8], row[9], row[10] = 0.50, 1.05, tcp_z
    # Identity quaternion (xyzw = 0,0,0,1) -> wrist capsule clear above Table B
    row[11], row[12], row[13], row[14] = 0.0, 0.0, 0.0, 1.0
    row[30], row[31], row[32] = obj_xyz
    row[36] = pad
    row[37] = 4.0
    return tuple(row)


def _make_history(
    t_end: int,
    tcp_z: float,
    obj_xyz_list: list[tuple[float, float, float]],
    pad: float = 0.0,
):
    hist = []
    for idx, k in enumerate(range(t_end - 5, t_end + 1)):
        obj = obj_xyz_list[idx]
        hist.append((k, k - 3, _make_row(k, tcp_z, obj, pad=pad)))
    return hist


def test_eo_rc_rescues_c51_c20_c13_boundary_vectors():
    # Mimics C51 / C20 / C34 / F01: tcp_z=590mm, rise=58mm, dist=76mm (<80 legacy!)
    t = 3121
    active = (2994, 0.532)
    hist = _make_history(t, 0.590, [(0.50, 1.05, 0.514)] * 6)  # 76 mm vertical dist
    leg = overlap.clearance(hist, active, t)
    arm = eo_rc.clearance_arm_recovery(hist, active, t)
    assert leg["clear"] is False
    assert arm["clear"] is True
    assert arm["min_tcp_z_mm"] >= eo_rc.ARM_REC_MIN_TCP_Z_MM
    assert arm["min_rise_mm"] >= eo_rc.ARM_REC_MIN_RISE_MM
    assert arm["wrist_mm"] >= eo_rc.ARM_REC_MIN_WRIST_MM
    assert arm["median_distance_mm"] >= eo_rc.ARM_REC_MEDIAN_DIST_MM


def test_eo_rc_resists_single_noisy_vision_frame_like_c22():
    # 5 frames at 82 mm + 1 noisy frame at 75 mm -> legacy min<80 vetoes, EO-RC passes!
    t = 3163
    active = (3036, 0.540)
    objs = [(0.50, 1.05, 0.508)] * 5 + [(0.50, 1.05, 0.515)]
    hist = _make_history(t, 0.590, objs)
    assert overlap.clearance(hist, active, t)["clear"] is False
    assert eo_rc.clearance_arm_recovery(hist, active, t)["clear"] is True


def test_eo_rc_rejects_unsafe_low_z_low_rise_pad_or_close_dist():
    t = 3100
    active = (2990, 0.530)
    # 1. Too low TCP Z (570 mm < 575 mm)
    h_low_z = _make_history(t, 0.570, [(0.50, 1.05, 0.505)] * 6)
    assert eo_rc.clearance_arm_recovery(h_low_z, active, t)["clear"] is False
    # 2. Insufficient rise (25 mm < 30 mm)
    h_low_rise = _make_history(t, 0.580, [(0.50, 1.05, 0.510)] * 6)
    assert eo_rc.clearance_arm_recovery(h_low_rise, (2990, 0.555), t)["clear"] is False
    # 3. Pad contact active
    h_pad = _make_history(t, 0.590, [(0.50, 1.05, 0.520)] * 6, pad=1.0)
    assert eo_rc.clearance_arm_recovery(h_pad, active, t)["clear"] is False
    # 4. Median distance too close (55 mm < 60 mm)
    h_close = _make_history(t, 0.580, [(0.50, 1.05, 0.525)] * 6)
    assert eo_rc.clearance_arm_recovery(h_close, active, t)["clear"] is False
    # 5. Single outlier below 50 mm hard floor
    h_floor = _make_history(t, 0.580, [(0.50, 1.05, 0.510)] * 5 + [(0.50, 1.05, 0.535)])
    assert eo_rc.clearance_arm_recovery(h_floor, active, t)["clear"] is False


def test_q_expansion_and_isolation():
    cells = q_runner.expand_q()
    assert len(cells) == 16
    assert all(c["campaign"] == "r41b-agy-v1" for c in cells)
    assert all(c["stage"] == "Q" for c in cells)
    assert sorted({c["arm"] for c in cells}) == ["Q", "V"]
    assert sorted({c["template"] for c in cells}) == ["F2", "SL"]
    assert q_runner.q_target().name == "r41b-q-v3-Q"
    assert q_runner.q_stop_marker().name == "r41b-q-v3-STOP.json"
    # Verify Q selector returns exact R41BPolicy for V and R41BQPolicy for Q
    assert issubclass(q_policy.R41BQPolicy, R41BPolicy)


def test_q_policy_binding_method_matches_arm():
    from research.r41b import design

    cells = q_runner.expand_q()
    for arm in ("Q", "V"):
        cell = next(c for c in cells if c["arm"] == arm)
        req = design.request_for(cell)
        pol = q_policy.select(req, arm)
        ident = pol.identity()
        assert ident["effect"]["method"] == arm
        assert ident["task_id"] == req.task_id
