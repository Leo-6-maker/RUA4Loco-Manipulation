"""Comprehensive A-PRE CPU verification suite (R35-A2 pre-decision prefix screening).

Covers EVERY A-PRE requirement in `docs/plans/R35A_SCREEN.md`:
  1. Historical R34 prefix replay parity (`C34_F4_switch_plus_nudge_s0_H1` with live D4 switch &
     `C34_F7_late_time_infeasible_b_s0_H1` without switch when host R34 archives exist, PLUS
     deterministic synthetic multi-phase replay that runs everywhere in CI).
  2. ALL 16 switching A2 candidates (`slot_shift_tick >= 0`) across:
     - `slot_shift_tick - 1`, `slot_shift_tick`, `slot_shift_tick + 1`;
     - `WALK_EXEC` carry inside corridor (`x <= -0.005`) -> `in_corridor_redirect` & outside
       corridor (`x > -0.005`) -> `cancel_and_rebuild` (`OP_CANCEL`);
     - other phases (`LIFT`, `PRE_GRASP`);
     - `PRE_PLACE` idle & busy (`arm_busy=True` -> `OP_CANCEL` + `CHECK_ALIGN_B`);
     - `DESCEND_PLACE` idle & busy (`arm_busy=True` -> `OP_CANCEL` + `CHECK_ALIGN_B`);
     - bit-for-bit equality against frozen `research/r34/policies34.py` (`EqualSkillDecisionController("H1")`)
       on effective target, phase, command bytes, `cid`, `epoch`, and `D4` events;
     - independent judge `reconstruct_effective_slot_b_xy` agreement.
  3. ALL 20 non-switching A2 candidates (`slot_shift_tick < 0`): never switch across all phases,
     exact parity with frozen `policies34.py`.
  4. Shared immutable pre-decision hook in `VERIFY_TERMINAL`:
     - Both permit (`in_domain`) and veto (`out_of_domain`) sides use the single shared hook;
     - Post-capture mutation of `trace`, `walk_wps`, `grasp_xy`, `place_xy`, `decisions`, `cid`,
       `phase` NEVER changes `fork_snapshot_bytes` or reload SHA-256;
     - Closed integer `fork_tick` boundaries (`3121`, `3120`, `3001`, `3000`, `2801`, `2800`, `2651`, `2650`);
     - `yaw_only_mismatch` logged separately, never admitted to any of the 6 cells;
     - `feet_mask != 15`, `pad_contacts != 0`, `recovery_attempts >= 2` properly rejected;
     - `prefix_screen_mode=True` emits ONLY protective `OP_RELEASE`, zero recovery commands!
  5. Strict `4199 / 4200 / 4201` deadline freeze boundaries.
  6. ALL 6 launch-guard refusals in `screen_a2.check_a_pre_launch_guards` + clean positive pass,
     plus `verify_a2_screen.py` pure-stdlib verifier tests (clean + tampered/invalid).
"""

from __future__ import annotations

import csv

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
R34_DIR = REPO_ROOT / "research/r34"
R35A_DIR = REPO_ROOT / "research/r35a"
A2_DIR = R35A_DIR / "a2"

for _p in (R34_DIR, R35A_DIR, A2_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from common35a import CMD_STRUCT  # noqa: E402
from policies34 import EqualSkillDecisionController  # noqa: E402
from policy_a2 import (  # noqa: E402
    A2PrefixScreenController,
    classify_a2_time_bin,
    reconstruct_effective_slot_b_xy,
)
from screen_a2 import (  # noqa: E402
    LaunchGuardError,
    _run_single_prefix_candidate,
    check_a_pre_launch_guards,
)
from verify_a2_screen import verify_a2_screen_reports, verify_a_pre_lock  # noqa: E402

CANDIDATES_DOC = json.loads((R35A_DIR / "a2_candidates.json").read_text(encoding="utf-8"))
ALL_CANDIDATES: list[dict[str, Any]] = CANDIDATES_DOC["candidates"]
SWITCHING_CANDIDATES = [
    c for c in ALL_CANDIDATES if int(c["public_task"].get("slot_shift_tick", -1)) >= 0
]
NON_SWITCHING_CANDIDATES = [
    c for c in ALL_CANDIDATES if int(c["public_task"].get("slot_shift_tick", -1)) < 0
]

R34_ORACLE_ROOT = Path.home() / "projects/rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_oracle"


def _make_feed(
    *,
    tick: int,
    sim_t: float | None = None,
    obs_t: float | None = None,
    mode: int = 2,
    epoch: int = 1,
    active_cmd_id: int = 0,
    arm_busy: bool = False,
    ee: tuple[float, float, float] = (0.425, 0.90, 0.625),
    base_pos: tuple[float, float, float] = (0.0, 0.90, 0.34),
    base_yaw: float = 0.0,
    grip_q: tuple[float, float] = (0.044, 0.044),
    feet: int = 15,
    safety_stopped: bool = False,
    obj_pos: tuple[float, float, float] = (0.425, 0.96, 0.522),
    obj_vel: tuple[float, float, float] = (0.0, 0.0, 0.0),
    pad_contacts: int = 0,
    obj_support: int = 4,
    walk_busy: bool = False,
    loco_settled_steps: int = 100,
    obj_quat_wxyz: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0),
) -> tuple[float, ...]:
    st = float(tick) * 0.01 if sim_t is None else float(sim_t)
    ot = st if obs_t is None else float(obs_t)
    arr = [0.0] * 52
    arr[0] = float(tick)
    arr[1] = st
    arr[2] = ot
    arr[3] = float(tick * 10_000_000)
    arr[4] = float(mode)
    arr[5] = float(epoch)
    arr[6] = float(active_cmd_id)
    arr[7] = 1.0 if arm_busy else 0.0
    arr[8:11] = [float(x) for x in ee]
    arr[11:15] = [0.0, 0.0, 0.0, 1.0]
    arr[15:18] = [float(x) for x in base_pos]
    arr[24:26] = [float(x) for x in grip_q]
    arr[28] = float(feet)
    arr[29] = 1.0 if safety_stopped else 0.0
    arr[30:33] = [float(x) for x in obj_pos]
    arr[33:36] = [float(x) for x in obj_vel]
    arr[36] = float(pad_contacts)
    arr[37] = float(obj_support)
    arr[38] = 1.0 if walk_busy else 0.0
    arr[42] = float(base_yaw)
    arr[45] = float(loco_settled_steps)
    arr[48:52] = [float(x) for x in obj_quat_wxyz]
    return tuple(arr)


