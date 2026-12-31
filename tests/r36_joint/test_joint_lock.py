"""Pure CPU fault probes. No grant, namespace, launch or SDK."""

from dataclasses import replace
from functools import partial

import pytest

from research.r35b.b2.intake import load, same
from research.r35b.b2.provider import _pinned
from research.r36_joint import lock, tapes
from research.r36a.g1 import selector_h2_v2 as a
from research.r36b.allocation import ARMS
from research.r36b.g1 import pin
from research.r36b.g1.probes import probe_plugin


@pytest.fixture(scope="module")
def cells():
    return tapes.group()


def test_joint_lock_from_checkout():
    spec = lock.describe()
    assert same(spec, load(lock.LOCK)) and spec["grant_included"] is False
    assert {k: (r["policy"]["kind"], r["scheduler"]) for k, r in spec["identities"].items()} == ARMS
    for k, v in spec["identities"].items():
        p = v["policy"]
        assert p["fixture"] is False
        assert p["base"] == ("B1" if k == "S" else "H1")
        assert bool(p["selector"]) == (k in ("10", "11"))


@pytest.mark.parametrize(
    "patch",
    [
        dict(policy="H1"),
        dict(arm="00"),
        dict(scheduler="R1"),
        dict(goal_xy=[0.425, 0.74]),
        dict(delay_ms=0),
        dict(vision_seed=0),
        dict(script_sha256="0" * 64),
    ],
)
def test_invalid_registration(cells, patch):
    with pytest.raises(ValueError, match="unregistered"):
        lock.plugin(dict(cells["10"], **patch))


def test_reject_unpinned_substitutions(cells):
    h = lock.plugin(cells["10"])
    assert h.select is a.select
    for other in (
        probe_plugin(),
        replace(h, select=probe_plugin().select),
        replace(h, select=a.select_h2_d3_only),
        replace(h, fixture=True),
        replace(h, source_sha256="0" * 64),
        replace(h, max_wait=19),
    ):
        with pytest.raises(ValueError):
            pin.check(other)


@pytest.mark.parametrize("key", ["select", "_select_core"])
def test_wrong_same_module_code_object(monkeypatch, cells, key):
    monkeypatch.setattr(getattr(a, key), "__code__", a.select_h2_d3_only.__code__)
    with pytest.raises(ValueError, match="function"):
        lock.plugin(cells["10"])


def test_bad_a_constant(monkeypatch, cells):
    monkeypatch.setattr(a, "_T_ARM_PHYS_S", 10.19)
    with pytest.raises(ValueError, match="parameter drift"):
        lock.plugin(cells["10"])


def test_bad_runtime_config(monkeypatch, cells):
    monkeypatch.setitem(a.PARAMS_V2["d2"], "max_total_wait_ticks", 19)
    with pytest.raises(ValueError):
        lock.plugin(cells["11"])


@pytest.mark.parametrize("attr", ["PLACE_Z", "move_pkt", "step", "defaults"])
def test_cached_common_drift(monkeypatch, cells, attr):
    lock.plugin(cells["00"])
    mod = _pinned("policies34")
    if attr == "PLACE_Z":
        monkeypatch.setattr(mod, attr, 0.531)
    elif attr == "move_pkt":
        monkeypatch.setattr(mod, attr, partial(mod.move_pkt, dyaw_rad=0.001))
    elif attr == "defaults":
        monkeypatch.setattr(mod._damped_ref_step, "__defaults__", (0.15,))
    else:
        monkeypatch.setattr(
            mod.EqualSkillDecisionController, "step", mod.EqualSkillDecisionController.summary
        )
    with pytest.raises(ValueError):
        lock.plugin(cells["00"])


def test_stale_lock_and_selector_rejected(tmp_path, monkeypatch, cells):
    stale = tmp_path / "stale.json"
    stale.write_text("{}")
    monkeypatch.setattr(lock, "LOCK", stale)
    with pytest.raises(ValueError, match="lock mismatch"):
        lock.verify()
    monkeypatch.setattr(pin, "PIN", stale)
    with pytest.raises(ValueError, match="selector pin"):
        lock.plugin(cells["11"])


@pytest.mark.parametrize(
    "name,expected",
    [
        ("extended", [(71, 3)]),
        ("stall", [(144, 0), (145, 3)]),
        ("arm", [(135, 3)]),
        ("base", [(135, 5)]),
        ("late_arm", [(3151, 3)]),
        ("hold", [(3300, 4)]),
    ],
)
def test_synthetic_timing(cells, name, expected):
    actions, _ = tapes.preview(cells["10"], name)
    assert all(pair in [(x[0], x[3]) for x in actions] for pair in expected)
