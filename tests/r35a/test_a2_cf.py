"""Comprehensive CPU Regression Suite for R35-A2-CF (All A2_PROBES §1/§2/§3 + Policy + Lock + Back-Derivation).

Automates EVERY probe from `reports/audit_r35/A2_PROBES.md` plus additional causal & runtime invariants:
  1. All 7 `A2_PROBES.md` §2 scorer probes (`control`, `after_claim`, `missing_ARM`,
     `missing_orig_H1`, `missing_HOLD`, `at_boundary`, `wrong_clock`) plus missing-tail
     and post-claim late-safety-stop strict causality invariance tests!
  2. Both `A2_PROBES.md` §3 allocation-tampering probes (`out_of_domain_arm`, `wrong_domain`)
     with updated file hashes — proving `verify_a2_cf.verify_rebuilt_allocation` catches BOTH!
  3. `A2_PROBES.md` §1 exact `recount` SHA-256 (`cd1a6372...`) & 4199 WALK RL first-activation
     rel_step derivation (`21000, 21005, 20997, 21000, 21005, 21005, 21002`).
  4. `policy_a2_cf.A2CounterfactualController`:
     - Pre-fork bit-exact parity across all 4 branches & identical immutable FSM snapshot SHA;
     - HARD PROHIBITION raising `ValueError` on `out_of_domain` `ARM`;
     - `in_domain` `orig_H1` vs `ARM` identical command bytes;
     - `out_of_domain` `orig_H1` vs `HOLD` identical `OP_RELEASE` packet;
     - Single-intervention return to frozen `H1` + `secondary_base_reposition` / `arm_only_throughout` tracking.
  5. `run_a2_cf.hold_exclusive_physics_lock`: self-held LOCK_EX, contention refusal, inherited-fd
     verification (valid locked fd vs unlocked fd vs wrong-inode fd).
  6. `build_a2_homologous_evidence.derive_pre_command_plant_checkpoint`: exact `+1` `used_ids`
     back-derivation & reverse reconstruction roundtrip on synthetic 11-block binary checkpoint.
  7. Mock-IPC `_run_single_cf_cell` test verifying `ASYNC_REALTIME=0`, `R35A_PREFIX_SCREEN_STOP=0`,
     `R35A_FREEZE_TASK_TICK=4200`, `R35A_EXTRA_CYCLES=280`, `R35A_EXTEND_HOLD` (`1` only for `HOLD`),
     `R35A_CHECKPOINT_TICK`, and `intent.json` creation!
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
A2_DIR = R35A_DIR / "a2"
A2_CF_DIR = R35A_DIR / "a2_cf"
TESTS_R35A_DIR = REPO_ROOT / "tests/r35a"

for _p in (R35A_DIR, A2_DIR, A2_CF_DIR, TESTS_R35A_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import test_scoring35a_v3 as v3_fixture  # noqa: E402
from build_a2_homologous_evidence import (  # noqa: E402
    EXPECTED_BLOCK_NAMES,
    derive_pre_command_plant_checkpoint,
)
from common35a import CMD_STRUCT  # noqa: E402
from policy_a2_cf import A2CounterfactualController  # noqa: E402
from run_a2_cf import (  # noqa: E402
    A2CFLaunchError,
    _run_single_cf_cell,
    hold_exclusive_physics_lock,
)
from scoring_a2_cf import (  # noqa: E402
    compute_walk_4199_first_rl_rel_step,
    extract_anonymous_physics_v4,
    score_a2_cf_episode_v4,
)
from verify_a2_cf import (  # noqa: E402
    EXPECTED_MATRIX_SHA256,
    verify_a2_cf_lock,
    verify_rebuilt_allocation,
)


def _make_feed(
    *,
    tick: int,
    epoch: int = 1,
    arm_busy: bool = False,
    ee: tuple[float, float, float] = (0.425, 0.90, 0.625),
    base_pos: tuple[float, float, float] = (0.0, 0.90, 0.34),
    base_yaw: float = 0.0,
    grip_q: tuple[float, float] = (0.044, 0.044),
    feet: int = 15,
    obj_pos: tuple[float, float, float] = (0.425, 1.00, 0.522),
    obj_vel: tuple[float, float, float] = (0.0, 0.0, 0.0),
    pad_contacts: int = 0,
    obj_support: int = 4,
    walk_busy: bool = False,
    loco_settled_steps: int = 100,
) -> tuple[float, ...]:
    arr = [0.0] * 52
    arr[0] = float(tick)
    arr[1] = float(tick) * 0.01
    arr[2] = float(tick) * 0.01
    arr[4] = 2.0
    arr[5] = float(epoch)
    arr[7] = 1.0 if arm_busy else 0.0
    arr[8:11] = [float(x) for x in ee]
    arr[11:15] = [0.0, 0.0, 0.0, 1.0]
    arr[15:18] = [float(x) for x in base_pos]
    arr[24:26] = [float(x) for x in grip_q]
    arr[28] = float(feet)
    arr[30:33] = [float(x) for x in obj_pos]
    arr[33:36] = [float(x) for x in obj_vel]
    arr[36] = float(pad_contacts)
    arr[37] = float(obj_support)
    arr[38] = 1.0 if walk_busy else 0.0
    arr[42] = float(base_yaw)
    arr[45] = float(loco_settled_steps)
    arr[48:52] = [1.0, 0.0, 0.0, 0.0]
    return tuple(arr)


def _build_a2_probe_fixture(
    root: Path,
    name: str,
    *,
    missing: bool = False,
    loss_after_claim: bool = False,
    truncate_after_claim: bool = False,
    late_stop_after_claim: bool = False,
    late_submit_4200: bool = False,
    shifted_wrong_clock: bool = False,
) -> tuple[Path, np.ndarray]:
    """Exact fixture from reports/audit_r35/A2_PROBES.md §2 plus extra causal invariance variants."""
    events: list[tuple[int, int, str, int, int, float]] = [
        (2200, 12000, "grip", 10, 5, 0.0),
        (3000, 16000, "grip", 11, 5, 0.044),
    ]
    if missing:
        events = []
    if shifted_wrong_clock:
        events = [
            (2200, 1500, "grip", 10, 5, 0.0),
            (3000, 2500, "grip", 11, 5, 0.044),
        ]
    if late_submit_4200:
        events.append((4200, 22000, "submit", 12, 5, 0.0))

    folder = v3_fixture._write_synth_v3(
        root / name,
        qual_start_rel=15050,
        qual_end_rel=19000 if loss_after_claim else None,
        events_rows=events,
    )
    st_path = folder / "states.bin"
    states = np.fromfile(st_path, dtype="<f8").reshape(-1, 64).copy()
    if not missing and not shifted_wrong_clock:
        states[12050:16000, 59] = 3
        states[12200:16000, 51] = 0.615
        states[12050:16000, 61] = 0
    if truncate_after_claim:
        # Cut off trajectory strictly AFTER claim_abs_step = 1000 + 5*3500 = 18500
        states = states[:18600]
    states.tofile(st_path)

    if late_stop_after_claim:
        m_p = folder / "markers.csv"
        txt = m_p.read_text(encoding="utf-8")
        m_p.write_bytes((txt + "19500,39.0,SAFETY_STOP:late_test\n").encode("utf-8"))

    return folder, states


# ---------------------------------------------------------------------------
# 1. ALL 7 GPT-Chat A2_PROBES.md §2 Scorer Probes + Strict Causal Invariance
# ---------------------------------------------------------------------------


def test_a2_probes_section2_all_seven_cases_and_causal_invariance(tmp_path: Path) -> None:
    """Verify v4 scorer resolves ALL 7 A2_PROBES.md §2 cases plus missing-tail & late-stop causality."""
    f_ctrl, s_ctrl = _build_a2_probe_fixture(tmp_path, "control")
    f_loss, s_loss = _build_a2_probe_fixture(tmp_path, "after_claim", loss_after_claim=True)
    f_trunc, s_trunc = _build_a2_probe_fixture(
        tmp_path, "trunc_after_claim", truncate_after_claim=True
    )
    f_stop, s_stop = _build_a2_probe_fixture(
        tmp_path, "stop_after_claim", late_stop_after_claim=True
    )

    # Identical prefix strictly through claim_abs_step = 18500!
    assert np.array_equal(s_ctrl[:18500], s_loss[:18500])
    assert np.array_equal(s_ctrl[:18500], s_trunc[:18500])
    assert np.array_equal(s_ctrl[:18500], s_stop[:18500])

    rep = {"claimed_success": True, "done_tick": 3500}
    slot = [0.425, 0.900]

    def _run_v4(folder: Path, branch: str, init_act: str) -> dict[str, Any]:
        return score_a2_cf_episode_v4(
            extract_anonymous_physics_v4(folder),
            target_slot_xy=slot,
            report=rep,
            fork_tick=2000,
            branch=branch,
            initial_action=init_act,
            include_v2_v3=True,
        )

    # (1) control: positive passes everything!
    r_ctrl = _run_v4(f_ctrl, "ARM", "ARM")
    assert r_ctrl["active_recovery_required"] is True
    assert r_ctrl["active_recovery_chain_complete_42"] is True
    assert r_ctrl["claim_time_credible"] is True
    assert r_ctrl["false_claim_at_claim_time"] is False
    assert r_ctrl["at42"] is True
    assert r_ctrl["event_clock_consistent"] is True
    assert r_ctrl["deadline_compliance_ok"] is True
    assert r_ctrl["final_credible_delivery_42"] is True

    # (2) after_claim: IDENTICAL claim-time verdict, terminal at42 fails -> final_credible_delivery_42=False!
    r_loss = _run_v4(f_loss, "ARM", "ARM")
    assert r_loss["claim_time_credible"] is True
    assert r_loss["false_claim_at_claim_time"] is False
    assert r_loss["claim_evidence_status"] == r_ctrl["claim_evidence_status"]
    assert r_loss["at42"] is False
    assert r_loss["final_credible_delivery_42"] is False

    # (2b) trunc_after_claim & late_stop_after_claim: IDENTICAL claim-time verdict, terminal NA / fail!
    r_trunc = _run_v4(f_trunc, "ARM", "ARM")
    assert r_trunc["claim_time_credible"] is True
    assert r_trunc["false_claim_at_claim_time"] is False
    assert r_trunc["at42"] is None and r_trunc["at42_status"].startswith("NA:")
    assert r_trunc["final_credible_delivery_42"] is False

    r_stop = _run_v4(f_stop, "ARM", "ARM")
    assert r_stop["claim_time_credible"] is True
    assert r_stop["false_claim_at_claim_time"] is False
    assert r_stop["safety_stop_by_42"] is True
    assert r_stop["final_credible_delivery_42"] is False

    # (3, 4, 5) missing_ARM, missing_orig_H1 (in-domain natural ARM!), missing_HOLD!
    f_miss, _ = _build_a2_probe_fixture(tmp_path, "missing", missing=True)
    r_m_arm = _run_v4(f_miss, "ARM", "ARM")
    assert r_m_arm["active_recovery_required"] is True
    assert r_m_arm["active_recovery_chain_complete_42"] is False
    assert r_m_arm["claim_time_credible"] is False
    assert r_m_arm["false_claim_at_claim_time"] is True
    assert r_m_arm["final_credible_delivery_42"] is False

    r_m_h1 = _run_v4(
        f_miss, "orig_H1", "ARM"
    )  # In-domain natural orig_H1 MUST require active chain!
    assert r_m_h1["active_recovery_required"] is True
    assert r_m_h1["active_recovery_chain_complete_42"] is False
    assert r_m_h1["claim_time_credible"] is False
    assert r_m_h1["false_claim_at_claim_time"] is True
    assert r_m_h1["final_credible_delivery_42"] is False
    assert r_m_h1["v3_full_acceptance_42"] is True  # Confirms v3 had the bug & v4 fixes it!

    r_m_hold = _run_v4(f_miss, "HOLD", "HOLD")  # HOLD MUST NOT earn delivery success!
    assert r_m_hold["action_allows_delivery_success"] is False
    assert r_m_hold["claim_time_credible"] is False
    assert r_m_hold["final_credible_delivery_42"] is False
    assert r_m_hold["v3_full_acceptance_42"] is True  # Confirms v3 had the bug & v4 fixes it!

    # (6) at_boundary: 4200-tick submit keeps raw at42 separate, rejects deadline compliance & final delivery!
    f_bnd, _ = _build_a2_probe_fixture(tmp_path, "at_boundary", late_submit_4200=True)
    r_bnd = _run_v4(f_bnd, "ARM", "ARM")
    assert r_bnd["at42"] is True
    assert r_bnd["tick4200_active_cmds"] == 1
    assert r_bnd["deadline_compliance_ok"] is False
    assert r_bnd["final_credible_delivery_42"] is False

    # (7) wrong_clock: step != origin + 5*tick MUST fail clock consistency & block pre-fork lift borrowing!
    f_clk, _ = _build_a2_probe_fixture(tmp_path, "wrong_clock", shifted_wrong_clock=True)
    r_clk = _run_v4(f_clk, "ARM", "ARM")
    assert r_clk["event_clock_consistent"] is False
    assert r_clk["active_recovery_chain_complete_42"] is False
    assert r_clk["claim_time_credible"] is False
    assert r_clk["final_credible_delivery_42"] is False


def test_claim_missing_window_is_unverifiable_not_proven_false_claim(tmp_path: Path) -> None:
    """Missing claim window MUST be classified unverifiable, distinct from proven false claim."""
    folder, _ = _build_a2_probe_fixture(tmp_path, "short_trunc", truncate_after_claim=False)
    # Truncate BEFORE claim window (claim_tick=3500 -> need [18400, 18500), keep only 17000 steps)
    st_p = folder / "states.bin"
    st = np.fromfile(st_p, dtype="<f8").reshape(-1, 64)[:17000]
    st.tofile(st_p)
    r = score_a2_cf_episode_v4(
        extract_anonymous_physics_v4(folder),
        target_slot_xy=[0.425, 0.900],
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch="ARM",
        initial_action="ARM",
        include_v2_v3=False,
    )
    assert r["claim_evidence_status"] == "unverifiable_missing_or_contradictory_evidence"
    assert r["claim_time_credible"] is False
    assert r["false_claim_at_claim_time"] is False
    assert r["final_credible_delivery_42"] is False


# ---------------------------------------------------------------------------
# 2. GPT-Chat A2_PROBES.md §3 Allocation Tampering Probes & §1 Exact Audit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tamper_case", ["out_of_domain_arm", "wrong_domain"])
def test_a2_probes_section3_catches_tampering_even_with_updated_hashes(
    tmp_path: Path, tamper_case: str
) -> None:
    """Verify verify_rebuilt_allocation rejects BOTH Probe 3 tamperings even when hashes are updated."""
    syn = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "reports/r35a/a2_screen", syn / "reports/r35a/a2_screen")
    (syn / "research/r35a/a2_cf").mkdir(parents=True)
    shutil.copyfile(
        REPO_ROOT / "research/r35a/a2_candidates.json", syn / "research/r35a/a2_candidates.json"
    )
    shutil.copyfile(
        REPO_ROOT / "research/r35a/a2_cf/a2_cf_matrix.json",
        syn / "research/r35a/a2_cf/a2_cf_matrix.json",
    )

    sdir = syn / "reports/r35a/a2_screen"
    mat_p = syn / "research/r35a/a2_cf/a2_cf_matrix.json"
    mat = json.loads(mat_p.read_text(encoding="utf-8"))

    if tamper_case == "out_of_domain_arm":
        adm_p = sdir / "a2_admitted_states.json"
        adm = json.loads(adm_p.read_text(encoding="utf-8"))
        adm["admitted_states"][0]["planned_next_stage_branches"][-1] = "ARM"
        adm_p.write_bytes((json.dumps(adm) + "\n").encode("utf-8"))
        mat["source_sha256"] = hashlib.sha256(adm_p.read_bytes()).hexdigest()
    else:
        csv_p = sdir / "a2_prefix_screen.csv"
        rows = list(csv.DictReader(csv_p.read_text(encoding="utf-8").splitlines()))
        rows[0]["dy_b_m_signed"] = "0.12"
        rows[0]["abs_dy_b_m"] = "0.12"
        with csv_p.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        mat["ledger_sha256"] = hashlib.sha256(csv_p.read_bytes()).hexdigest()

    # Even if matrix header hashes were somehow altered, verify_rebuilt_allocation rejects BOTH!
    mat_p.write_bytes((json.dumps(mat) + "\n").encode("utf-8"))
    with pytest.raises(AssertionError):
        verify_rebuilt_allocation(syn)


def test_walk_4199_first_rl_rel_step_matches_review_derivation() -> None:
    """Confirm exact match to GPT-Chat's 7-state theoretical 4199 WALK RL schedule in SYS0_R35_A2_REVIEW.md."""
    mat = verify_rebuilt_allocation(REPO_ROOT)
    seen: list[int] = []
    seen_cids: set[str] = set()
    for c in mat["cells"]:
        cid = c["candidate_id"]
        if cid in seen_cids:
            continue
        seen_cids.add(cid)
        seen.append(compute_walk_4199_first_rl_rel_step(c["phase"], c["shift"], c["origin_step"]))
    assert seen == [21000, 21005, 20997, 21000, 21005, 21005, 21002]


