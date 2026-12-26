"""Offline observer and decomposition tests. No ROS graph or native entry."""

import importlib
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

WIDTH = 224 * 8


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "research/r25"))
    module = importlib.import_module("frames")
    data = bytearray(WIDTH * 5)

    def packet(n, stamp, **values):
        x = [0.0] * 43
        x[0], x[10], x[14], x[15] = stamp, 15, 27, 4
        for k, v in values.items():
            x[int(k[1:])] = v
        struct.pack_into("<43d", data, n * WIDTH, *x)
        struct.pack_into("<QQQ", data, 0, n, 0, 0)

    now = [1.0]
    monkeypatch.setattr(
        module,
        "time",
        SimpleNamespace(monotonic=lambda: now[0], monotonic_ns=lambda: int(now[0] * 1e9)),
    )
    seen = []

    def fresh(h, t):
        if not 0 <= t - h[0] <= 0.1:
            raise RuntimeError("stale or future")
        seen.append(h[0])

    c = module.Cursor(data, WIDTH, fresh, pytest.fail)
    packet(1, 0.91)
    c.sample()
    return c, packet, now, seen


def test_repeat_and_burst(rig):
    c, packet, _, seen = rig
    c.sample()
    packet(2, 0.92)
    packet(3, 0.95)
    packet(4, 0.99)
    c.sample()
    assert seen == [0.91, 0.91, 0.92, 0.95, 0.99]
    assert c.rows[-1]["first"] == 2 and c.last == 4


@pytest.mark.parametrize(
    "bad", [dict(i10=7), dict(i15=3), dict(i14=26), dict(i11=1), dict(i3=1), dict(i42=np.nan)]
)
def test_corrupt_middle_latches(rig, bad):
    c, packet, _, _ = rig
    packet(2, 0.92, **bad)
    packet(3, 0.99)
    with pytest.raises(RuntimeError):
        c.sample()
    packet(2, 0.92)
    with pytest.raises(RuntimeError):
        c.sample()
    assert c.last == 1 and c.fault


@pytest.mark.parametrize(
    "failure", ["frozen", "future", "delayed", "changed", "order", "pending", "rewind", "header"]
)
def test_no_refresh_by_polling(rig, failure):
    c, packet, now, _ = rig
    if failure == "frozen":
        now[0] = 1.02
    elif failure == "changed":
        packet(1, 0.98)
    elif failure == "future":
        packet(2, 1.01)
    elif failure == "delayed":
        packet(2, 0.92)
        packet(3, 1.02)
        now[0] = 1.03
    elif failure == "order":
        packet(2, 0.91)
    elif failure == "rewind":
        packet(2, 0.96)
        c.sample()
        packet(1, 0.91)
    else:
        struct.pack_into("<QQQ", c.mail, 0, 1, int(failure == "header"), int(failure == "pending"))
    with pytest.raises(RuntimeError):
        c.sample()
    assert c.fault


def test_rigid_split(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "research/r25"))
    geometry = importlib.import_module("geometry")
    z = np.zeros(3)
    r = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    x = np.array([2, 0, 0])
    y = np.array([0, 2, 1])
    v = geometry.split(x, y, z, np.array([0, 0, 1]), np.eye(3), r, z)
    np.testing.assert_allclose(v["vectors"][-1], z)
    assert sum(v["projection"]) == pytest.approx(np.linalg.norm(y))


@pytest.mark.parametrize("case", ["late", "stale", "wrong", "corrupt", "future"])
def test_forecast_never_uses_unavailable_frame(monkeypatch, case):
    root = Path(__file__).resolve().parents[1]
    for folder in ("scripts", "research/r25"):
        monkeypatch.syspath_prepend(str(root / folder))
    est = importlib.import_module("anticipate")
    h = np.zeros((2, 224))
    h[1, 0] = {"stale": 0.85, "future": 1.02}.get(case, 0.95)
    row = dict(
        head=1,
        index=1,
        source=0.91 if case == "wrong" else h[1, 0],
        done=1000000000 + int(case == "late"),
        error=case == "corrupt",
    )
    with pytest.raises(ValueError):
        est.estimate_tick(None, h, row, 1000000000, None)