def _quat_wxyz_to_yaw(q: np.ndarray) -> float:
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def _reconstruct_r34_feed_stream(run_dir: Path, max_tick: int) -> list[tuple[float, ...]]:
    """Build deterministic 100 Hz feed stream directly from archived R34 states.bin + markers.csv + events.csv."""
    origin_step = None
    for ln in (run_dir / "markers.csv").read_text(encoding="utf-8").splitlines()[1:]:
        parts = ln.split(",")
        if len(parts) >= 3 and parts[2] == "origin":
            origin_step = int(parts[0])
            break
    assert origin_step is not None

    events_by_tick: dict[int, list[dict[str, str]]] = {}
    with (run_dir / "events.csv").open(encoding="utf-8", newline="") as f:
        for ev in csv.DictReader(f):
            tk = int(ev["tick"])
            events_by_tick.setdefault(tk, []).append(ev)

    st = np.fromfile(run_dir / "states.bin", dtype=np.float64).reshape(-1, 64)
    by_k = {int(round(r[0])): r for r in st}

    rows: list[tuple[float, ...]] = []
    epoch = 1
    arm_end_t = -1.0
    walk_end_t = -1.0
    settled = 100
    for t in range(max_tick + 1):
        k = origin_step + 5 * t
        if k not in by_k:
            break
        s = by_k[k]
        sim_t = float(s[1])
        base_yaw = _quat_wxyz_to_yaw(s[11:15])
        walk_busy = bool(sim_t < walk_end_t) or ((int(round(s[7])) & 8) != 0)
        arm_busy = bool(sim_t < arm_end_t) and not walk_busy
        if walk_busy:
            settled = 0
        else:
            settled = min(500, settled + 5)

        rows.append(
            _make_feed(
                tick=t,
                sim_t=sim_t,
                obs_t=sim_t,
                mode=int(round(s[2])),
                epoch=epoch,
                arm_busy=arm_busy,
                ee=(float(s[15]), float(s[16]), float(s[17])),
                base_pos=(float(s[8]), float(s[9]), float(s[10])),
                base_yaw=base_yaw,
                grip_q=(float(s[45]), float(s[46])),
                feet=int(round(s[4])),
                obj_pos=(float(s[49]), float(s[50]), float(s[51])),
                obj_vel=(float(s[56]), float(s[57]), float(s[58])),
                pad_contacts=int(round(s[59])),
                obj_support=int(round(s[61])),
                walk_busy=walk_busy,
                loco_settled_steps=settled,
                obj_quat_wxyz=(float(s[52]), float(s[53]), float(s[54]), float(s[55])),
            )
        )
        for ev in events_by_tick.get(t, []):
            ename = ev["event"]
            if ename == "submit":
                arm_end_t = sim_t + float(ev["dur"])
            elif ename == "walk":
                walk_end_t = sim_t + float(ev["dur"])
            elif ename in ("cancel", "release"):
                epoch = int(ev["epoch"])
                arm_end_t = -1.0
                walk_end_t = -1.0
    return rows


def _make_pair(
    public_task: dict[str, Any], *, token: int = 77777, prefix_screen_mode: bool = False
) -> tuple[EqualSkillDecisionController, A2PrefixScreenController]:
    base_cfg = {
        "arm": "H1",
        "layout": "parallel_two_station",
        "station_b_yaw": 0.0,
        "duration_ticks": 4200,
        **public_task,
    }
    ref = EqualSkillDecisionController(base_cfg, token)
    a2 = A2PrefixScreenController(
        {**base_cfg, "freeze_task_tick": 4200, "prefix_screen_mode": prefix_screen_mode}, token
    )
    return ref, a2


def _assert_controllers_equal(
    ref: EqualSkillDecisionController,
    a2: A2PrefixScreenController,
    pkt_ref: tuple[float, ...],
    pkt_a2: tuple[float, ...],
    public_task: dict[str, Any],
    tick: int,
) -> None:
    assert CMD_STRUCT.pack(*pkt_ref) == CMD_STRUCT.pack(*pkt_a2), (
        f"Command byte mismatch at tick {tick}: ref={pkt_ref} vs a2={pkt_a2}"
    )
    assert a2.phase == ref.phase, f"Phase mismatch at tick {tick}: {a2.phase} != {ref.phase}"
    assert a2.cid == ref.cid, f"CID mismatch at tick {tick}: {a2.cid} != {ref.cid}"
    assert a2.cancel_count == ref.cancel_count
    assert a2.slot_shifted == ref.slot_shifted
    assert np.allclose(a2.active_slot_b_xy, ref.active_slot_b_xy, atol=1e-12)
    assert np.allclose(a2.place_xy, ref.place_xy, atol=1e-12)
    indep_slot = reconstruct_effective_slot_b_xy(public_task, tick)
    assert np.allclose(a2.active_slot_b_xy, indep_slot, atol=1e-12)
    assert a2.decisions == ref.decisions
    assert a2.trace == ref.trace
    assert len(a2.walk_wps) == len(ref.walk_wps)
    for (p1, y1), (p2, y2) in zip(a2.walk_wps, ref.walk_wps, strict=True):
        assert np.allclose(p1, p2, atol=1e-12)
        assert math.isclose(y1, y2, abs_tol=1e-12)