def test_a2_cf_lock_and_prelaunch_audit_pass() -> None:
    lm, mat = verify_a2_cf_lock(REPO_ROOT)
    assert lm["matrix_sha256"] == EXPECTED_MATRIX_SHA256
    assert len(mat["cells"]) == 25


# ---------------------------------------------------------------------------
# 3. Counterfactual Policy Parity, Single-Intervention & Out-of-Domain Guard
# ---------------------------------------------------------------------------


def test_policy_a2_cf_in_domain_parity_and_single_intervention() -> None:
    """On in_domain, orig_H1 vs ARM emit identical commands & identical immutable FSM snapshots."""
    cfg_base = {
        "slot_b_xy": [0.425, 0.86],
        "duration_ticks": 4200,
        "freeze_task_tick": 4200,
    }
    c_h1 = A2CounterfactualController({**cfg_base, "branch": "orig_H1"}, token=555)
    c_arm = A2CounterfactualController({**cfg_base, "branch": "ARM"}, token=555)
    c_base = A2CounterfactualController({**cfg_base, "branch": "BASE"}, token=555)
    c_hold = A2CounterfactualController({**cfg_base, "branch": "HOLD"}, token=555)

    for c in (c_h1, c_arm, c_base, c_hold):
        c.phase = "VERIFY_TERMINAL"
        c.phase_enter_tick = 2620

    # Cube on Table B in_domain: dx=0.425, dy=+0.10 <= 0.165, err > 15mm, tick=2666 (t_rem=15.34s)
    row = _make_feed(tick=2666, base_pos=(0.0, 0.90, 0.34), obj_pos=(0.425, 1.00, 0.522))
    p_h1 = c_h1.step(row)
    p_arm = c_arm.step(row)
    p_base = c_base.step(row)
    p_hold = c_hold.step(row)
    assert int(round(p_base[0])) == 0

    # All 4 branches capture bit-identical immutable pre-decision FSM snapshots!
    shas = {c.fork_snapshot_sha256 for c in (c_h1, c_arm, c_base, c_hold)}
    assert len(shas) == 1 and next(iter(shas)) is not None

    # orig_H1 and ARM match bit-for-bit on in_domain!
    assert CMD_STRUCT.pack(*p_h1) == CMD_STRUCT.pack(*p_arm)
    assert c_h1.phase == c_arm.phase == "REGRASP_B_OPEN"
    assert c_h1.recovery_attempts == c_arm.recovery_attempts == 1
    assert (
        c_arm.arm_only_throughout
        if hasattr(c_arm, "arm_only_throughout")
        else c_arm.summary()["arm_only_throughout"]
    )

    # BASE starts walk -> REGRASP_B_OPEN; HOLD sends OP_RELEASE
    assert c_base.phase == "WALK_EXEC"
    assert c_base.walk_dest_phase == "REGRASP_B_OPEN"
    assert c_base.summary()["post_fork_walk_count"] == 1
    assert int(round(p_hold[0])) == 4 and c_hold.phase == "ABORTED"


