"""CPU Verification Tests for R35-A2 T1-S2 Pre-Launch Gate (Zero MuJoCo).

Covers all mandatory launch preconditions in `docs/plans/R35A_T1_REVIEWED.md` §A2:
  1. Verbatim matrix SHA-256 (`c583c9c1...`), 4-block Latin balance across `q = 0, 1, 2, 3`,
     `origin_step == (2300+shift)*5//2`, `reruns == 0`, `counterfactual_starts == 0`.
  2. Exact integer boundary classification at `3000`, `3001`, `3120`, `3121` (in-domain & out-of-domain).
  3. Separate `< 10.8 s` (`fork_tick >= 3121`) in-domain natural refusal watchlist (NEVER merged into T1!).
  4. Distinct-block candidate selection rule (earliest by rank, max 2 distinct blocks per stratum,
     preserving all additional qualified rows).
  5. Zero outcome/disturbance/label information leaked to controller `public_cfg`, and exact plant
     env flags (`R35A_PREFIX_SCREEN_STOP=1`, `ASYNC_REALTIME=0`, NO `R35A_CHECKPOINT_TICK`).
  6. Self-held exclusive lock contention rejection, consumption receipt re-run rejection,
     mock-IPC end-to-end runner (`agent_stream.csv` logging + per-block pre-`release_b` prefix audit +
     immediate halt on unexplained prefix divergence!), and pure-stdlib verifier lock check.
"""

from __future__ import annotations

