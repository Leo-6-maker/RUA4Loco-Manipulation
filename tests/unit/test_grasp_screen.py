import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path("scripts").resolve()))


def test_binding_regression():
    import numpy as np
    from grasp_screen import envelope
    from reach_backend import installed

    if not Path("../wbc_mujoco_minimal").is_dir():
        pytest.skip("requires local planner")
    ee = installed()
    m = np.array([0.0, 0.0, 0.304, 0.0, 0.0, 0.0, 1.0])
    r = m.copy()
    r[2] = 0.300
    old = envelope(ee, m, r)
    assert old["rewrite_mm"] == pytest.approx(4.0)
    new = envelope(ee, m, r, continuous=True)
    assert new["rewrite_mm"] == pytest.approx(0.0)
    assert new["continuous_mm"] == pytest.approx(6.0)
    r[2] = 0.27
    assert envelope(ee, m, r, continuous=True)["continuous_mm"] > 10


def test_both_directions_same_anchor():
    import numpy as np

    for initial in ([0.0, 0.0, 0.0], [0.001, 0.0, 0.0], [0.0, 0.0, -0.001]):
        feasible = all(np.linalg.norm(np.add(initial, [0, 0, d])) <= 0.010 for d in (0.01, -0.01))
        assert feasible == (not any(initial))