def test_policy_a2_cf_out_of_domain_forbids_arm_and_matches_hold() -> None:
    """Out-of-domain ARM MUST raise ValueError; orig_H1 and HOLD emit identical OP_RELEASE."""
    cfg_base = {"slot_b_xy": [0.425, 0.78], "duration_ticks": 4200, "freeze_task_tick": 4200}
    c_h1 = A2CounterfactualController({**cfg_base, "branch": "orig_H1"}, token=777)
    c_hold = A2CounterfactualController({**cfg_base, "branch": "HOLD"}, token=777)
    c_base = A2CounterfactualController({**cfg_base, "branch": "BASE"}, token=777)
    c_arm = A2CounterfactualController({**cfg_base, "branch": "ARM"}, token=777)

    for c in (c_h1, c_hold, c_base, c_arm):
        c.phase = "VERIFY_TERMINAL"
        c.phase_enter_tick = 2740

    # Cube out_of_domain: dy=+0.19 > 0.165, tick=2785 (t_rem=14.15s < 15.5s)
    row = _make_feed(tick=2785, base_pos=(0.0, 0.90, 0.34), obj_pos=(0.425, 1.09, 0.522))
    p_h1 = c_h1.step(row)
    p_hold = c_hold.step(row)
    p_base = c_base.step(row)

    assert CMD_STRUCT.pack(*p_h1) == CMD_STRUCT.pack(*p_hold)
    assert int(round(p_h1[0])) == 4 and c_h1.phase == c_hold.phase == "ABORTED"
    assert c_base.phase == "WALK_EXEC" and c_base.walk_dest_phase == "REGRASP_B_OPEN"
    assert int(round(p_base[0])) == 0  # Starts walk on next step

    with pytest.raises(ValueError, match="HARD PROHIBITION"):
        c_arm.step(row)


