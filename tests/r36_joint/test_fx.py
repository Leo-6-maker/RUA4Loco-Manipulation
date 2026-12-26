"""Offline CPU proofs. Never request or simulate a launch grant."""

from copy import deepcopy

import pytest

from research.r36_joint import fx


@pytest.fixture(scope="module")
def audit():
    return fx.proof()


def test_both_frozen_baselines_and_real_h2_with_independent_rounded_expected(audit):
    assert audit["matches"] == dict(B1=5, H1=5, H2_full=5)
    assert audit["dispatches"] == audit["physical_starts"] == 0
    for case in audit["cases"]:
        for k, trace in case["traces"].items():
            assert not case["differences"][k]
            assert not any(r["raw_packet"][0] for r in trace[:-1])
            assert trace[-1]["raw_packet"][0]
            for row in trace:
                assert len(row["raw_packet"]) == 12
                assert row["step"]["phase_before"] == row["before"]["phase"]
                assert row["step"]["phase_after"] == row["after"]["phase"]
                assert row["after"]["cid"] == row["before"]["cid"] + int(bool(row["raw_packet"][0]))
                assert row["clocks"]["step"] == 5750 + 5 * row["step"]["tick"]
                assert row["clocks"]["publication"] == row["clocks"]["source"] + 3
                assert row["goal_version"] == 1 and row["goal_xy"] == (0.425, 0.9)
                if k != "H2_full":
                    assert row["frozen_equal"]


def test_missing_activity_and_measured_ack_are_distinct(audit):
    for case in audit["cases"][:3]:
        decisions = [r["selection"] for r in case["traces"]["H2_full"] if r["selection"]]
        assert decisions
        for d in decisions:
            assert d["prior"]["status"] == "accepted"
            assert d["first_drive_step"] is d["prior"]["ack_tick"] is None
            assert d["action"] == d["applied_assumption_action"]
        no_proxy = case["without_active_id"]
        assert no_proxy[0]["selection"] == dict(action="H1", options=("H1",))
        assert [x["raw_packet"] for x in no_proxy] == [
            x["raw_packet"] for x in case["traces"]["H1"]
        ]


def test_noop_waits_and_no_material_change_when_holding(audit):
    cases = audit["cases"]
    assert [c["h2_changes_packet_or_tick"] for c in cases] == [True, True, True, True, False]
    assert [c["traces"]["H2_full"][-1]["step"]["tick"] for c in cases] == [
        2629,
        2055,
        2307,
        2740,
        3000,
    ]
    first, second, third = [c["traces"]["H2_full"] for c in cases[:3]]
    assert first[0]["step"]["primitive"] == "NOOP" and first[0]["after"]["phase"] == "RELEASE"
    assert first[1]["step"]["primitive"] == "GRIP"
    assert second[0]["clocks"]["stable_count"] == 1
    assert third[0]["clocks"]["held_age"] == 3 and not third[0]["clocks"]["stable_count"]
    for rows in (second, third):
        assert all(x["step"]["selector_action"] == "WAIT" for x in rows[:-2])
        assert rows[-2]["clocks"]["stable_count"] == 6


@pytest.mark.parametrize("key", ["epoch", "goal_version", "cmd_id", "ack_tick"])
def test_reject_stale_or_future_historical_attachment(key):
    case = fx._clock(fx.load(fx.FILES / "inputs.json")["fixtures"][0])
    case["initial_state"]["last_applied_descent"][key] = 9999
    with pytest.raises(ValueError, match="invalid descent"):
        fx._prime(case, "B1", None)


def test_keep_packet_counterexample_visible(audit):
    case = deepcopy(audit["cases"][0]["traces"]["H1"])
    expected = fx.load(fx.FILES / "expected.json")["cases"][0]["by_policy"]["H1"]
    case[0]["step"]["packet_12d"][11] = 1.0
    errors = fx._diff(case, expected)
    assert errors[0]["field"] == "packet_12d" and errors[0]["tick"] == 2628
