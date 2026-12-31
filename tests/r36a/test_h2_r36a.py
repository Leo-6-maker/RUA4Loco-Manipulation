"""CPU Unit & Cross-Interface Tests for R36-A H2 Policy, Whitelist, Rollback, Ablations & Fixtures."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
R36A_DIR = REPO_ROOT / "research/r36a"
if str(R36A_DIR) not in sys.path:
    sys.path.insert(0, str(R36A_DIR))

import interface_r36a as iface  # noqa: E402
import policy_h2 as ph2  # noqa: E402
import verify_r36a as vr36  # noqa: E402


def _base_obs(**overrides: object) -> dict[str, object]:
    d: dict[str, object] = {
        "tick": 2500,
        "sim_t_s": 16.5,
        "obs_t_s": 16.47,
        "obs_age_ticks": 3,
        "obs_dropped": False,
        "mode": 2,
        "epoch": 1,
        "arm_busy": False,
        "walk_busy": False,
        "ee_xyz_m": [0.425, 0.900, 0.535],
        "base_xyz_m": [0.010, 0.900, 0.325],
        "base_yaw_rad": 0.0,
        "obj_xyz_m": [0.424, 0.901, 0.520],
        "obj_vel_ms": [0.0, 0.0, 0.0],
        "pad_contacts": 3,
        "obj_support": 4,
        "feet_mask": 15,
        "loco_settled_steps": 100,
    }
    d.update(overrides)
    return d


def _base_intent(**overrides: object) -> dict[str, object]:
    d: dict[str, object] = {
        "active_slot_b_xy_m": [0.425, 0.900],
        "target_version": 1,
        "station_b_yaw_rad": 0.0,
        "remaining_budget_s": 17.0,
        "recovery_limit": 3,
    }
    d.update(overrides)
    return d


def _base_prior() -> iface.PriorCommandOutcome:
    return iface.PriorCommandOutcome.from_dict(
        {"prior_cmd_status": "accepted", "last_proposal_id": 1001, "last_committed_epoch": 1}
    )


@pytest.mark.parametrize(
    "bad_key",
    [
        "disturbances",
        "seed",
        "vision_seed",
        "block_id",
        "future_slot_b_xy",
        "ground_truth",
        "at42",
        "label",
    ],
)
def test_whitelist_hard_rejects_forbidden_leakage_keys(bad_key: str) -> None:
    d = _base_obs()
    d[bad_key] = "leaked"
    with pytest.raises(ValueError, match="FORBIDDEN leakage keys"):
        iface.VisibleObservation.from_dict(d)


def test_propose_commit_withdraw_pending_guard_and_snapshot_determinism() -> None:
    sess = ph2.R36PolicySession(
        "H2_full", initial_phase="VERIFY_TERMINAL", initial_phase_enter_tick=2600
    )
    obs = iface.VisibleObservation.from_dict(
        _base_obs(
            tick=2650,
            pad_contacts=0,
            obj_xyz_m=[0.425, 0.990, 0.520],
            ee_xyz_m=[0.380, 0.900, 0.625],
        )
    )
    intent = iface.TaskIntent.from_dict(_base_intent(remaining_budget_s=15.5))
    prior = _base_prior()

    snap0 = sess.snapshot()
    prop1 = sess.propose(obs, intent, prior)
    assert prop1.pending_submission is True
    assert prop1.primitive == "GRIP"
    assert prop1.decision_choice == "ARM"
    assert prop1.proposal_id is not None

    # Pending non-reissue invariant!
    prop_blocked = sess.propose(obs, intent, prior)
    assert prop_blocked.primitive == "NOOP"
    assert prop_blocked.decision_reason == "pending_proposal_inflight"
    assert prop_blocked.pending_submission is False

    # Atomic rollback restores exact pre-proposal snapshot!
    sess.withdraw(prop1.proposal_id, "scheduler_preempted")
    assert not sess.has_pending
    assert sess.snapshot() == snap0

    # Re-proposing on identical input yields bit-identical proposal and commits cleanly!
    prop2 = sess.propose(obs, intent, prior)
    assert prop2 == prop1
    sess.commit(prop2.proposal_id, accepted_epoch=1)
    assert not sess.has_pending
    assert sess.phase == "REGRASP_B_OPEN"

    # Snapshot / restore round-trip
    snap_after = sess.snapshot()
    sess_copy = ph2.R36PolicySession("H2_full")
    sess_copy.restore(snap_after)
    assert sess_copy.snapshot() == snap_after


def test_h2_d2_bounded_waits_never_livelock() -> None:
    """Dropped-obs wait caps at MAX_OBS_WAIT_TICKS=8 and first-touch settle wait caps at MAX_D2_WAIT_TICKS=18."""
    # 1. Persistent dropped frames: waits exactly 8 ticks, then proceeds on tick 9!
    sess = ph2.R36PolicySession(
        "H2_D2_only",
        initial_phase="DESCEND_PLACE",
        initial_phase_enter_tick=2000,
        initial_sub_iters=4,
        initial_last_cmd_tick=2150,
    )
    sess._state["prev_ee_z_m"] = 0.5450
    sess._state["d2_contact_settle_ticks"] = 8
    intent = iface.TaskIntent.from_dict(_base_intent(remaining_budget_s=20.0))
    prior = _base_prior()
    waits = 0
    for dt in range(12):
        obs = iface.VisibleObservation.from_dict(
            _base_obs(
                tick=2200 + dt,
                obs_dropped=True,
                obs_age_ticks=6 + dt,
                ee_xyz_m=[0.425, 0.900, 0.5448],
            )
        )
        p = sess.propose(obs, intent, prior)
        if p.decision_choice == "wait_fresh_obs":
            waits += 1
        else:
            assert p.decision_choice == "release_table_supported_stall"
            break
    assert waits == ph2.H2_MAX_OBS_WAIT_TICKS

    # 2. First-touch unsettled wait caps strictly at MAX_D2_WAIT_TICKS=18!
    sess2 = ph2.R36PolicySession(
        "H2_full",
        initial_phase="DESCEND_PLACE",
        initial_phase_enter_tick=1893,
        initial_sub_iters=2,
        initial_last_cmd_tick=2004,
    )
    settle_waits = 0
    for dt in range(25):
        obs = iface.VisibleObservation.from_dict(
            _base_obs(
                tick=2049 + dt,
                ee_xyz_m=[0.425, 0.900, 0.5355],
                obj_vel_ms=[0.04, 0.0, 0.0],  # stays noisy/unsettled!
            )
        )
        p = sess2.propose(obs, intent, prior)
        if p.decision_choice == "wait_contact_settle":
            settle_waits += 1
        else:
            assert p.decision_choice == "release_settled"
            break
    assert settle_waits == ph2.H2_MAX_D2_WAIT_TICKS


def test_all_five_policy_identities_match_cross_interface_fixtures() -> None:
    fx_p = REPO_ROOT / "reports/r36a/fixtures/r36a_cross_interface_fixtures.json"
    doc = json.loads(fx_p.read_text(encoding="utf-8"))
    assert doc["label_free"] is True and doc["physical_authorized"] == 0

    for item in doc["fixtures"]:
        obs = iface.VisibleObservation.from_dict(item["obs"])
        intent = iface.TaskIntent.from_dict(item["intent"])
        prior = iface.PriorCommandOutcome.from_dict(item["prior"])
        init = item["session_init"]
        for pid, expected in item["expected_by_policy"].items():
            sess = ph2.R36PolicySession(
                pid,
                initial_phase=init["initial_phase"],
                initial_phase_enter_tick=init["initial_phase_enter_tick"],
                initial_sub_iters=init["initial_sub_iters"],
                initial_last_cmd_tick=init["initial_last_cmd_tick"],
            )
            if "prev_ee_z_m" in init:
                sess._state["prev_ee_z_m"] = init["prev_ee_z_m"]
            if "d2_contact_settle_ticks" in init:
                sess._state["d2_contact_settle_ticks"] = init["d2_contact_settle_ticks"]
            got = sess.propose(obs, intent, prior).to_dict()
            assert got == expected, f"Fixture mismatch on {item['fixture_id']} / {pid}"

    # Verify genuine behavioral differentiation (NOT mere policy renaming!)
    fx1 = doc["fixtures"][0]["expected_by_policy"]
    assert fx1["H1"]["decision_choice"] == "descend_step"
    assert fx1["H2_D2_only"]["decision_choice"] == "release_table_supported_stall"
    assert fx1["H2_D3_only"]["decision_choice"] == "descend_step"
    assert fx1["H2_full"]["decision_choice"] == "release_table_supported_stall"

    fx4 = doc["fixtures"][3]["expected_by_policy"]
    assert fx4["H1"]["decision_choice"] == "ARM"
    assert fx4["H2_D2_only"]["decision_choice"] == "ARM"
    assert fx4["H2_D3_only"]["decision_choice"] == "BASE"
    assert fx4["H2_full"]["decision_choice"] == "BASE"

    fx5 = doc["fixtures"][4]["expected_by_policy"]
    assert fx5["B1"]["decision_choice"] == "BASE"
    assert fx5["H1"]["decision_choice"] == "HOLD"
    assert fx5["H2_full"]["decision_choice"] == "HOLD"


def test_live_r36a_verifier_passes() -> None:
    res = vr36.verify_r36a(REPO_ROOT)
    assert res["contact_rows"] == 16
    assert res["divergence_rows"] == 16
    assert res["pilot_blocks"] == 32
    assert res["fixtures"] == 5