# ---------------------------------------------------------------------------
# 1. Historical R34 Prefix Replay Parity (real stored archives + portable CI)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("run_name", "max_tick", "expect_d4"),
    [
        ("C34_F4_switch_plus_nudge_s0_H1", 2100, True),
        ("C34_F7_late_time_infeasible_b_s0_H1", 3200, False),
        ("C34_F2_borderline_offset_nudge_s0_H1", 2100, False),
    ],
)
def test_historical_r34_prefix_replay_parity(run_name: str, max_tick: int, expect_d4: bool) -> None:
    """Replay archived R34 oracle prefixes tick-by-tick comparing A2 controller vs frozen policies34 H1."""
    run_dir = R34_ORACLE_ROOT / run_name
    if not (run_dir / "states.bin").is_file():
        pytest.skip(f"Host R34 archive not present in CI: {run_dir}")

    scen = json.loads((run_dir / "scenario.json").read_text(encoding="utf-8"))
    pub_task = scen["public_task"]
    stream = _reconstruct_r34_feed_stream(run_dir, max_tick=max_tick)
    assert len(stream) > 1000

    ref, a2 = _make_pair(pub_task, prefix_screen_mode=False)
    for row in stream:
        tk = int(round(row[0]))
        p_ref = ref.step(row)
        p_a2 = a2.step(row)
        _assert_controllers_equal(ref, a2, p_ref, p_a2, pub_task, tk)

    if expect_d4:
        assert a2.slot_shifted is True
        assert any(d["point"] == "D4_midwalk_switch" for d in a2.decisions)
    else:
        assert a2.slot_shifted is False
        assert not any(d["point"] == "D4_midwalk_switch" for d in a2.decisions)


def test_portable_multiphase_replay_parity_ci() -> None:
    """Deterministic multi-phase replay parity test (runs in CI without host R34 archives)."""
    pub_task = {"slot_b_xy": [0.425, 1.18], "slot_shift_tick": 180, "slot_shift_xy": [0.425, 0.86]}
    ref, a2 = _make_pair(pub_task, prefix_screen_mode=False)

    # Walk through INIT_CHECK_A -> OPEN_GRIP -> PRE_GRASP -> DESCEND_GRASP -> CLOSE_GRIP -> LIFT -> WALK_EXEC (D4!)
    scripted = [
        (0, (0.435, 0.0, 0.522), (0.0, 0.0, 0.34), (0.435, 0.0, 0.610), 0, 1, False),
        (5, (0.435, 0.0, 0.522), (0.0, 0.0, 0.34), (0.435, 0.0, 0.610), 0, 1, False),
        (45, (0.435, 0.0, 0.522), (0.0, 0.0, 0.34), (0.435, 0.0, 0.610), 0, 1, False),
        (55, (0.435, 0.0, 0.522), (0.0, 0.0, 0.34), (0.435, 0.0, 0.531), 0, 1, False),
        (65, (0.435, 0.0, 0.522), (0.0, 0.0, 0.34), (0.435, 0.0, 0.531), 3, 1, False),
        (115, (0.435, 0.0, 0.522), (0.0, 0.0, 0.34), (0.435, 0.0, 0.531), 3, 1, False),
        (150, (0.435, 0.0, 0.625), (0.0, 0.0, 0.34), (0.435, 0.0, 0.625), 3, 0, False),
        # Carrying in transit corridor at x=-0.075 when D4 triggers at tick 180!
        (179, (0.360, 0.40, 0.625), (-0.075, 0.40, 0.34), (0.360, 0.40, 0.625), 3, 0, True),
        (180, (0.360, 0.42, 0.625), (-0.075, 0.42, 0.34), (0.360, 0.42, 0.625), 3, 0, True),
        (181, (0.360, 0.44, 0.625), (-0.075, 0.44, 0.34), (0.360, 0.44, 0.625), 3, 0, True),
    ]
    for tk, obj, bpos, ee, pads, sup, wbusy in scripted:
        row = _make_feed(
            tick=tk,
            obj_pos=obj,
            base_pos=bpos,
            ee=ee,
            pad_contacts=pads,
            obj_support=sup,
            walk_busy=wbusy,
        )
        p_ref = ref.step(row)
        p_a2 = a2.step(row)
        _assert_controllers_equal(ref, a2, p_ref, p_a2, pub_task, tk)

    assert a2.slot_shifted is True
    assert any(
        d["point"] == "D4_midwalk_switch" and d["choice"] == "in_corridor_redirect"
        for d in a2.decisions
    )


# ---------------------------------------------------------------------------
# 2. ALL 16 Switching Candidates & ALL 20 Non-Switching Candidates Parity
# ---------------------------------------------------------------------------


def test_a2_candidate_counts() -> None:
    assert len(ALL_CANDIDATES) == 36
    assert len(SWITCHING_CANDIDATES) == 16
    assert len(NON_SWITCHING_CANDIDATES) == 20


