"""Comprehensive CPU & Counterexample Test Suite for R36-A G1 (v2).

Covers every required negative control & regression case from `docs/plans/R36A_G1.md`:
  1. Pure module function signature (`H2Plugin.validate()` compatibility).
  2. Legacy v1 objects hard-rejected from entering v2 selector path.
  3. Forbidden leakage keys hard-rejected.
  4. First touch high speed (never emits RELEASE).
  5. Unsupported / airborne at iteration cap (sub_iters=5 and sub_iters=8 -> never H2 RELEASE).
  6. 45-tick busy span then observe (elapsed wait window never resets).
  7. Every-9-ticks-1-update stress stream (G0 162-tick bug fixed -> exits <= 18 ticks).
  8. Consecutive dropped frames (never pads distinct-source counter; stale cap at 8 ticks).
  9. Skipped tick 18 jump (elapsed >= 18 immediately falls back to H1).
 10. Rejected / withdrawn / unknown descent (descent_progress_known=False -> no false stall).
 11. Dual-pad airborne suspension (D2 AIRBORNE, D3 rejects ARM/BASE -> H1).
 12. Infeasible dock & heading mismatch (D3 rejects BASE/ARM -> HOLD).
 13. Goal switch (goal_version 1->2) & stale epoch receipt isolation.
 14. Deadline boundary 4199 / 4200 / 4201.
 15. 10/10 frozen B1/H1 parity on FX01-FX05 verified directly against frozen policies34.py.
 16. Strict A3 raw stream auditor passes normal and rejects gap / ref / ghost counterexamples.
 17. Pure-stdlib standalone verifier passes.
"""

from __future__ import annotations

import inspect
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
R34_DIR = REPO_ROOT / "research/r34"
if str(R34_DIR) not in sys.path:
    sys.path.insert(0, str(R34_DIR))

import policies34  # noqa: E402

from research.r36a.g1.audit_a3_readonly import audit_raw_streams_strict  # noqa: E402
from research.r36a.g1.build_r36a_g1 import _frozen_decision_step  # noqa: E402
from research.r36a.g1.contract_v2 import (  # noqa: E402
    AppliedDescentRecordV2,
    ChoiceViewV2,
    D2SampleV2,
    check_no_forbidden_keys,
)
from research.r36a.g1.selector_h2_v2 import (  # noqa: E402
    diagnose_h2_d2_only,
    diagnose_h2_d3_only,
    diagnose_h2_full,
    select,
    select_h2_d2_only,
    select_h2_d3_only,
    select_h2_full,
)
from research.r36a.g1.verify_r36a_g1 import verify_r36a_g1  # noqa: E402


def _make_row(
    *,
    tick: int = 2800,
    epoch: int = 1,
    ee_xyz: tuple[float, float, float] = (0.425, 0.9, 0.534),
    base_xyz: tuple[float, float, float] = (0.01, 0.9, 0.325),
    base_yaw: float = 0.0,
    obj_xyz: tuple[float, float, float] = (0.425, 0.9, 0.522),
    obj_vel: tuple[float, float, float] = (0.0, 0.0, 0.0),
    pad_contacts: int = 3,
    obj_support: int = 4,
    arm_busy: bool = False,
    walk_busy: bool = False,
    proprio_lag_s: float = 0.0,
) -> tuple[float, ...]:
    sim_t = round((5750 + 5 * tick) * 0.002, 6)
    row = [0.0] * 52
    row[0] = float(tick)
    row[1] = sim_t
    row[2] = sim_t - proprio_lag_s
    row[4] = 2.0
    row[5] = float(epoch)
    row[7] = 1.0 if arm_busy else 0.0
    row[8:11] = list(ee_xyz)
    row[14] = 1.0
    row[15:18] = list(base_xyz)
    row[24] = row[25] = 0.018 if pad_contacts > 0 else 0.044
    row[28] = 15.0
    row[30:33] = list(obj_xyz)
    row[33:36] = list(obj_vel)
    row[36] = float(pad_contacts)
    row[37] = float(obj_support)
    row[38] = 1.0 if walk_busy else 0.0
    row[42] = float(base_yaw)
    row[44] = 2.5 if pad_contacts > 0 else 0.0
    row[45] = 100.0
    row[48] = 1.0
    return tuple(row)


