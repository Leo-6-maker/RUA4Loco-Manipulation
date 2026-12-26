"""Regression for the route math. Importing the harness cannot start ROS or a plant."""

import importlib
import math
import random
import sys
from pathlib import Path

import pytest


@pytest.fixture
def route(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "scripts"))
    monkeypatch.syspath_prepend(str(root / "research" / "r28"))
    before = "rclpy" in sys.modules
    value = importlib.import_module("ros28")
    assert ("rclpy" in sys.modules) == before
    return value


def test_intersection(route):
    rng = random.Random(284)
    for _ in range(400):
        g = [0.33, 0.02, 0.517]
        p = [v + rng.uniform(-0.005, 0.005) for v in g]
        q = [v + rng.uniform(-0.0004, 0.0004) for v in p]
        h = route.steer(g, p, [0.322, 0.015, 0.554], q)
        assert g == [0.33, 0.02, 0.517]
        for x in g, p, q:
            assert math.dist(h, x) <= 0.010
            for i in range(51):
                t = i / 50
                u = t**3 * (10 - 15 * t + 6 * t * t)
                assert (
                    math.dist(x, [a + (b - a) * u for a, b in zip(g, h, strict=True)])
                    <= 0.0100000001
                )


def test_yaw_world_left(route):
    root = math.sqrt(0.5)
    q = [root, 0.0, 0.0, root]
    a = 0.026
    rotated = route.yaw(q, a)
    c, s = root * math.cos(a / 2), root * math.sin(a / 2)
    assert rotated == pytest.approx([c, s, s, c])
    assert route.yaw(rotated, -a) == pytest.approx(q)


@pytest.mark.parametrize("angle", [0.0261, -0.028, math.inf, math.nan])
def test_angle_rejected(route, angle):
    with pytest.raises(ValueError):
        route.yaw([0.0, 0.0, 0.0, 1.0], angle)


def test_reject_bad_q(route):
    with pytest.raises(ValueError):
        route.yaw([1.0, 0.0, 0.0, 1.0], 0.0)