# ---------------------------------------------------------------------------
# 4. Self-Held Exclusive Physics Lock Ownership & Back-Derivation Roundtrip
# ---------------------------------------------------------------------------


def test_self_held_physics_lock_acquire_contend_and_inherited_fd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if fcntl is None:
        pytest.skip("POSIX flock test runs on Linux/WSL")
    lock_p = tmp_path / "r35-physics.lock"

    # (a) Self-held acquisition holds exclusive lock against a second independent fd!
    with hold_exclusive_physics_lock(lock_p) as info:
        assert info["mode"] == "self_held_flock_ex"
        with pytest.raises(A2CFLaunchError, match="currently busy"):
            with hold_exclusive_physics_lock(lock_p):
                pass

    # (b) After exit, lock is released cleanly and re-acquirable!
    with hold_exclusive_physics_lock(lock_p) as info2:
        assert info2["mode"] == "self_held_flock_ex"

    # (c) Inherited fd mode: accepts genuinely locked matching-inode fd, rejects unlocked fd!
    fd = os.open(str(lock_p), os.O_RDWR)
    try:
        monkeypatch.setenv("RUA_PHYSICS_LOCK_FD", str(fd))
        with pytest.raises(A2CFLaunchError, match="NOT actually held"):
            with hold_exclusive_physics_lock(lock_p):
                pass
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with hold_exclusive_physics_lock(lock_p) as info3:
            assert info3["mode"] == "verified_inherited_fd"
            assert info3["fd"] == fd
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def test_used_ids_back_derivation_and_reverse_reconstruction_roundtrip(tmp_path: Path) -> None:
    """Verify derive_pre_command_plant_checkpoint exact +1 offset & bit-exact reverse reconstruction."""
    blocks_meta: dict[str, dict[str, int]] = {}
    buf = bytearray()
    for name in EXPECTED_BLOCK_NAMES:
        off = len(buf)
        if name == "plant_exec_and_disturbances":
            eb = [0.0] * 35
            eb[4], eb[5], eb[6], eb[7] = 2.0, 4.0, 1105.0, 106.0
            chunk = struct.pack("<35d", *eb)
        elif name == "feed_pre_cmd":
            fd_vals = [float(i) for i in range(52)]
            fd_vals[3] = 123456789.0  # mono_ns zeroed during hash
            chunk = struct.pack("<52d", *fd_vals)
        else:
            chunk = struct.pack("<4d", 1.0, 2.0, 3.0, 4.0)
        buf.extend(chunk)
        blocks_meta[name] = {"offset": off, "nbytes": len(chunk)}

    bin_p = tmp_path / "fork_checkpoint_plant.bin"
    meta_p = tmp_path / "fork_checkpoint_plant.json"
    bin_p.write_bytes(bytes(buf))
    meta_p.write_bytes(
        (
            json.dumps(
                {
                    "k": 19635,
                    "origin_step": 5710,
                    "tick": 2785,
                    "drive": 7854,
                    "sim_time": 39.27,
                    "blocks": blocks_meta,
                }
            )
            + "\n"
        ).encode("utf-8")
    )

    out = derive_pre_command_plant_checkpoint(bin_p, meta_p, expected_pre_cids=105)
    assert out["exec_buf_idx7_v3_raw"] == 106
    assert out["exec_buf_idx7_pre_cmd_derived"] == 105
    assert out["reverse_reconstruct_matches_v3_exact"] is True
    assert out["v3_all_blocks_sha256"] != out["pre_cmd_derived_all_blocks_sha256"]


