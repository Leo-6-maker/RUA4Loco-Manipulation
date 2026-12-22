"""Only measurement projections pass into the independent physics reader."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from rua.backends.hand_history import Prefix


def module():
    spec = importlib.util.spec_from_file_location("blind_study", "scripts/r7_physics.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scoring_independence(tmp_path):
    judge = module()
    import ast

    imports = [
        m.module
        for m in ast.walk(ast.parse(Path("scripts/r7_physics.py").read_text()))
        if isinstance(m, ast.ImportFrom)
    ]
    assert set(imports) == {"pathlib"}
    for field in ("group", "report", "receipt", "trial", "label", "tactic", "rereads"):
        np.savez(tmp_path / "input.npz", states=np.zeros((14, 34)), goal_mm=3, **{field: 0})
        with pytest.raises(ValueError, match="forbidden information"):
            judge.main(tmp_path / "input.npz", tmp_path / "unused.xml", tmp_path / "new.npz")


@pytest.mark.parametrize(
    ("index", "expected", "complete"),
    [
        (np.arange(100), 198, 99),
        (np.arange(101), 200, 100),
        (np.r_[0:60, 59:101], 200, 100),
        (np.r_[0:41, 42:101], 200, 58),
        (np.r_[0:40, 60:101], 80, 40),
        (np.arange(0, 101, 2), 200, 0),
    ],
)
def test_independent_clock(index, expected, complete):
    a, b = module().periods(index * 0.002, np.ones(len(index), dtype=bool))
    assert a[-1] * 1000 == pytest.approx(expected) and b[-1] == complete


def test_breaks_and_censoring():
    judge = module()
    t = np.arange(101) * 0.002
    ok = np.ones(101, dtype=bool)
    with pytest.raises(ValueError, match="retrograde"):
        judge.periods(t[::-1], ok)
    assert judge.follow(t, ok)[[0, 50, 51, 100]].tolist() == [1, 1, -1, -1]
    ok[25] = False
    a, b = judge.periods(t, ok)
    assert b[-1] == 74 and a[-1] == pytest.approx(0.148)
    assert judge.follow(t, ok)[[0, 25, 26]].tolist() == [0, 0, 1]
    assert judge.follow(np.array([0, 0.01, 0.066, 0.11]), np.ones(4, dtype=bool))[0] == -1


def test_cannot_read_future_telemetry():
    obs = Prefix("run", empty=True)
    obs.ingest((1.25, "mode", "WBC"))
    with pytest.raises(ValueError, match="future"):
        obs.snapshot(0, np.zeros(200), at=1.2)
    with pytest.raises(ValueError, match="ROS"):
        obs.ingest((0.25, "mode", "HOLD"))


def test_latest_status_does_not_hide_protection():
    obs = Prefix("run", empty=None)
    obs.ingest((1.25, "abort_cause", "guard"))
    obs.ingest((1.26, "mode", "WBC"))
    x = np.zeros(224)
    x[0], x[14] = 1.28, 27
    f = obs.snapshot(0, x)
    assert f.protected and not f.owner and not f.standing and f.payload == "unknown"


@pytest.mark.parametrize(
    ("a", "b", "label"),
    [
        (None, None, "UNASSESSABLE"),
        (True, None, "UNASSESSABLE"),
        (None, False, "UNASSESSABLE"),
        (False, False, "NEITHER"),
        (True, True, "BOTH"),
        (False, True, "T_ONLY"),
        (True, False, "S_ONLY"),
    ],
)
def test_pair_denominators(a, b, label, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import r7_effect as effect

    assert effect.pair(a, b) == label
    assert effect.fraction(["NA"]) == dict(numerator=0, denominator=0, fraction="NA")
    assert effect.fraction([True, False, "NA"]) == dict(numerator=1, denominator=2, fraction=0.5)
