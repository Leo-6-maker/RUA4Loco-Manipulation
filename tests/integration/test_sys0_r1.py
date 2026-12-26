import numpy as np
import pytest

from rua.evaluation.handoff import onset, selected, tracking, validate_layout, window


def test_fixed_target_is_not_hold():
    t = np.arange(4)
    p = np.array([[0, 0, z] for z in (0.008, 0.046, 0.034, 0.032)])
    assert window(p, 0, t, 0, 2)["drift"] == pytest.approx(38)
    b = window(p, 0, t, 2, 4)
    assert b["first"] == 2 and b["drift"] == pytest.approx(2) and b["rms"] > 30


def test_delivery_without_following():
    assert tracking([1.0], [1.0], [0.0]) == (0, 1)


def test_wrong_policy():
    assert not selected(2, 3, 2.5, 1, 4, 2)
    assert not selected(2, 3, 4, 6, 7, 5)
    assert selected(2, 3, 4, 1, 5, 5)


def test_missing_force():
    with pytest.raises(ValueError):
        validate_layout(
            dict(nq=27, nv=26, nu=20, fields=dict(qpos=27, qvel=26, ctrl=20, sensors=72))
        )


def test_sustained():
    t = [0, 0.01, 0.024, 0.034, 0.044]
    assert onset(t, [3] * 5, 2, 0.02, 0.012) == 0.024
    assert onset(t, [3, 3, 3, np.nan, 3], 2, 0.02, 0.012) is None