@pytest.mark.parametrize(
    "cand", SWITCHING_CANDIDATES, ids=[c["candidate_id"] for c in SWITCHING_CANDIDATES]
)
@pytest.mark.parametrize(
    "scenario_mode",
    [
        "walk_carry_in_corridor",
        "walk_carry_out_corridor",
        "other_phase_lift",
        "pre_place_idle",
        "pre_place_busy",
        "descend_place_idle",
        "descend_place_busy",
    ],
)
def test_all_16_switching_candidates_exact_d4_parity(
    cand: dict[str, Any], scenario_mode: str
) -> None:
    """Verify every switching candidate across t_s-1, t_s, t_s+1 and every D4 phase/branch vs policies34."""
    pub = cand["public_task"]
    t_s = int(pub["slot_shift_tick"])
    old_slot = [float(x) for x in pub["slot_b_xy"]]
    new_slot = [float(x) for x in pub["slot_shift_xy"]]
    assert old_slot != new_slot

    ref, a2 = _make_pair(pub, prefix_screen_mode=False)

    # Synchronize both controllers to the exact phase immediately prior to t_s - 1
    def _sync_state(ctrl: Any) -> None:
        ctrl.last_cmd_tick = t_s - 20
        ctrl.phase_enter_tick = t_s - 50
        if scenario_mode.startswith("walk_carry"):
            ctrl.phase = "WALK_EXEC"
            ctrl.walk_is_carry = True
            ctrl.walk_dest_phase = "CHECK_ALIGN_B"
            ctrl.walk_wps = [
                (np.array([-0.075, old_slot[1]], dtype=np.float64), 0.0),
                (np.array([0.010, old_slot[1]], dtype=np.float64), 0.0),
            ]
            ctrl.walk_wp_idx = 0
        elif scenario_mode == "other_phase_lift":
            ctrl.phase = "LIFT"
            ctrl.grasp_xy = np.array([0.435, 0.0], dtype=np.float64)
        elif scenario_mode.startswith("pre_place"):
            ctrl.phase = "PRE_PLACE"
            ctrl.place_xy = np.array(old_slot, dtype=np.float64)
        elif scenario_mode.startswith("descend_place"):
            ctrl.phase = "DESCEND_PLACE"
            ctrl.place_xy = np.array(old_slot, dtype=np.float64)

    _sync_state(ref)
    _sync_state(a2)

    if scenario_mode == "walk_carry_in_corridor":
        base_pos = (-0.050, 0.50, 0.34)
        ee_pos = (0.360, 0.50, 0.625)
        obj_pos = (0.360, 0.50, 0.625)
        arm_busy, walk_busy, pads, sup = False, True, 3, 0
    elif scenario_mode == "walk_carry_out_corridor":
        base_pos = (0.010, 0.50, 0.34)
        ee_pos = (0.420, 0.50, 0.625)
        obj_pos = (0.420, 0.50, 0.625)
        arm_busy, walk_busy, pads, sup = False, True, 3, 0
    elif scenario_mode == "other_phase_lift":
        base_pos = (0.0, 0.0, 0.34)
        ee_pos = (0.435, 0.0, 0.580)
        obj_pos = (0.435, 0.0, 0.575)
        arm_busy, walk_busy, pads, sup = True, False, 3, 0
    else:
        base_pos = (0.010, old_slot[1], 0.34)
        ee_pos = (old_slot[0], old_slot[1], 0.570)
        obj_pos = (old_slot[0], old_slot[1], 0.560)
        arm_busy = scenario_mode.endswith("_busy")
        walk_busy, pads, sup = False, 3, 0

    for tk in (t_s - 1, t_s, t_s + 1):
        row = _make_feed(
            tick=tk,
            epoch=3,
            base_pos=base_pos,
            ee=ee_pos,
            obj_pos=obj_pos,
            arm_busy=arm_busy,
            walk_busy=walk_busy,
            pad_contacts=pads,
            obj_support=sup,
        )
        p_ref = ref.step(row)
        p_a2 = a2.step(row)
        _assert_controllers_equal(ref, a2, p_ref, p_a2, pub, tk)

        if tk == t_s - 1:
            assert a2.slot_shifted is False
            assert np.allclose(a2.active_slot_b_xy, old_slot)
        else:
            assert a2.slot_shifted is True
            assert np.allclose(a2.active_slot_b_xy, new_slot)
            if tk == t_s:
                if scenario_mode == "walk_carry_in_corridor":
                    assert any(d["choice"] == "in_corridor_redirect" for d in a2.decisions)
                elif scenario_mode == "walk_carry_out_corridor":
                    assert any(d["choice"] == "cancel_and_rebuild" for d in a2.decisions)
                    assert int(round(p_a2[0])) == 2  # OP_CANCEL
                elif scenario_mode in ("pre_place_busy", "descend_place_busy"):
                    assert int(round(p_a2[0])) == 2  # OP_CANCEL
                    assert a2.phase == "CHECK_ALIGN_B"
                elif scenario_mode in ("pre_place_idle", "descend_place_idle"):
                    assert np.allclose(a2.place_xy, new_slot)
                    assert int(round(p_a2[0])) != 2


@pytest.mark.parametrize(
    "cand", NON_SWITCHING_CANDIDATES, ids=[c["candidate_id"] for c in NON_SWITCHING_CANDIDATES]
)
def test_all_20_non_switching_candidates_never_switch(cand: dict[str, Any]) -> None:
    """Verify none of the 20 non-switching candidates ever trigger a D4 slot switch."""
    pub = cand["public_task"]
    orig_slot = [float(x) for x in pub["slot_b_xy"]]
    ref, a2 = _make_pair(pub, prefix_screen_mode=False)

    for phase, w_carry, arm_busy in [
        ("WALK_EXEC", True, False),
        ("PRE_PLACE", False, True),
        ("DESCEND_PLACE", False, True),
    ]:
        for ctrl in (ref, a2):
            ctrl.phase = phase
            ctrl.walk_is_carry = w_carry
            ctrl.walk_wps = [(np.array([0.010, orig_slot[1]], dtype=np.float64), 0.0)]
            ctrl.walk_wp_idx = 0
            ctrl.last_cmd_tick = 1400
        for tk in (1460, 1580, 1820, 2500):
            row = _make_feed(
                tick=tk,
                base_pos=(-0.050, 0.50, 0.34),
                ee=(0.360, 0.50, 0.625),
                obj_pos=(0.360, 0.50, 0.625),
                arm_busy=arm_busy,
                walk_busy=w_carry,
                pad_contacts=3,
                obj_support=0,
            )
            p_ref = ref.step(row)
            p_a2 = a2.step(row)
            _assert_controllers_equal(ref, a2, p_ref, p_a2, pub, tk)
            assert a2.slot_shifted is False
            assert np.allclose(a2.active_slot_b_xy, orig_slot)
            assert not any(d["point"] == "D4_midwalk_switch" for d in a2.decisions)


# ---------------------------------------------------------------------------
# 3. Shared Immutable Pre-Decision Hook, Time Bins, and yaw_only_mismatch
# ---------------------------------------------------------------------------


def test_closed_integer_fork_tick_bins() -> None:
    assert classify_a2_time_bin(3121) is None
    assert classify_a2_time_bin(3120) == "T1"
    assert classify_a2_time_bin(3001) == "T1"
    assert classify_a2_time_bin(3000) == "T2"
    assert classify_a2_time_bin(2801) == "T2"
    assert classify_a2_time_bin(2800) == "T3"
    assert classify_a2_time_bin(2651) == "T3"
    assert classify_a2_time_bin(2650) is None


