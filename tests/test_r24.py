"""R24 graph-free contracts. Numerical evidence stays with the campaign."""

import importlib
from pathlib import Path

import numpy as np
import pytest


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "research/r24"))
    return [importlib.import_module(k) for k in ("agent", "adapt", "shadow", "transport")]


@pytest.mark.parametrize(
    "d,frame",
    [
        ([0, 0, 0.006], "world"),
        ([0, 0.001, 0], "tool"),
        ([0, float("nan"), 0], "world"),
        ([0.005, 0, 0], "world"),
        ([0.003], "world"),
    ],
)
def test_skill_envelope(api, d, frame):
    with pytest.raises(ValueError):
        api[0].move_ee_relative(d, frame)


def test_no_goal_hold_and_hard_window(api):
    agent = api[0]
    log = []

    def emit(t, k, **kwargs):
        log.append((t, k))

    c = agent.Chain(dict(moves=[], method="online"), emit)
    assert all(not c.act(i, agent.zero, agent.zero)[0] for i in range(721))
    c = agent.Chain(dict(moves=[[0, 0, 5]] * 2, method="online"), emit)
    assert c.act(0, agent.zero, agent.zero)[0] == 1
    for i in range(1, 351):
        x = np.array([0, 0, 4.49 if i == 251 else 5])
        assert not c.act(i, x, agent.zero)[0]
    assert c.stopped and log[-1] == (350, "deny_next")


def test_measured_bias(api):
    agent, adapt, *_ = api
    u = agent.move_ee_relative([0, 0, 0.005])
    bias = np.array([-0.3, 0.4, 0.05])
    np.testing.assert_allclose(adapt.innovation(agent.zero, agent.J @ u + bias, u), bias)
    with pytest.raises(ValueError):
        adapt.innovation(agent.zero, agent.zero, u)


def test_cursor_all_frames_and_frozen_head(api):
    shadow = api[2]

    def frame(i):
        return [i * 0.005, 0, *[0] * 5, 0.001048, 0, 0, 15, 0, 0, 0, 27, 4] + [0] * 27

    c = shadow.HandCursor(1, shadow.original())
    c.poll(2, frame, 0.011)
    c.poll(4, frame, 0.022)
    assert c.total == 4
    with pytest.raises(RuntimeError, match="stale"):
        c.poll(4, frame, 0.121)
    with pytest.raises(RuntimeError, match="latched"):
        c.poll(30, frame, 0.15)
    wrong = frame(2)
    wrong[10] = 7
    with pytest.raises(RuntimeError, match="support"):
        shadow.HandCursor(1, shadow.original()).poll(
            3, lambda i: wrong if i == 2 else frame(i), 0.016
        )


@pytest.mark.parametrize(
    "case,method,cut,veto",
    [("running", "XS", 1, 0), ("late", "XG", 0, 1), ("late", "XD", 0, 0), ("legal", "XS", 0, 0)],
)
def test_consumption_gate(api, case, method, cut, veto, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    import json

    s = dict(case=case, method=method, lag=2)
    Path("scenario.json").write_text(json.dumps(s))
    records = []

    def log(t, k, **kw):
        records.append((t, k, kw))

    owner = api[3].Consumer(s, log)
    try:
        for t in range(800):
            owner.act(t, np.array([0.0, 0.0, 5.0 if t else 0.0]), np.zeros(3))
    finally:
        owner.close()
    assert sum(k == "cut" for _, k, _ in records) == cut
    assert sum(k == "veto" for _, k, _ in records) == veto
    if case != "legal":
        retired = next(t for t, k, _ in records if k == "retired")
        assert next(t for t, k, w in records if k == "consume" and w["packet"] == "new") >= retired