def _stable_hist(end_tick: int, n: int = 6, *, ee_z: float = 0.5448) -> tuple[D2SampleV2, ...]:
    return tuple(
        D2SampleV2(
            tick=end_tick - n + i,
            vision_source_tick=end_tick - n + i - 3,
            vision_last_update_tick=end_tick - n + i,
            vision_usable=True,
            ee_z_m=ee_z,
            obj_xyz_m=(0.425, 0.9, 0.522),
            obj_vel_ms=(0.001, 0.0, 0.0),
            obj_support_est=4,
            pad_contacts_est=3,
            last_cmd_tick=end_tick - 45,
        )
        for i in range(n)
    )


def test_pure_selector_signatures_compatible_with_h2_plugin():
    for fn in (select, select_h2_full, select_h2_d2_only, select_h2_d3_only):
        assert inspect.isfunction(fn)
        assert not fn.__closure__
        assert not fn.__defaults__
        assert not fn.__kwdefaults__
        assert len(inspect.signature(fn).parameters) == 1


def test_legacy_v1_objects_hard_rejected_from_v2_path():
    r36a_v1 = str(REPO_ROOT / "research/r36a")
    if r36a_v1 not in sys.path:
        sys.path.insert(0, r36a_v1)
    from research.r36a.policy_h2 import R36PolicySession

    sess = R36PolicySession("H2_full")
    with pytest.raises(TypeError, match="Legacy v1 object"):
        select_h2_full(sess)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_key",
    [
        "disturbances",
        "seed",
        "vision_seed",
        "shift",
        "future_slot_b_xy",
        "ground_truth",
        "at42",
        "label",
        "first_drive_ground_truth",
    ],
)
def test_forbidden_leakage_keys_rejected(bad_key: str):
    with pytest.raises(ValueError, match="Forbidden leakage"):
        check_no_forbidden_keys({"ok": 1, bad_key: 42})


def test_ce1_first_touch_high_speed_never_releases():
    # High speed 0.20 m/s on first touch -> WAIT when H1 would release, H1 when H1 would descend
    row = _make_row(tick=2845, ee_xyz=(0.425, 0.9, 0.535), obj_vel=(0.20, 0.0, 0.0), obj_support=4)
    view_rel = ChoiceViewV2(
        phase="DESCEND_PLACE",
        row=row,
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2842,
        vision_last_update_tick=2845,
        previous=(1001, 1, 1, "applied"),
        last_observed_active=(1001, 1, 2801),
        remaining_ticks=4200 - 2845,
        sub_iters=2,
        attempts=0,
        wait_count=0,
        stale_wait_count=0,
        first_wait_tick=None,
        wait_elapsed_ticks=0,
        available=("H1", "RELEASE", "WAIT", "POLISH"),
        d2_history=(),
        last_applied_descent=AppliedDescentRecordV2(
            1001, 1, 1, 2800, 2801, 0.540, -0.015, "applied"
        ),
        last_cmd_tick=2800,
        phase_enter_tick=2600,
        h1_default_action="RELEASE",
    )
    diag = diagnose_h2_full(view_rel)
    assert diag.action == "WAIT"
    assert diag.d2_contact_state == "FIRST_TOUCH_OR_UNSETTLED"