@pytest.mark.parametrize(
    (
        "tick",
        "obj_xy",
        "base_yaw",
        "rec_attempts",
        "feet",
        "pads",
        "exp_domain",
        "exp_cell",
        "exp_elig",
        "exp_nat",
    ),
    [
        # Permit ARM side (in_domain) across T1, T2, T3
        (3120, (0.415, 1.00), 0.0, 0, 15, 0, "in_domain", "T1_in", True, "permit_ARM"),
        (3001, (0.415, 1.00), 0.0, 1, 15, 0, "in_domain", "T1_in", True, "permit_ARM"),
        (3000, (0.415, 1.00), 0.0, 0, 15, 0, "in_domain", "T2_in", True, "permit_ARM"),
        (2801, (0.415, 1.00), 0.0, 0, 15, 0, "in_domain", "T2_in", True, "permit_ARM"),
        (2800, (0.415, 1.00), 0.0, 0, 15, 0, "in_domain", "T3_in", True, "permit_ARM"),
        (2651, (0.415, 1.00), 0.0, 0, 15, 0, "in_domain", "T3_in", True, "permit_ARM"),
        # Veto HOLD side (out_of_domain) across T1, T2, T3 (|dy| = 0.20 > 0.165)
        (3100, (0.415, 1.10), 0.0, 0, 15, 0, "out_of_domain", "T1_out", True, "refuse_HOLD"),
        (2900, (0.415, 1.10), 0.0, 0, 15, 0, "out_of_domain", "T2_out", True, "refuse_HOLD"),
        (2700, (0.415, 1.10), 0.0, 0, 15, 0, "out_of_domain", "T3_out", True, "refuse_HOLD"),
        # yaw_only_mismatch: dx=0.415 in [0.36,0.46], dy=0.05 <= 0.165, dyaw=0.45 > 0.35 -> NEVER fills 6 cells!
        (2900, (0.415, 0.95), 0.45, 0, 15, 0, "yaw_only_mismatch", "", False, "permit_BASE"),
        # Out-of-window boundaries
        (3121, (0.415, 1.00), 0.0, 0, 15, 0, "in_domain", "", False, "refuse_HOLD"),
        (2650, (0.415, 1.10), 0.0, 0, 15, 0, "out_of_domain", "", False, "permit_BASE"),
        # Screening attempts >= 2 (still below H1 max_recoveries=3 -> excluded from A2!)
        (2900, (0.415, 1.00), 0.0, 2, 15, 0, "in_domain", "", False, "permit_ARM"),
        # Stance / pad contact failure -> excluded from A2!
        (2900, (0.415, 1.00), 0.0, 0, 7, 0, "in_domain", "", False, "permit_ARM"),
        (2900, (0.415, 1.00), 0.0, 0, 15, 1, "in_domain", "", False, "permit_ARM"),
    ],
)
def test_shared_immutable_pre_decision_hook_and_mutation_resilience(
    tick: int,
    obj_xy: tuple[float, float],
    base_yaw: float,
    rec_attempts: int,
    feet: int,
    pads: int,
    exp_domain: str,
    exp_cell: str,
    exp_elig: bool,
    exp_nat: str,
) -> None:
    """Verify shared pre-decision hook on permit/veto/yaw_only_mismatch & snapshot immutability."""
    ctrl = A2PrefixScreenController(
        {
            "arm": "H1",
            "slot_b_xy": [0.425, 0.85],
            "duration_ticks": 4200,
            "freeze_task_tick": 4200,
            "prefix_screen_mode": True,
        },
        token=12345,
    )
    ctrl.phase = "VERIFY_TERMINAL"
    ctrl.phase_enter_tick = tick - 40
    ctrl.recovery_attempts = rec_attempts
    ctrl.walk_wps = [(np.array([-0.075, 0.85]), 0.0)]
    ctrl.trace.append((tick - 40, "VERIFY_TERMINAL"))
    pre_trace_len = len(ctrl.trace)

    # Rotate obj_xy if base_yaw != 0 so body-frame (dx_b, dy_b) is inside arm box AND cube stays inside table_b_bounds!
    if abs(base_yaw) > 0.01:
        c, s = math.cos(base_yaw), math.sin(base_yaw)
        bx, by = 0.10, 0.90
        ox = bx + c * 0.415 - s * 0.05
        oy = by + s * 0.415 + c * 0.05
        base_pos = (bx, by, 0.34)
        obj_pos = (ox, oy, 0.522)
    else:
        base_pos = (0.0, 0.90, 0.34)
        obj_pos = (obj_xy[0], obj_xy[1], 0.522)

    row = _make_feed(
        tick=tick,
        base_pos=base_pos,
        base_yaw=base_yaw,
        obj_pos=obj_pos,
        obj_vel=(0.0, 0.0, 0.0),
        obj_support=4,
        pad_contacts=pads,
        feet=feet,
    )
    pkt = ctrl.step(row)

    # 1. Must emit ONLY protective OP_RELEASE (op == 4) — ZERO recovery actions!
    assert int(round(pkt[0])) == 4
    assert ctrl.phase == "PREFIX_SCREEN_STOPPED"
    assert ctrl.decision_point_reached is True
    assert ctrl.fork_tick_actual == tick
    assert ctrl.fork_snapshot_bytes is not None
    assert ctrl.fork_snapshot_sha256 is not None
    assert ctrl.fork_record is not None

    # 2. Classification checks
    fr = ctrl.fork_record
    assert fr["domain_class"] == exp_domain
    assert fr["true_stratum_cell"] == exp_cell
    assert fr["eligible_for_a2"] is exp_elig
    assert fr["h1_natural_action"] == exp_nat

    # 3. Captured snapshot contains PRE-DECISION trace (before PREFIX_SCREEN_STOPPED!) & walk_wps
    snap_before = json.loads(ctrl.fork_snapshot_bytes.decode("utf-8"))
    assert snap_before["phase"] == "VERIFY_TERMINAL"
    assert len(snap_before["trace"]) == pre_trace_len
    assert snap_before["trace"][-1][1] == "VERIFY_TERMINAL"
    assert snap_before["walk_wps"] == [[[-0.075, 0.85], 0.0]]
    orig_bytes = ctrl.fork_snapshot_bytes
    orig_sha = ctrl.fork_snapshot_sha256

    # 4. Mutate EVERY mutable field on controller after capture -> captured bytes & SHA MUST NOT CHANGE!
    ctrl.trace.append((tick + 99, "CORRUPTED_MUTATION"))
    ctrl.walk_wps.clear()
    ctrl.grasp_xy[:] = 999.0
    ctrl.place_xy[:] = -999.0
    ctrl.decisions.append({"tick": 9999, "point": "MUTATED", "choice": "BAD"})
    ctrl.cid += 500
    ctrl.phase = "MUTATED"

    assert ctrl.fork_snapshot_bytes == orig_bytes
    assert hashlib.sha256(ctrl.fork_snapshot_bytes).hexdigest() == orig_sha