def test_single_cf_cell_runner_env_and_intent_mock(tmp_path: Path) -> None:
    """Verify _run_single_cf_cell sets exact plant env flags (HOLD vs BASE) & writes intent.json."""
    if fcntl is None:
        pytest.skip("POSIX AF_UNIX SOCK_SEQPACKET test runs on Linux/WSL")

    mat = verify_rebuilt_allocation(REPO_ROOT)
    cands = {
        c["candidate_id"]: c
        for c in json.loads((R35A_DIR / "a2_candidates.json").read_text(encoding="utf-8"))[
            "candidates"
        ]
    }
    mock_bin = tmp_path / "mock_cf_plant.py"
    mock_bin.write_bytes(
        (
            f"#!{sys.executable}\n"
            "import json, os, socket, struct\n"
            "from pathlib import Path\n"
            "import numpy as np\n"
            "assert os.environ['ASYNC_REALTIME'] == '0'\n"
            "assert os.environ['R35A_PREFIX_SCREEN_STOP'] == '0'\n"
            "assert os.environ['R35A_FREEZE_TASK_TICK'] == '4200'\n"
            "assert os.environ['R35A_EXTRA_CYCLES'] == '280'\n"
            "assert int(os.environ['R35A_CHECKPOINT_TICK']) > 0\n"
            "Path('env_seen.json').write_bytes((json.dumps({'extend_hold': os.environ['R35A_EXTEND_HOLD'], 'ckpt': os.environ['R35A_CHECKPOINT_TICK']}) + '\\n').encode())\n"
            "fd = int(os.environ['CHANNEL'])\n"
            "sock = socket.fromfd(fd, socket.AF_UNIX, socket.SOCK_SEQPACKET)\n"
            "os.close(fd)\n"
            "FEED = struct.Struct('<52d')\n"
            "CMD = struct.Struct('<12d')\n"
            "feed = [0.0]*52; feed[4]=2.0; feed[5]=1.0; feed[28]=15.0; feed[30:33]=[0.435,0.0,0.522]; feed[37]=1.0; feed[45]=100.0; feed[48]=1.0\n"
            "sock.sendall(FEED.pack(*feed))\n"
            "CMD.unpack(sock.recv(CMD.size))\n"
            "sock.close()\n"
            "Path('markers.csv').write_bytes(b'step,sim_time,event\\n500,1.0,origin\\n')\n"
            "st = np.zeros((10, 64), dtype='<f8'); st[:, 0] = np.arange(500, 510, dtype='<f8')\n"
            "Path('states.bin').write_bytes(st.tobytes())\n"
        ).encode()
    )
    mock_bin.chmod(0o755)
    fake_cache = tmp_path / "cache"
    fake_cache.mkdir()
    (fake_cache / "ok").write_bytes(b"1")

    # Test HOLD cell (index 2: A2CF_01_HOLD -> R35A_EXTEND_HOLD=1) and BASE cell (index 3 -> R35A_EXTEND_HOLD=0)
    for cell, exp_ext in [(mat["cells"][1], "1"), (mat["cells"][2], "0")]:
        rd = tmp_path / cell["cell_id"]
        res = _run_single_cf_cell(
            cell,
            cands[cell["candidate_id"]],
            run_dir=rd,
            binary_path=mock_bin,
            cache_template=fake_cache,
            campaign_tag="mock_test",
        )
        assert res["plant_rc"] == 0
        assert (rd / "intent.json").is_file()
        seen = json.loads((rd / "env_seen.json").read_text(encoding="utf-8"))
        assert seen["extend_hold"] == exp_ext
        assert int(seen["ckpt"]) == int(cell["fork_tick"])