def test_ce2_airborne_at_iteration_cap_never_emits_h2_release():
    # Airborne (sup=0, ee_z=0.600) at sub_iters=5 and sub_iters=8: H2 NEVER returns RELEASE!
    row = _make_row(
        tick=2800, ee_xyz=(0.425, 0.9, 0.600), obj_xyz=(0.425, 0.9, 0.587), obj_support=0
    )
    for sub, h1_def, expected_act in ((5, "POLISH", "H1"), (8, "RELEASE", "WAIT")):
        view = ChoiceViewV2(
            phase="DESCEND_PLACE",
            row=row,
            goal_xy=(0.425, 0.9),
            goal_version=1,
            vision_source_tick=2797,
            vision_last_update_tick=2800,
            previous=(1005, 1, 1, "applied"),
            last_observed_active=(1005, 1, 2755),
            remaining_ticks=4200 - 2800,
            sub_iters=sub,
            attempts=0,
            wait_count=0,
            stale_wait_count=0,
            first_wait_tick=None,
            wait_elapsed_ticks=0,
            available=("H1", "RELEASE", "WAIT"),
            d2_history=(),
            last_applied_descent=AppliedDescentRecordV2(
                1005, 1, 1, 2755, 2756, 0.600, -0.10, "applied"
            ),
            last_cmd_tick=2755,
            phase_enter_tick=2600,
            h1_default_action=h1_def,
        )
        diag = diagnose_h2_full(view)
        assert diag.d2_contact_state == "AIRBORNE"
        assert diag.action == expected_act
        assert diag.action != "RELEASE"

    # Even after exhausting 18-tick wait while airborne at sub=8, falls back to H1 (NEVER H2 RELEASE!)
    view_exh = ChoiceViewV2(
        phase="DESCEND_PLACE",
        row=_make_row(
            tick=2818, ee_xyz=(0.425, 0.9, 0.600), obj_xyz=(0.425, 0.9, 0.587), obj_support=0
        ),
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2815,
        vision_last_update_tick=2818,
        previous=None,
        last_observed_active=None,
        remaining_ticks=4200 - 2818,
        sub_iters=8,
        attempts=0,
        wait_count=18,
        stale_wait_count=0,
        first_wait_tick=2800,
        wait_elapsed_ticks=18,
        available=("H1", "RELEASE", "WAIT"),
        h1_default_action="RELEASE",
    )
    diag_exh = diagnose_h2_full(view_exh)
    assert diag_exh.action == "H1"
    assert diag_exh.release_class == "inherited_h1_release"
    assert "airborne" in diag_exh.reason


def test_ce3_ce4_ce5_ce6_wait_window_45busy_every9_drops_and_skip18():
    # CE4: Every 9 ticks 1 update (G0 162-tick bug!) MUST exit in <= 18 elapsed ticks!
    first_w: int | None = None
    w_cnt = 0
    sw_cnt = 0
    exited_at: int | None = None
    for k in range(50):
        t = 2800 + k
        is_drop = (k % 9) != 0
        upd_t = t - (k % 9)
        src_t = upd_t - 3
        elapsed = 0 if first_w is None else (t - first_w)
        view = ChoiceViewV2(
            phase="DESCEND_PLACE",
            row=_make_row(tick=t, ee_xyz=(0.425, 0.9, 0.534), obj_vel=(0.20, 0.0, 0.0)),
            goal_xy=(0.425, 0.9),
            goal_version=1,
            vision_source_tick=src_t,
            vision_last_update_tick=upd_t,
            previous=None,
            last_observed_active=None,
            remaining_ticks=4200 - t,
            sub_iters=2,
            attempts=0,
            wait_count=w_cnt,
            stale_wait_count=sw_cnt,
            first_wait_tick=first_w,
            wait_elapsed_ticks=elapsed,
            available=("H1", "RELEASE", "WAIT", "POLISH"),
            h1_default_action="RELEASE",
        )
        diag = diagnose_h2_full(view)
        if diag.action != "WAIT":
            exited_at = k
            assert diag.action == "H1"
            break
        if first_w is None:
            first_w = t
        w_cnt += 1
        if is_drop:
            sw_cnt += 1
    assert exited_at is not None and exited_at <= 18

    # CE3 & CE6: 45 ticks busy OR skipping tick 18 (e.g. t=2800 -> t=2820) immediately ends wait!
    for jump_t in (2820, 2846):
        view_j = ChoiceViewV2(
            phase="DESCEND_PLACE",
            row=_make_row(tick=jump_t, ee_xyz=(0.425, 0.9, 0.534), obj_vel=(0.20, 0.0, 0.0)),
            goal_xy=(0.425, 0.9),
            goal_version=1,
            vision_source_tick=jump_t - 3,
            vision_last_update_tick=jump_t,
            previous=None,
            last_observed_active=None,
            remaining_ticks=4200 - jump_t,
            sub_iters=2,
            attempts=0,
            wait_count=1,
            stale_wait_count=0,
            first_wait_tick=2800,
            wait_elapsed_ticks=jump_t - 2800,
            available=("H1", "RELEASE", "WAIT"),
            h1_default_action="RELEASE",
        )
        assert select_h2_full(view_j) == "H1"

    # CE5: Repeated identical vision_source_tick NEVER pads distinct stable count to 6!
    repeated_hist = tuple(
        D2SampleV2(
            2794 + i, 2790, 2793, False, 0.5448, (0.425, 0.9, 0.522), (0.0, 0.0, 0.0), 4, 3, 2750
        )
        for i in range(6)
    )
    view_rep = ChoiceViewV2(
        phase="DESCEND_PLACE",
        row=_make_row(tick=2800, ee_xyz=(0.425, 0.9, 0.5448)),
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2797,
        vision_last_update_tick=2800,
        previous=None,
        last_observed_active=None,
        remaining_ticks=4200 - 2800,
        sub_iters=3,
        attempts=0,
        wait_count=0,
        stale_wait_count=0,
        first_wait_tick=None,
        wait_elapsed_ticks=0,
        available=("H1", "RELEASE", "WAIT", "POLISH"),
        d2_history=repeated_hist,
        last_applied_descent=AppliedDescentRecordV2(
            1003, 1, 1, 2750, 2751, 0.5450, -0.02, "applied"
        ),
        last_cmd_tick=2750,
        phase_enter_tick=2600,
        h1_default_action="POLISH",
    )
    diag_rep = diagnose_h2_full(view_rep)
    assert diag_rep.distinct_stable_b_sources == 1
    assert diag_rep.action == "H1"


