from pathlib import Path

from rua.backends.mujoco_smoke import check


def test_box_actually_falls_and_settles():
    result = check(Path("assets/mujoco/drop.xml"), steps=2000)
    assert 0.49 < result["early_z_m"] < 0.51
    assert 0.048 < result["rest_z_m"] < 0.052
    assert result["contacts"] >= 1
    assert result["final_speed_norm"] < 0.001
    assert result["steps_per_second"] > 0