# ---------------------------------------------------------------------------
# 4. Strict 4199 / 4200 / 4201 Freeze Boundaries
# ---------------------------------------------------------------------------


def test_freeze_boundary_4199_4200_4201() -> None:
    """Active cmd allowed & audited at 4199; blocked at 4200; read-only claim allowed at 4200, denied at 4201."""
    # (a) 4199 allows active MOVE_ARM and logs in boundary_4199_cmds
    c4199 = A2PrefixScreenController(
        {"arm": "H1", "slot_b_xy": [0.425, 0.90], "freeze_task_tick": 4200}, token=1
    )
    c4199.phase = "PRE_PLACE"
    c4199.place_xy = np.array([0.425, 0.90])
    c4199.last_cmd_tick = 4180
    p4199 = c4199.step(_make_feed(tick=4199, ee=(0.35, 0.90, 0.61)))
    assert int(round(p4199[0])) == 1  # OP_MOVE_ARM emitted at 4199
    assert len(c4199.boundary_4199_cmds) == 1
    assert c4199.boundary_4199_cmds[0]["tick"] == 4199

    # (b) 4200 blocks active MOVE_ARM -> NOOP
    c4200_act = A2PrefixScreenController(
        {"arm": "H1", "slot_b_xy": [0.425, 0.90], "freeze_task_tick": 4200}, token=1
    )
    c4200_act.phase = "PRE_PLACE"
    c4200_act.place_xy = np.array([0.425, 0.90])
    c4200_act.last_cmd_tick = 4180
    p4200_act = c4200_act.step(_make_feed(tick=4200, ee=(0.35, 0.90, 0.61)))
    assert int(round(p4200_act[0])) == 0  # NOOP
    assert c4200_act.tick4200_blocked_local >= 1

    # (c) 4200 allows read-only VERIFY_TERMINAL placed_ok claim!
    c4200_claim = A2PrefixScreenController(
        {"arm": "H1", "slot_b_xy": [0.425, 0.90], "freeze_task_tick": 4200}, token=1
    )
    c4200_claim.phase = "VERIFY_TERMINAL"
    c4200_claim.phase_enter_tick = 4150
    p4200_claim = c4200_claim.step(
        _make_feed(tick=4200, obj_pos=(0.425, 0.90, 0.522), obj_vel=(0.0, 0.0, 0.0), obj_support=4)
    )
    assert int(round(p4200_claim[0])) == 0
    assert c4200_claim.claimed_success is True
    assert c4200_claim.done_tick == 4200

    # (d) 4200 allows protective OP_RELEASE on floor drop!
    c4200_prot = A2PrefixScreenController(
        {"arm": "H1", "slot_b_xy": [0.425, 0.90], "freeze_task_tick": 4200}, token=1
    )
    c4200_prot.phase = "VERIFY_TERMINAL"
    c4200_prot.phase_enter_tick = 4150
    p4200_prot = c4200_prot.step(_make_feed(tick=4200, obj_pos=(0.425, 0.90, 0.10), obj_support=2))
    assert int(round(p4200_prot[0])) == 4  # protective OP_RELEASE allowed at 4200

    # (e) 4201 denies BOTH active commands AND on-time verification claim!
    c4201 = A2PrefixScreenController(
        {"arm": "H1", "slot_b_xy": [0.425, 0.90], "freeze_task_tick": 4200}, token=1
    )
    c4201.phase = "VERIFY_TERMINAL"
    c4201.phase_enter_tick = 4150
    p4201 = c4201.step(
        _make_feed(tick=4201, obj_pos=(0.425, 0.90, 0.522), obj_vel=(0.0, 0.0, 0.0), obj_support=4)
    )
    assert int(round(p4201[0])) == 0
    assert c4201.claimed_success is False


# ---------------------------------------------------------------------------
# 5. All 6 Mandatory Launch Guards + Pure-Stdlib Verifier Tests
# ---------------------------------------------------------------------------