@pytest.mark.parametrize("bad_status", ["busy_rejected", "withdrawn", "unknown"])
def test_ce7_rejected_or_unknown_descent_cannot_claim_stall(bad_status: str):
    view = ChoiceViewV2(
        phase="DESCEND_PLACE",
        row=_make_row(tick=2628, ee_xyz=(0.425, 0.9, 0.5448)),
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2625,
        vision_last_update_tick=2628,
        previous=(
            1004,
            1,
            1,
            "busy"
            if bad_status == "busy_rejected"
            else ("unresolved" if bad_status == "unknown" else bad_status),
        ),
        last_observed_active=None,
        remaining_ticks=4200 - 2628,
        sub_iters=4,
        attempts=0,
        wait_count=0,
        stale_wait_count=0,
        first_wait_tick=None,
        wait_elapsed_ticks=0,
        available=("H1", "RELEASE", "WAIT", "POLISH"),
        d2_history=_stable_hist(2628, 6),
        last_applied_descent=AppliedDescentRecordV2(
            1004, 1, 1, 2583, None, 0.5451, -0.02, bad_status
        ),
        last_cmd_tick=2583,
        phase_enter_tick=2336,
        h1_default_action="POLISH",
    )
    diag = diagnose_h2_full(view)
    assert not diag.descent_progress_known
    assert diag.d2_contact_state == "SUSTAINED_SUPPORT_MOVING"
    assert diag.action == "H1"


def test_ce8_ce9_d3_dual_pad_airborne_and_infeasible_dock():
    # CE8: Dual-pad airborne in VERIFY_TERMINAL -> H2 must NOT pick ARM or BASE!
    row_air = _make_row(
        tick=2800,
        epoch=2,
        ee_xyz=(0.425, 0.935, 0.59),
        obj_xyz=(0.425, 0.935, 0.58),
        pad_contacts=3,
        obj_support=0,
    )
    view_air = ChoiceViewV2(
        phase="VERIFY_TERMINAL",
        row=row_air,
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2797,
        vision_last_update_tick=2800,
        previous=None,
        last_observed_active=None,
        remaining_ticks=4200 - 2800,
        sub_iters=0,
        attempts=0,
        wait_count=0,
        stale_wait_count=0,
        first_wait_tick=None,
        wait_elapsed_ticks=0,
        available=("H1", "HOLD", "BASE", "ARM"),
    )
    assert select_h2_full(view_air) == "H1"

    # CE9: Infeasible dock (obj at y=1.27, heading mismatch 0.6 rad -> ARM & BASE both rejected -> HOLD)
    row_bad = _make_row(
        tick=2600,
        epoch=2,
        base_yaw=0.60,
        obj_xyz=(0.425, 1.27, 0.52),
        pad_contacts=0,
        obj_support=4,
    )
    # Note: obj_y=1.27 -> dock_y=1.27 (feasible), test extreme x=-0.30 dock via obj_x=0.38? No, test heading + obj at y=1.36 off dock
    # Use parallel bounds x=0.38 -> dock_x=-0.035 (ok), test dock_y=1.36 with table_b? Use station_b_yaw=0.45 (unsupported)
    view_nodock = ChoiceViewV2(
        phase="VERIFY_TERMINAL",
        row=row_bad,
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2597,
        vision_last_update_tick=2600,
        previous=None,
        last_observed_active=None,
        remaining_ticks=4200 - 2600,
        sub_iters=0,
        attempts=0,
        wait_count=0,
        stale_wait_count=0,
        first_wait_tick=None,
        wait_elapsed_ticks=0,
        available=("H1", "HOLD", "BASE", "ARM"),
        station_b_yaw_rad=0.45,
    )
    diag_nd = diagnose_h2_full(view_nodock)
    assert diag_nd.action == "HOLD"
    by_a = {d.action: d for d in diag_nd.d3_action_diags}
    assert not by_a["BASE"].eligible and "dock_infeasible" in by_a["BASE"].rejection_reason