import csv
import socket
import sys
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (REPO_ROOT / "research/r35a", REPO_ROOT / "research/r35a/t1_s2"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import run_t1_s2 as rt  # noqa: E402
import verify_t1_s2 as vt  # noqa: E402
from common35a import CMD_STRUCT, FEED_STRUCT  # noqa: E402


def test_t1_s2_matrix_sha_and_four_block_latin_balance() -> None:
    mat_p = REPO_ROOT / "research/r35a/t1_s2/t1_s2_matrix.json"
    mat = rt.validate_t1_s2_matrix(mat_p)
    assert (
        rt.sha256_file(mat_p) == "c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef"
    )
    assert len(mat["cells"]) == 16
    assert mat["reruns"] == 0 and mat["counterfactual_starts"] == 0

    # Check exact balance of q={0,1,2,3} across each (slot_b_y, Jy) treatment cell
    combos: dict[tuple[float, float], list[int]] = {}
    for c in mat["cells"]:
        key = (
            round(float(c["public_task"]["slot_b_xy"][1]), 2),
            round(float(c["nominal_release_Jy_Ns"]), 3),
        )
        combos.setdefault(key, []).append(int(c["relative_rl_phase"]))
    assert len(combos) == 4
    for key, qs in combos.items():
        assert sorted(qs) == [0, 1, 2, 3], f"Unbalanced q for {key}: {qs}"


@pytest.mark.parametrize(
    ("fork_tick", "domain", "action", "exp_qual", "exp_stratum", "exp_watch"),
    [
        (3000, "in_domain", "permit_ARM", False, "outside_t1_early", False),
        (3000, "out_of_domain", "refuse_HOLD", False, "outside_t1_early", False),
        (3001, "in_domain", "permit_ARM", True, "T1_in", False),
        (3001, "out_of_domain", "refuse_HOLD", True, "T1_out", False),
        (3120, "in_domain", "permit_ARM", True, "T1_in", False),
        (3120, "out_of_domain", "refuse_HOLD", True, "T1_out", False),
        (3121, "in_domain", "refuse_HOLD", False, "outside_t1_below_10_8", True),
        (3121, "out_of_domain", "refuse_HOLD", False, "outside_t1_below_10_8", False),
        (3150, "in_domain", "refuse_HOLD", False, "outside_t1_below_10_8", True),
    ],
)
def test_t1_s2_exact_3000_3001_3120_3121_boundaries_and_watchlist(
    fork_tick: int,
    domain: str,
    action: str,
    exp_qual: bool,
    exp_stratum: str,
    exp_watch: bool,
) -> None:
    res = rt.classify_t1_s2_tick(
        fork_tick,
        domain_class=domain,
        eligible_a2_core=True,
        h1_natural_action=action,
    )
    assert res["qualified_for_t1"] is exp_qual
    assert res["t1_stratum"] == exp_stratum
    assert res["below_10_8_watchlist"] is exp_watch


def test_t1_s2_distinct_block_selection_preserves_extra_qualified() -> None:
    rows = [
        {
            "rank": 1,
            "candidate_id": "T1S2_01",
            "block": 1,
            "qualified_for_t1": True,
            "t1_stratum": "T1_in",
        },
        {
            "rank": 2,
            "candidate_id": "T1S2_02",
            "block": 1,
            "qualified_for_t1": True,
            "t1_stratum": "T1_in",
        },
        {
            "rank": 5,
            "candidate_id": "T1S2_05",
            "block": 2,
            "qualified_for_t1": True,
            "t1_stratum": "T1_in",
        },
        {
            "rank": 9,
            "candidate_id": "T1S2_09",
            "block": 3,
            "qualified_for_t1": True,
            "t1_stratum": "T1_in",
        },
        {
            "rank": 3,
            "candidate_id": "T1S2_03",
            "block": 1,
            "qualified_for_t1": True,
            "t1_stratum": "T1_out",
        },
        {
            "rank": 4,
            "candidate_id": "T1S2_04",
            "block": 1,
            "qualified_for_t1": True,
            "t1_stratum": "T1_out",
        },
        {
            "rank": 13,
            "candidate_id": "T1S2_13",
            "block": 4,
            "qualified_for_t1": True,
            "t1_stratum": "T1_out",
        },
    ]
    sel = rt.select_distinct_block_candidates(rows)
    # Must skip duplicate block 1 (T1S2_02 & T1S2_04) and pick earliest distinct blocks!
    assert sel["selected_T1_in_ids"] == ["T1S2_01", "T1S2_05"]
    assert sel["extra_qualified_T1_in_ids"] == ["T1S2_02", "T1S2_09"]
    assert sel["selected_T1_out_ids"] == ["T1S2_03", "T1S2_13"]
    assert sel["extra_qualified_T1_out_ids"] == ["T1S2_04"]


def test_t1_s2_zero_outcome_leakage_and_exact_env_flags(tmp_path: Path) -> None:
    mat = rt.validate_t1_s2_matrix(REPO_ROOT / "research/r35a/t1_s2/t1_s2_matrix.json")
    cfg = rt.build_public_controller_cfg(mat["cells"][0])
    # Strictly public task only — ZERO disturbance, rank, block, Jy, or stratum keys!
    forbidden = {
        "disturbances",
        "nominal_release_Jy_Ns",
        "rank",
        "block",
        "stratum",
        "expected_fork_tick",
    }
    assert not (forbidden & set(cfg.keys()))
    assert cfg["prefix_screen_mode"] is True
    assert cfg["freeze_task_tick"] == 4200

    env = rt.build_plant_env_for_t1_s2(
        sock_fd=99,
        token=12345,
        cache_dir=tmp_path,
        base_env={"R35A_CHECKPOINT_TICK": "3050"},
    )
    assert "R35A_CHECKPOINT_TICK" not in env
    assert env["ASYNC_REALTIME"] == "0"
    assert env["R35A_PREFIX_SCREEN_STOP"] == "1"
    assert env["R35A_FREEZE_TASK_TICK"] == "4200"
    assert env["R35A_EXTRA_CYCLES"] == "0"
    assert env["R35A_EXTEND_HOLD"] == "0"


@pytest.mark.skipif(rt.fcntl is None, reason="POSIX flock required")
def test_t1_s2_self_held_exclusive_lock_rejects_contention(tmp_path: Path) -> None:
    lock_p = tmp_path / "r35-physics.lock"
    with rt.hold_exclusive_physics_lock(lock_p) as info:
        assert info["mode"] == "self_held_flock_ex"
        with pytest.raises(rt.T1S2LaunchError, match="BUSY"):
            with rt.hold_exclusive_physics_lock(lock_p):
                pass
    # Released cleanly after exit
    with rt.hold_exclusive_physics_lock(lock_p) as info2:
        assert info2["mode"] == "self_held_flock_ex"


def _make_mock_plant_launcher(*, inject_prefix_diff_on: str | None = None):
    """Minimal mock plant speaking exact FEED_STRUCT/CMD_STRUCT IPC and writing deterministic files."""

    class _MockProc:
        def __init__(self, thread: threading.Thread) -> None:
            self._t = thread

        def wait(self) -> int:
            self._t.join(timeout=10.0)
            return 0

    def launcher(
        *, cmd: list[str], cwd: Path, env: dict[str, str], sock_cpp: socket.socket, logf: Any
    ):
        assert "R35A_CHECKPOINT_TICK" not in env
        assert env["R35A_PREFIX_SCREEN_STOP"] == "1"
        dup_sock = sock_cpp.dup()
        cid_name = cwd.name

        def _worker() -> None:
            try:
                # Send 3 ticks over IPC and collect replies
                for tk in range(3):
                    feed = [0.0] * 52
                    feed[0] = float(tk)
                    feed[1] = 11.38 + tk * 0.01
                    feed[2] = feed[1]
                    feed[4] = 2.0
                    feed[5] = 1.0
                    feed[8] = 0.35
                    feed[9] = 0.0
                    feed[10] = 0.55
                    feed[15] = 0.025
                    feed[16] = 0.0
                    feed[17] = 0.32
                    feed[28] = 15.0
                    feed[30] = 0.435
                    feed[31] = 0.0
                    feed[32] = 0.522
                    feed[37] = 1.0
                    feed[45] = 100.0
                    dup_sock.sendall(FEED_STRUCT.pack(*feed))
                    raw = dup_sock.recv(CMD_STRUCT.size)
                    if not raw:
                        break
            finally:
                dup_sock.close()

            # Write minimal deterministic raw artifacts
            st = np.zeros((200, 64), dtype="<f8")
            st[:, 0] = np.arange(200, dtype="<f8")
            st[:, 1] = st[:, 0] * 0.002
            if inject_prefix_diff_on == cid_name:
                st[50, 49] = 0.999
            st.tofile(cwd / "states.bin")

            tk_arr = np.zeros((80, 24), dtype="<f8")
            tk_arr[:, 0] = np.arange(80, dtype="<f8") * 2.5
            tk_arr.tofile(cwd / "ticks.bin")

            (cwd / "events.csv").write_bytes(
                b"tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip\n"
                b"0,5690,11.38,1000,grip,1001,1,0,0,0,0,0.044\n"
            )
            (cwd / "markers.csv").write_bytes(
                b"step,cycle,event\n5690,2276,origin\nEND,80,simulation_end\n"
            )
            (cwd / "disturbance_log.csv").write_bytes(
                b"rule_idx,kind,trigger_event,trigger_cause,target_body,fired,offset_steps,dur_steps,"
                b"trigger_rel_step,trigger_abs_step,first_active_abs_step,last_active_abs_step,"
                b"actual_active_steps,cmd_fx,cmd_fy,cmd_fz,eff_impulse_x_Ns,eff_impulse_y_Ns,eff_impulse_z_Ns\n"
                b"1,WRENCH,release_b,grip_release_b,target_cube,1,460,60,100,100,150,209,60,0,-1.25,0,0,-0.15,0\n"
            )

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return _MockProc(t)

    return launcher


@pytest.mark.skipif(rt.fcntl is None, reason="POSIX flock required")
def test_t1_s2_mock_ipc_full_run_and_halt_on_prefix_divergence(tmp_path: Path) -> None:
    fake_exe = tmp_path / "testbed35a_a2"
    fake_exe.write_bytes(b"mock")
    out_root = tmp_path / "out_ok"
    rep_dir = tmp_path / "rep_ok"
    lock_p = tmp_path / "lock"

    man = rt.run_t1_s2_campaign(
        "mock_ok",
        out_root=out_root,
        rep_dir=rep_dir,
        lock_path=lock_p,
        skip_git_clean_check=True,
        skip_live_asset_check=True,
        exe_override=fake_exe,
        plant_launcher=_make_mock_plant_launcher(),
    )
    assert man["executed_cells"] == 16
    assert man["counterfactual_starts"] == 0
    assert man["reruns"] == 0
    assert man["all_pair_prefixes_exact"] is True
    assert man["stop_reason"] == "completed_all_16_cells"
    # Verify per-tick agent_stream.csv was written!
    stream_p = out_root / "t1_s2_mock_ok/runs/T1S2_01/agent_stream.csv"
    with stream_p.open(encoding="utf-8", newline="") as f:
        srows = list(csv.DictReader(f))
    assert len(srows) == 3
    assert srows[0]["phase_before"] == "INIT_CHECK_A"
    assert int(srows[0]["cmd_op"]) == 3  # OP_GRIP open!

    # Second launch on same out_root MUST fail due to single-consumption receipt!
    with pytest.raises(rt.T1S2LaunchError, match="Single-consumption receipt"):
        rt.run_t1_s2_campaign(
            "mock_ok2",
            out_root=out_root,
            rep_dir=rep_dir,
            lock_path=lock_p,
            skip_git_clean_check=True,
            skip_live_asset_check=True,
            exe_override=fake_exe,
            plant_launcher=_make_mock_plant_launcher(),
        )

    # Prefix divergence in Block 1 (T1S2_02) MUST halt immediately after Block 1 (4 cells)!
    out_div = tmp_path / "out_div"
    rep_div = tmp_path / "rep_div"
    man_div = rt.run_t1_s2_campaign(
        "mock_div",
        out_root=out_div,
        rep_dir=rep_div,
        lock_path=lock_p,
        skip_git_clean_check=True,
        skip_live_asset_check=True,
        exe_override=fake_exe,
        plant_launcher=_make_mock_plant_launcher(inject_prefix_diff_on="T1S2_02"),
    )
    assert man_div["executed_cells"] == 4
    assert man_div["all_pair_prefixes_exact"] is False
    assert man_div["stop_reason"].startswith("prefix_divergence:block1_y1.12")


def test_t1_s2_prelaunch_lock_verifier() -> None:
    lm, mat = vt.verify_t1_s2_lock(REPO_ROOT)
    assert lm["matrix_sha256"] == "c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef"
    assert len(mat["cells"]) == 16
