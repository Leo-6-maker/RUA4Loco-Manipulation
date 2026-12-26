"""Historical definitions are optional private test inputs on other worktrees."""

import numpy as np
import pytest


@pytest.fixture
def local(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r10_campaign import PLANNER, SRC
    from r10_pure import load

    if not SRC.exists() or not (PLANNER / "ee_trajectory.py").exists():
        pytest.skip("requires local pinned R10 numerical source and planner")
    return load()


def test_contact_and_hold_without_stitching(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r10_effects import Hold, grasp

    assert grasp(0.05, 0.05, -0.5, 0.02, (0.044, 0.044))
    assert not grasp(0.05, 0.05, -0.499, 0.02, (0.044, 0.044))
    assert not grasp(0.05, 0.05, -0.5, 0.02, (0.045, 0.044))
    assert grasp(None, 0.05, -0.5, 0.02, (0.044, 0.044)) is None
    clock = Hold()
    for i in range(21):
        verdict = clock.observe(i * 25, True if i != 10 else None, 0.020)
    assert verdict == "UNKNOWN"
    for i in range(21, 32):
        verdict = clock.observe(i * 25, True, 0.020)
    assert verdict == "PASS"
    with pytest.raises(ValueError):
        clock.observe(775, True, 0.020)


def test_filters_and_install_consumption(local):
    from r10_expert import rollout

    seq = list(rollout(local, 0.7, "F1"))
    assert set(x["stage"] for x in seq) == {"PREGRASP", "DESCEND", "CLOSE", "LIFT", "HOLD"}
    assert seq[-1]["synthetic_predicate"] == "PASS"
    for x, y in zip(seq[:-1], seq[1:], strict=True):
        assert x["accepted"] is None and x["actual_native"] is None
        assert x["step"] + 250 == y["step"]
        assert x["rows"]["10"]["pose"] == y["reference"]
        assert x["rows"]["10"]["filters"] == y["rows"]["0"]["filters"]
        assert x["next_observed"] == y["actual"]
        assert [v["atom"] for v in x["installs"]] == [0, 7]
        assert all(v["count"] == 41 for v in x["installs"])
        assert len({v["hand_source_s"] for v in x["atoms"]}) == 10
        assert x["atoms"][6]["hand_source_s"] - x["atoms"][6]["source_s"] == pytest.approx(0.3)
        assert min(v["expiry_margin_s"] for v in x["atoms"]) == pytest.approx(0.05)
    assert seq[0]["rows"]["10"]["pose"] != seq[0]["rows"]["9"]["pose"]
    assert np.allclose(
        np.subtract(seq[0]["next_observed"][:3], seq[0]["actual"][:3]),
        0.7 * np.subtract(seq[0]["commit"][:3], seq[0]["reference"][:3]),
    )


def test_fixture_packets_and_stage_clock(local, tmp_path):
    from r10_campaign import AUTH, read
    from r10_expert import clock_tests, effects, fixtures, increment

    cfg = read(AUTH / "SYS0_R10_FIXTURES.json")
    fixtures(tmp_path, local, cfg["reference_binding"])
    clock_tests(tmp_path, local, cfg["clock"])
    increment(tmp_path, local, cfg["translation_transport_only"])
    effects(tmp_path, local, cfg["stage"])
    assert len(read(tmp_path / "rejects.json")) == 4
    assert read(tmp_path / "clock.json")["commit_step"] == 5953
    x = read(tmp_path / "se3.json")
    assert x["max_matrix_difference"] < 1e-12
    assert x["bound"]["legacy"]["max_mm"] > 10
    clk = local.StageClock(5703)
    assert not clk.observe("CLOSE", 5703)["exhausted"]
    assert clk.observe("CLOSE", 8703)["exhausted"]
    assert not clk.observe("CLOSE", 8703)["forced_transition"]


def test_reconstruct_one_real_prefix_without_dispatch(local):
    from r10_campaign import R6
    from r10_shadow import one

    if not (R6 / "slots/W0-02").exists():
        pytest.skip("requires sealed sibling worktree")
    event = one(local, R6 / "slots/W0-02")
    assert event["accepted"] is None and event["actual_after"] is None
    assert event["original_gate"] == "REFERENCE_CONTINUOUS / CURRENT_GATE_FAIL"
    default = event["projections"]["default"]
    old = event["projections"]["legacy"]
    assert old["bound"]["first_out_s"] == 0
    assert default["bound"]["first_out_s"] == pytest.approx(0.05)
    assert old["bound"]["first_jump_mm"] < 0.01
    assert default["bound"]["first_jump_mm"] > 32
    assert all(v["result"]["dispatch"] == "NONE" for v in (old, default))