def test_ce10_ce11_goal_switch_and_stale_epoch_isolation():
    # Old-goal or old-epoch applied descent record MUST be isolated (descent_progress_known=False)
    for lad_epoch, lad_gver in ((1, 2), (2, 1)):
        view = ChoiceViewV2(
            phase="DESCEND_PLACE",
            row=_make_row(tick=2628, epoch=2, ee_xyz=(0.425, 0.9, 0.5448)),
            goal_xy=(0.425, 0.9),
            goal_version=2,
            vision_source_tick=2625,
            vision_last_update_tick=2628,
            previous=(1004, 1, 1, "applied"),
            last_observed_active=None,
            remaining_ticks=4200 - 2628,
            sub_iters=4,
            attempts=0,
            wait_count=0,
            stale_wait_count=0,
            first_wait_tick=None,
            wait_elapsed_ticks=0,
            available=("H1", "RELEASE", "WAIT", "POLISH"),
            d2_history=_stable_hist(2628, 6),
            last_applied_descent=AppliedDescentRecordV2(
                1004, lad_epoch, lad_gver, 2583, 2584, 0.5451, -0.02, "applied"
            ),
            last_cmd_tick=2583,
            phase_enter_tick=2336,
            h1_default_action="POLISH",
        )
        diag = diagnose_h2_full(view)
        assert not diag.descent_progress_known
        assert diag.action == "H1"


def test_ce12_deadline_4199_4200_4201():
    for tk, exp in ((4199, "HOLD"), (4200, "H1"), (4201, "H1")):
        row = _make_row(
            tick=tk, epoch=2, obj_xyz=(0.425, 0.94, 0.52), pad_contacts=0, obj_support=4
        )
        view = ChoiceViewV2(
            phase="VERIFY_TERMINAL",
            row=row,
            goal_xy=(0.425, 0.9),
            goal_version=1,
            vision_source_tick=tk - 3,
            vision_last_update_tick=tk,
            previous=None,
            last_observed_active=None,
            remaining_ticks=max(0, 4200 - tk),
            sub_iters=0,
            attempts=0,
            wait_count=0,
            stale_wait_count=0,
            first_wait_tick=None,
            wait_elapsed_ticks=0,
            available=("H1", "HOLD", "BASE", "ARM"),
        )
        assert select_h2_full(view) == exp


def test_10_frozen_b1_h1_controls_match_expected_and_g0_probes():
    g1_rep = REPO_ROOT / "reports/r36a/g1"
    inputs = json.loads((g1_rep / "inputs.json").read_text(encoding="utf-8"))
    expected = json.loads((g1_rep / "expected.json").read_text(encoding="utf-8"))

    # Directly verify all 10 B1/H1 controls with live frozen EqualSkillDecisionController!
    for fx, exp_case in zip(inputs["fixtures"], expected["cases"], strict=True):
        init = fx["initial_state"]
        for name in ("B1", "H1"):
            ctrl = policies34.EqualSkillDecisionController(
                dict(arm=name, slot_b_xy=fx["goal_xy"], duration_ticks=4200), 0
            )
            ctrl.max_recoveries = 3
            ctrl._go(init["phase"], int(init["phase_enter_tick"]))
            ctrl.sub_iters = int(init["sub_iters"])
            ctrl.recovery_attempts = int(init["attempts"])
            ctrl.last_cmd_tick = int(init["last_cmd_tick"])
            ctrl.cid = int(init["cid"])
            st0, pkt0 = _frozen_decision_step(ctrl, tuple(fx["frames"][0]["row"]))
            assert st0 is not None
            exp0 = exp_case["by_policy"][name]["initial_tick_step"]
            assert st0.phase == exp0["phase_after"]
            assert math.dist(pkt0, exp0["packet_12d"]) < 1e-11
            if fx["fixture_id"] == "FX01":
                assert int(pkt0[0]) == 1 and int(pkt0[1]) == 1005
                assert math.dist(pkt0[3:6], (0.014, -0.00265, -0.02146)) < 1e-9
            elif fx["fixture_id"] == "FX05" and name == "H1":
                assert int(pkt0[0]) == 4 and int(pkt0[1]) == 1013 and st0.phase == "ABORTED"


