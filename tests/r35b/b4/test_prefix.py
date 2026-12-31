"""CPU counterexamples. No simulator, real sockets or archived files required."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r35b.b4 import prefix as p


def test_wall_costs_do_not_mask_command_differences():
    r = [0.0] * 24
    changed = r.copy()
    changed[3] = 7_000_001.0

    def check():
        return p._summary([p._pack(r, p.CONTROL)], [p._pack(changed, p.CONTROL)], p.CONTROL)

    assert check()["equal"]
    changed[12] = -0.0
    assert not check()["equal"] and check()["first"]["field"] == 12
    assert not p._summary([], [])["equal"]
    assert p._summary([{"tick": 1}], [])["first"]["field"] == "length"


def test_physical_prefix_has_no_same_drain_solver_or_post_step_leak(monkeypatch):
    monkeypatch.setattr(p, "ORIGIN", 0)
    states = [[0.0] * 64 for _ in range(6)]
    controls = [[0.0] * 24 for _ in range(3)]
    before = p._physical(states, controls, 1)
    states[5][39] = 0.42
    states[5][45] = 0.008
    states[4][63] = 80
    controls[2][12] = 3.14159
    assert before == p._physical(states, controls, 1)
    states[5][15] = 1e-15
    after = p._physical(states, controls, 1)
    assert before["pre_drain"] != after["pre_drain"] and before["states"] == after["states"]
    states[4][39] = -1.0
    assert before["states"] != p._physical(states, controls, 1)["states"]
    with pytest.raises(ValueError, match="short physical"):
        p._physical(states[:-1], controls, 1)


def test_exact_local_identity_before_role_normalization():
    def sample(owner):
        entries = [dict(request=1002, owner=owner, session="s", epoch=1, tick=3)]
        return SimpleNamespace(
            initial_owner=owner, session_id="s", journal=SimpleNamespace(entries=lambda: entries)
        )

    a, b = sample("alpha"), sample("beta")
    assert p._authority(a, 3, [1, 1002, 1]) == p._authority(b, 3, [1, 1002, 1])
    b.initial_owner = "alpha"
    with pytest.raises(ValueError, match="owner mismatch"):
        p._authority(b, 3, [1, 1002, 1])
    with pytest.raises(ValueError, match="owner mismatch"):
        p._authority(a, 3, [1, 1002, 2])


def chain(tick=585, cid=1010, rx=7, late=0, veto=False, delta=0.0):
    arm = dict(
        tick=tick,
        cid=cid,
        rx_tick=tick + rx,
        phase_in=p.ds.DESC,
        phase_out=p.ds.DESC,
        op=1,
        epoch=1,
        rolled_back=veto,
        event="withdrawn" if veto else "submit",
        level=None if veto else "drive",
    )
    transition = dict(
        tick=tick + 7 + late,
        cid=None,
        phase_in=p.ds.DESC,
        phase_out=p.ds.CLOSE,
        op=0,
        epoch=1,
        rolled_back=False,
    )
    close = dict(
        tick=tick + 8 + late,
        cid=cid + 1,
        phase_in=p.ds.CLOSE,
        phase_out=p.ds.CLOSE,
        op=3,
        epoch=1,
        event="grip",
        level="inferred",
        rolled_back=False,
    )
    packets = {cid: (1, cid, 1, delta, *([0.0] * 8)), cid + 1: (3, cid + 1, 1, *([0.0] * 9))}
    steps, closed = p._actions([arm, transition, close], arm, packets)
    return dict(steps=steps, closed=closed)


def test_do_not_count_forced_target_receipt_or_relative_ids_as_action_change():
    x = p._effect(chain(), chain(tick=580, cid=1009, rx=6))
    assert not x["action_changed"] and not x["discrete_changed"]
    assert x["first_payload_difference"] is None
    x = p._effect(chain(), chain(late=1))
    assert x["action_changed"] and x["first_action_difference"]["row"] == 1
    assert not x["discrete_changed"]
    x = p._effect(chain(), chain(veto=True))
    assert x["discrete_changed"] and x["first_action_difference"]["field"] == "event"
    x = p._effect(chain(), chain(delta=0.002))
    assert not x["action_changed"] and x["first_payload_difference"]["row"] == 0
    incomplete = dict(steps=chain()["steps"][:1], closed=False)
    assert p._effect(chain(), incomplete)["action_changed"] is None


def test_unreadable_archive_is_not_a_match(tmp_path):
    result = p.compare(tmp_path / "gone", tmp_path / "absent", 2)
    assert not result["matched"] and result["action_changed"] is None
    assert result["status"] == "insufficient_evidence"
    json.dumps(result, allow_nan=False)
    with pytest.raises(ValueError, match="outside B4"):
        p.compare(tmp_path, tmp_path, 4)


def test_duplicate_sessions_and_identical_gaps_are_not_matches(monkeypatch):
    def source(path, ordinal):
        name = path.name
        return dict(
            **chain(),
            streams=dict(observed=[{"tick": 1}]),
            session=name,
            xr_session=name,
            metadata=dict(run_id=name, seal=name, visibility_complete=name != "gap"),
        )

    monkeypatch.setattr(p, "_read", source)
    a = Path("a")
    assert p.compare(a, Path("b"), 5)["matched"]
    assert not p.compare(a, Path("gap"), 5)["matched"]
    repeated = p.compare(a, a, 5)
    assert not repeated["matched"] and repeated["status"] == "duplicate_identity"


def test_real_unchanged_and_divergent_examples_if_archive_available():
    if "RUA_B4_PREFIX_B3" not in os.environ:
        return
    base = Path(os.environ["RUA_B4_PREFIX_B3"])
    a, b = (base / f"b3_xr_0_{i}_R1" for i in (2, 3))
    match = p.compare(a, b, 2)
    assert match["matched"] and not match["action_changed"]
    later = p.compare(a, b, 5)
    assert not later["matched"] and not later["action_changed"]
    assert later["streams"]["states"]["equal"] and later["streams"]["controls"]["equal"]
    assert later["streams"]["observed"]["first"] == dict(row=405, field="tick", left=413, right=415)
    diff = p.compare(base / "b3_xr_40_3_R0", base / "b3_xr_40_3_R1", 5)
    assert diff["status"] == "conditional" and diff["discrete_changed"]
    assert diff["first_action_difference"]["row"] == 1
    assert diff["streams"]["states"]["first"]["row"] == 5825
    json.dumps(diff, allow_nan=False)