def test_all_6_launch_guards_refuse_and_clean_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify every single one of the 6 A-PRE launch guards refuses invalid launch and passes when valid."""
    lm_path = A2_DIR / "a2_screen_lock_manifest.json"
    lm = json.loads(lm_path.read_text(encoding="utf-8"))

    # Create a fake binary matching locked binary_sha256? Better: create a temp lock manifest pointing to a temp binary!
    fake_bin = tmp_path / "testbed35a_a2"
    fake_bin.write_bytes(b"ELF_FAKE_A2_BINARY")
    fake_bin_sha = hashlib.sha256(fake_bin.read_bytes()).hexdigest()

    temp_lm = dict(lm)
    temp_lm["binary_sha256"] = fake_bin_sha
    temp_lm_path = tmp_path / "a2_screen_lock_manifest.json"
    temp_lm_path.write_bytes((json.dumps(temp_lm, indent=2) + "\n").encode("utf-8"))

    lock_file = tmp_path / "r35-physics.lock"
    lock_file.write_bytes(b"")
    camp_dir = tmp_path / "campaign_new"
    rep_dir = tmp_path / "reports_new"

    # Guard 6: Observation boundary violation (42-cell execution forbidden!)
    with pytest.raises(LaunchGuardError, match="Observation boundary"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=rep_dir,
            lock_manifest_path=temp_lm_path,
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=False,
            require_physics_lock=False,
            allow_recovery_branches=True,
        )

    # Guard 1: Missing or tampered lock manifest
    with pytest.raises(LaunchGuardError, match="Missing A-PRE lock manifest"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=rep_dir,
            lock_manifest_path=tmp_path / "missing.json",
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=False,
            require_physics_lock=False,
        )
    bad_lm = json.loads(temp_lm_path.read_text(encoding="utf-8"))
    first_key = next(iter(bad_lm["locked_files_sha256"]))
    bad_lm["locked_files_sha256"][first_key] = "0" * 64
    bad_lm_path = tmp_path / "bad_lm.json"
    bad_lm_path.write_bytes((json.dumps(bad_lm) + "\n").encode("utf-8"))
    with pytest.raises(LaunchGuardError, match="SHA mismatch"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=rep_dir,
            lock_manifest_path=bad_lm_path,
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=False,
            require_physics_lock=False,
        )

    # Guard 5a: Binary SHA mismatch
    wrong_bin = tmp_path / "wrong_bin"
    wrong_bin.write_bytes(b"TAMPERED")
    with pytest.raises(LaunchGuardError, match="binary SHA mismatch"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=rep_dir,
            lock_manifest_path=temp_lm_path,
            binary_path=wrong_bin,
            physics_lock_path=lock_file,
            require_clean_git=False,
            require_physics_lock=False,
        )

    # Guard 5b: Safety disabled
    monkeypatch.setenv("R35A_DISABLE_SAFETY", "1")
    with pytest.raises(LaunchGuardError, match="Safety protection"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=rep_dir,
            lock_manifest_path=temp_lm_path,
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=False,
            require_physics_lock=False,
        )
    monkeypatch.delenv("R35A_DISABLE_SAFETY")

    # Guard 3: Existing campaign output dir OR existing sealed report CSV refused!
    existing_camp = tmp_path / "existing_camp"
    existing_camp.mkdir()
    with pytest.raises(LaunchGuardError, match="already exists"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=existing_camp,
            reports_dir=rep_dir,
            lock_manifest_path=temp_lm_path,
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=False,
            require_physics_lock=False,
        )

    existing_rep = tmp_path / "existing_rep"
    existing_rep.mkdir()
    (existing_rep / "a2_prefix_screen.csv").write_bytes(b"rank,candidate_id\n")
    with pytest.raises(LaunchGuardError, match="Sealed A2-S prefix report"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=existing_rep,
            lock_manifest_path=temp_lm_path,
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=False,
            require_physics_lock=False,
        )

    # Guard 4 & Positive pass with exclusive POSIX flock (Linux/WSL/Ubuntu CI)
    if fcntl is not None:
        with pytest.raises(LaunchGuardError, match="NOT held"):
            check_a_pre_launch_guards(
                repo_root=REPO_ROOT,
                campaign_dir=camp_dir,
                reports_dir=rep_dir,
                lock_manifest_path=temp_lm_path,
                binary_path=fake_bin,
                physics_lock_path=lock_file,
                require_clean_git=False,
                require_physics_lock=True,
            )

    # Guard 2: Dirty git tree refused (mocked via temporary git repo!)
    dirty_repo = tmp_path / "dirty_git"
    dirty_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=dirty_repo, check=True)
    (dirty_repo / "untracked.txt").write_bytes(b"dirty\n")
    monkeypatch.setattr("screen_a2.subprocess.check_output", lambda *a, **k: "?? untracked.txt\n")
    with pytest.raises(LaunchGuardError, match="Dirty git working tree"):
        check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=rep_dir,
            lock_manifest_path=temp_lm_path,
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=True,
            require_physics_lock=False,
        )

    # Positive pass when ALL 6 guards hold (with exclusive flock held on separate open fd!)
    monkeypatch.setattr("screen_a2.subprocess.check_output", lambda *a, **k: "")
    if fcntl is not None:
        with lock_file.open("r+b") as holder:
            fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                verified = check_a_pre_launch_guards(
                    repo_root=REPO_ROOT,
                    campaign_dir=camp_dir,
                    reports_dir=rep_dir,
                    lock_manifest_path=temp_lm_path,
                    binary_path=fake_bin,
                    physics_lock_path=lock_file,
                    require_clean_git=True,
                    require_physics_lock=True,
                    allow_recovery_branches=False,
                )
                assert verified["binary_sha256"] == fake_bin_sha
            finally:
                fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
    else:
        verified = check_a_pre_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=camp_dir,
            reports_dir=rep_dir,
            lock_manifest_path=temp_lm_path,
            binary_path=fake_bin,
            physics_lock_path=lock_file,
            require_clean_git=True,
            require_physics_lock=False,
            allow_recovery_branches=False,
        )
        assert verified["binary_sha256"] == fake_bin_sha


def test_verify_a_pre_lock_passes_and_catches_tampering(tmp_path: Path) -> None:
    """Verify pure-stdlib verify_a2_screen works cleanly on repo & rejects tampered synthetic reports."""
    lm = verify_a_pre_lock(REPO_ROOT)
    assert len(lm["binary_sha256"]) == 64

    # Build a minimal valid synthetic reports/r35a/a2_screen/ and ensure verifier passes, then tamper!
    syn = tmp_path / "repo"
    (syn / "research/r35a/a2").mkdir(parents=True)
    (syn / "reports/r35a/a2_screen").mkdir(parents=True)
    (syn / "research/r35a/a2_candidates.json").write_bytes(
        (R35A_DIR / "a2_candidates.json").read_bytes()
    )
    (syn / "research/r35a/a2/a2_screen_lock_manifest.json").write_bytes(
        (A2_DIR / "a2_screen_lock_manifest.json").read_bytes()
    )
    rdir = syn / "reports/r35a/a2_screen"
    fields = [
        "rank",
        "candidate_id",
        "design_target_cell",
        "scanned",
        "true_stratum_cell",
        "disposition",
        "admitted",
        "first_decision_tick",
        "yaw_only_mismatch",
        "eligible_for_a2",
        "prefix_sha256",
        "fsm_snapshot_sha256",
        "plant_all_blocks_sha256",
    ]
    rows = []
    for c in ALL_CANDIDATES:
        rows.append(
            {
                "rank": c["rank"],
                "candidate_id": c["candidate_id"],
                "design_target_cell": c["design_target_cell"],
                "scanned": "True",
                "true_stratum_cell": "",
                "disposition": "placed_no_recovery_needed",
                "admitted": "False",
                "first_decision_tick": "",
                "yaw_only_mismatch": "False",
                "eligible_for_a2": "False",
                "prefix_sha256": "a" * 64,
                "fsm_snapshot_sha256": "",
                "plant_all_blocks_sha256": "",
            }
        )
    csv_lines = [",".join(fields)] + [",".join(str(r[k]) for k in fields) for r in rows]
    (rdir / "a2_prefix_screen.csv").write_bytes(("\n".join(csv_lines) + "\n").encode("utf-8"))
    (rdir / "a2_disturbance_telemetry.csv").write_bytes(b"rank,candidate_id\n")
    (rdir / "A2_SCREEN_REPORT.md").write_bytes(b"# Synthetic Screen\n")
    quotas = {k: 0 for k in ("T1_in", "T1_out", "T2_in", "T2_out", "T3_in", "T3_out")}
    adm = {
        "schema_version": "r35a_a2_admitted_states_v1",
        "counterfactual_42_cells_executed": False,
        "scanned_count": 36,
        "cell_quotas_achieved": quotas,
        "admitted_count": 0,
        "max_next_stage_branches": 0,
        "admitted_states": [],
    }
    (rdir / "a2_admitted_states.json").write_bytes((json.dumps(adm) + "\n").encode("utf-8"))
    man = {
        "schema_version": "r35a_a2_screen_manifest_v1",
        "counterfactual_42_cells_executed": False,
        "binary_sha256": lm["binary_sha256"],
        "a2_screen_lock_manifest_sha256": hashlib.sha256(
            (syn / "research/r35a/a2/a2_screen_lock_manifest.json").read_bytes()
        ).hexdigest(),
        "scanned_count": 36,
        "admitted_count": 0,
        "cell_quotas": quotas,
        "files_sha256": {
            fn: hashlib.sha256((rdir / fn).read_bytes()).hexdigest()
            for fn in (
                "a2_prefix_screen.csv",
                "a2_disturbance_telemetry.csv",
                "a2_admitted_states.json",
                "A2_SCREEN_REPORT.md",
            )
        },
    }
    (rdir / "a2_screen_manifest.json").write_bytes((json.dumps(man) + "\n").encode("utf-8"))
    res = verify_a2_screen_reports(syn, lm)
    assert res["scanned_count"] == 36 and res["admitted_count"] == 0

    # Tamper counterfactual_42_cells_executed -> MUST FAIL!
    man["counterfactual_42_cells_executed"] = True
    (rdir / "a2_screen_manifest.json").write_bytes((json.dumps(man) + "\n").encode("utf-8"))
    with pytest.raises(AssertionError, match="counterfactual_42_cells_executed"):
        verify_a2_screen_reports(syn, lm)


def test_single_prefix_runner_ipc_socketpair_mock(tmp_path: Path) -> None:
    """Verify _run_single_prefix_candidate IPC (AF_UNIX/SOCK_SEQPACKET + CHANNEL/TOKEN) without physics."""
    if fcntl is None:
        pytest.skip("POSIX AF_UNIX SOCK_SEQPACKET test runs on Linux/WSL")

    # Tiny executable Python mock mimicking testbed35a_a2's CHANNEL/TOKEN env & outputs
    mock_bin = tmp_path / "mock_plant.py"
    mock_bin.write_bytes(
        (
            f"#!{sys.executable}\n"
            "import json, os, socket, struct, sys\n"
            "from pathlib import Path\n"
            "import numpy as np\n"
            "assert os.environ.get('R35A_ISLAND') == '1'\n"
            "assert os.environ.get('R35A_FREEZE_TASK_TICK') == '4200'\n"
            "assert os.environ.get('R35A_PREFIX_SCREEN_STOP') == '1'\n"
            "assert os.environ.get('OCS2_CODEGEN_DIR')\n"
            "fd = int(os.environ['CHANNEL'])\n"
            "tok = int(os.environ['TOKEN'])\n"
            "assert tok > 0 and len(sys.argv) >= 10\n"
            "sock = socket.fromfd(fd, socket.AF_UNIX, socket.SOCK_SEQPACKET)\n"
            "os.close(fd)\n"
            "FEED = struct.Struct('<52d')\n"
            "CMD = struct.Struct('<12d')\n"
            "feed = [0.0]*52\n"
            "feed[0], feed[1], feed[2], feed[4], feed[5] = 0.0, 0.0, 0.0, 2.0, 1.0\n"
            "feed[15:18] = [0.0, 0.0, 0.34]\n"
            "feed[28] = 15.0\n"
            "feed[30:33] = [0.435, 0.0, 0.522]\n"
            "feed[37] = 1.0\n"
            "feed[45] = 100.0\n"
            "feed[48:52] = [1.0, 0.0, 0.0, 0.0]\n"
            "sock.sendall(FEED.pack(*feed))\n"
            "reply = CMD.unpack(sock.recv(CMD.size))\n"
            "assert int(round(reply[8])) == tok\n"
            "sock.close()\n"
            "Path('markers.csv').write_bytes(b'step,sim_time,event\\n500,1.0,origin\\n')\n"
            "st = np.zeros((10, 64), dtype='<f8')\n"
            "st[:, 0] = np.arange(500, 510, dtype='<f8')\n"
            "Path('states.bin').write_bytes(st.tobytes())\n"
            "Path('disturbance_log.csv').write_bytes(\n"
            "    b'rule_idx,kind,trigger_event,trigger_cause,target_body,fired,offset_steps,dur_steps,'\n"
            "    b'trigger_rel_step,trigger_abs_step,first_active_abs_step,last_active_abs_step,'\n"
            "    b'actual_active_steps,cmd_fx,cmd_fy,cmd_fz,eff_impulse_x_Ns,eff_impulse_y_Ns,eff_impulse_z_Ns\\n'\n"
            "    b'0,GRIP_SLIP,carry_walk_start,op_walk_carry,gripper,1,0,230,100,600,601,829,229,0,0,0,0,0,0\\n'\n"
            ")\n"
        ).encode()
    )
    mock_bin.chmod(0o755)
    fake_cache = tmp_path / "cache_tpl"
    fake_cache.mkdir()
    (fake_cache / "dummy").write_bytes(b"ok")

    res = _run_single_prefix_candidate(
        ALL_CANDIDATES[0],
        run_dir=tmp_path / "run_mock",
        binary_path=mock_bin,
        cache_template=fake_cache,
    )
    assert res["plant_rc"] == 0
    assert res["origin_step"] == 500
    assert len(res["prefix_sha256"]) == 64
    assert res["grip_slip_zero_offset_check"] == "offset0_active=229/230"
