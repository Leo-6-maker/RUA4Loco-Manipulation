"""Stop reach contracts. No native entry, actuator or historical fixture required."""

import importlib
from pathlib import Path

import mujoco as mj
import numpy as np
import pytest


@pytest.fixture
def c(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "research/r30"))
    return importlib.import_module("clearance")


def test_domain_includes_interstep_charge_and_fold(c):
    q = np.zeros((2, 27))
    q[:, 2:4] = [0.314, 1]
    q[:, 7:] = (c.LOW + c.HIGH) / 2
    omega = np.zeros((2, 3))
    assert c.domain(q, omega)["outside"] == []
    omega[1, 0] = 51
    assert c.domain(q, omega)["outside"] == ["tilt"]
    q[1, 20:23] = [0.001, 0.2, 0.1]
    assert set(c.domain(q, omega)["outside"]) == {"tilt", "fold"}
    q[1, 2] = np.nan
    with pytest.raises(ValueError):
        c.domain(q, omega)


def test_joint_and_free_root_are_simultaneous(c):
    q = np.zeros((2, 27))
    q[:, 2:4] = [0.313, 1]
    q[:, 7:] = (c.LOW + c.HIGH) / 2
    q[1, 2] = 0.29
    q[0, 25] = -0.00036
    assert set(c.domain(q, np.zeros((2, 3)))["outside"]) == {"z", "joint_19"}


@pytest.mark.parametrize(
    ("q", "b", "answer"),
    [
        ([0, 0, 1], [0, 1, 0], 1),
        ([0, 3, 0], [0, 1, 0], 2),
        ([3, 0, 0], [1, 0, 0], 1),
        ([0, 1, 0], [1, 0, 0], 1),
        ([0.5, 0, 0], [1, 0, 0], 0),
        ([0, 0, 0], [0, 1, 0], 0),
    ],
)
def test_capsule_interior_edges_parallel(c, q, b, answer):
    x = c.segment_gap(np.zeros(3), np.array([1.0, 0.0, 0.0]), np.array(q), np.array(b))
    assert x == pytest.approx(answer, abs=1e-10)


@pytest.mark.parametrize(
    ("shape", "size", "radius"),
    [
        ("box", ".1 .2 .3", 0.6 / np.sqrt(3)),
        ("sphere", ".1", 0.1),
        ("capsule", ".1 .2", 0.1 + 0.2 / np.sqrt(3)),
        ("cylinder", ".1 .2", 0.1 * np.sqrt(2 / 3) + 0.2 / np.sqrt(3)),
    ],
)
def test_support_exact(c, shape, size, radius):
    m = mj.MjModel.from_xml_string(
        f'<mujoco><worldbody><geom type="{shape}" size="{size}"/></worldbody></mujoco>'
    )
    d = mj.MjData(m)
    mj.mj_fwdPosition(m, d)
    assert c.support(m, d, 0, np.array([1, -1, 1]) / np.sqrt(3)) == pytest.approx(radius)


def test_missing_pair_and_unknown_timing(c):
    pairs = [dict(i=0, j=j + 1, lower=0.001) for j in range(403)]
    assert c.missing(pairs, {"timing": None}) == ["timing"]
    assert c.missing(pairs[:-1], {"timing": True}) == ["strict_clearance"]
    for value in [0, -1e-10, float("nan"), float("inf")]:
        pairs[5]["lower"] = value
        assert c.missing(pairs, {"timing": True}) == ["strict_clearance"]
