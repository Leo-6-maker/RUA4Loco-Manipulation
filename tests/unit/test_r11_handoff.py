"""Numerical boundary checks. No ROS or live simulator."""

import numpy as np
import pytest


def test_one_sided_join(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r11_handoff import past

    with pytest.raises(ValueError):
        past([(5, "future")], 4)
    assert past([(1, 1), (2, 2), (4, 4)], 3) == (2, 2)


def test_fixed_mount_and_freshness(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r10_campaign import PLANNER, SRC
    from r10_pure import load
    from r11_handoff import replay

    if not SRC.exists() or not (PLANNER / "ee_trajectory.py").exists():
        pytest.skip("requires pinned local inputs")
    a = load()
    # A changing measured EE must not move the historical hold's origin.
    seq = [
        (
            i * 0.05 - (0.001 if i else 0.0),
            [0.0, 0.0, i * 0.00025, 0.0, 0.0, 0.0, 1.0],
            [i * 0.05 - (0.001 if i else 0.0), [0.0] * 12, 0],
        )
        for i in range(129)
    ]
    result = replay(a, np.eye(4), np.eye(4), seq)
    assert [r["atom"] for r in result if r["renew"]] == [*range(0, 128, 7), 128]
    assert result[127]["dim"] == 14 and result[128]["dim"] == 7
    assert result[128]["first_mm"] == pytest.approx(32.0)
    assert result[128]["jump_mm"] < 0.01 and result[128]["max_mm"] > 10.0
    assert all(r["installed_ack"] is None and r["dispatch"] == "NONE" for r in result)
    with pytest.raises(ValueError, match="stale source"):
        replay(a, np.eye(4), np.eye(4), seq[:3] + seq[4:])
