"""R31 physics-independent tests. No system entry or ROS."""

import importlib
import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).parents[1] / "research/r31"


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    return importlib.import_module("controller"), importlib.import_module("criteria31")


def test_allocation():
    scopes = json.loads((ROOT / "matrix.json").read_text())
    seen = set()
    for name, rows in scopes.items():
        for key in {r["id"].split("_")[0] for r in rows}:
            block = [r for r in rows if r["id"].split("_")[0] == key]
            if name != "authority":
                assert {r["strategy"] for r in block} == set("FVRKS")
            assert (
                len(
                    {
                        (r["phase"], r["shift"], r["wait"], r["duration"], r["task"], r["paced"])
                        for r in block
                    }
                )
                == 1
            )
            spec = block[0]
            assert spec["duration"] == 360 + spec["wait"] + (740 if name == "via" else 360) + 245
            prefix = (spec["phase"], spec["shift"])
            assert prefix not in seen
            seen.add(prefix)
    assert len(scopes["primary"]) == 60
    extra = json.loads((ROOT / "extension.json").read_text())
    assert len(extra) == 24 and all((x["phase"], x["shift"]) not in seen for x in extra)


@pytest.mark.parametrize("strategy", list("FVRKS"))
def test_no_policy_validates_missing_state(modules, strategy):
    m, _ = modules
    for phase in ["recovery", "advance", "withdraw"]:
        assert m.choose(strategy, 0, 0, False, phase, 0) == "inhibit"


def test_supervision_vs_stroke(modules):
    m, _ = modules
    assert [m.choose(k, 0, 0.501, True, "advance", 0) for k in "FVRKS"] == [
        "advance",
        "refuse",
        "refuse",
        "refuse",
        "silent",
    ]
    assert m.choose("V", 0, 0.5, True, "advance", 0) == "advance"
    assert [m.choose(k, 0, 0.1, True, "recovery", 0) for k in "FVRKS"] == [
        "hold",
        "hold",
        "restore",
        "restore",
        "hold",
    ]
    assert m.compensation("K", 0) == m.compensation("K", 2.3) == m.STRONG
    assert m.compensation("R", 0.899) == m.BIAS
    assert m.compensation("R", 0.9) == m.STRONG
    assert m.compensation("R", 2) == m.FAR


def test_spike_and_truncation(modules):
    _, c = modules
    e = np.zeros(501)
    e[0] = 0.51
    assert c.peak(e, 500) == 0.51
    with pytest.raises(ValueError):
        c.peak(e, 499)
    with pytest.raises(ValueError):
        c.peak(e, 501)
    e[38] = np.nan
    with pytest.raises(ValueError):
        c.peak(e, 500)


def test_all_assigned(modules):
    _, c = modules
    fail = dict(known=False, clean=False)
    ok = dict(known=True, clean=True)
    pair = c.totals([dict(R=fail, K=ok), dict(R=ok, K=ok)], "R", "K")
    assert pair["gain"] == -0.5 and pair["missing_bounds"] == [-0.5, 0]
    assert c.ci(0, 12)[1] > 0


def test_no_packet_for_gap_or_old_clock(modules, monkeypatch, tmp_path):
    m, _ = modules
    monkeypatch.chdir(tmp_path)
    packets = []
    script = m.Script(
        dict(wait=20, task="z", strategy="F", threshold=0), lambda *x: packets.append(x)
    )
    for t in range(376):
        if t != 310:
            script.observe((t, 0, 0, 0, 0.575, 1, 1, 2, 0, 2))
    script.finish()
    assert len(packets) == 1
    assert json.loads((tmp_path / "decisions.jsonl").read_text())["action"] == "inhibit"