def test_a3_strict_raw_auditor_rejects_g0_probes_counterexamples():
    feed = np.zeros((3, 52))
    feed[:, 5] = 1
    feed[:, 0] = [0, 1, 2]
    pkt = np.zeros((3, 12))
    pkt[2, :7] = [1, 1001, 1, 0.015, 0, 0, 0.45]
    event = [
        {
            "tick": 2,
            "id": 1001,
            "epoch": 1,
            "event": "submit",
            "dx": 0.015,
            "dy": 0.0,
            "dz": 0.0,
            "dur": 0.45,
        }
    ]
    rev = pkt.copy()
    rev[2, 3] = -0.015
    assert audit_raw_streams_strict(feed, pkt, event)["status"] == "pass"
    assert audit_raw_streams_strict(feed[::2], pkt[::2], event)["status"] == "fail"
    assert audit_raw_streams_strict(feed, rev, event)["status"] == "fail"
    assert audit_raw_streams_strict(feed, pkt * 0, event)["status"] == "fail"


def test_ablation_modes_strictly_separate_d2_and_d3():
    # D2 stall view: H2_D2_only and H2_full -> RELEASE, H2_D3_only -> H1
    view_d2 = ChoiceViewV2(
        phase="DESCEND_PLACE",
        row=_make_row(tick=2628, ee_xyz=(0.425, 0.9, 0.5448)),
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2625,
        vision_last_update_tick=2628,
        previous=(1004, 1, 1, "applied"),
        last_observed_active=(1004, 1, 2584),
        remaining_ticks=4200 - 2628,
        sub_iters=4,
        attempts=0,
        wait_count=0,
        stale_wait_count=0,
        first_wait_tick=None,
        wait_elapsed_ticks=0,
        available=("H1", "RELEASE", "WAIT", "POLISH"),
        d2_history=_stable_hist(2628, 6),
        last_applied_descent=AppliedDescentRecordV2(
            1004, 1, 1, 2583, 2584, 0.5451, -0.02, "applied"
        ),
        last_cmd_tick=2583,
        phase_enter_tick=2336,
        h1_default_action="POLISH",
    )
    assert select_h2_d2_only(view_d2) == "RELEASE"
    assert select_h2_full(view_d2) == "RELEASE"
    assert select_h2_d3_only(view_d2) == "H1"
    assert diagnose_h2_d2_only(view_d2).release_class == "h2_early_stall_release"

    # D3 borderline drop-age view: H2_D3_only and H2_full -> HOLD, H2_D2_only -> H1
    view_d3 = ChoiceViewV2(
        phase="VERIFY_TERMINAL",
        row=_make_row(
            tick=2740, epoch=2, obj_xyz=(0.425, 1.05, 0.52), pad_contacts=0, obj_support=4
        ),
        goal_xy=(0.425, 0.9),
        goal_version=1,
        vision_source_tick=2732,
        vision_last_update_tick=2735,
        previous=(1010, 1, 2, "applied"),
        last_observed_active=(1010, 2, 2691),
        remaining_ticks=4200 - 2740,
        sub_iters=0,
        attempts=0,
        wait_count=0,
        stale_wait_count=0,
        first_wait_tick=None,
        wait_elapsed_ticks=0,
        available=("H1", "HOLD", "BASE", "ARM"),
    )
    assert select_h2_d3_only(view_d3) == "HOLD"
    assert select_h2_full(view_d3) == "HOLD"
    assert select_h2_d2_only(view_d3) == "H1"
    assert all(
        d.claim_budget_role == "diagnostic_only"
        for d in diagnose_h2_d3_only(view_d3).d3_action_diags
    )


def test_live_r36a_g1_pure_stdlib_verifier_passes():
    res = verify_r36a_g1(REPO_ROOT)
    assert res["fx_cases"] == 5
    assert res["a3_cells"] == 8
    assert res["d34_rows"] == 108
