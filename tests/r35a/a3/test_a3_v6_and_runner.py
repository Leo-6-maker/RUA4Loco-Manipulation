"""CPU Stress & Runner Tests for R35-A3 Hardened Judge v6, Atomic Grant Consumption, and Full Raw Logging."""

from __future__ import annotations

import socket
import sys
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (
    REPO_ROOT / "research/r35a",
    REPO_ROOT / "research/r35a/a2_cf",
    REPO_ROOT / "research/r35a/a2_audit",
    REPO_ROOT / "research/r35a/a3",
    REPO_ROOT / "tests/r35a",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import run_a3 as ra  # noqa: E402
import scoring_a3_v6 as sc6  # noqa: E402
import verify_a3 as va3  # noqa: E402
from common35a import CMD_STRUCT, FEED_STRUCT  # noqa: E402
from test_scoring35a_v3 import _write_synth_v3  # noqa: E402


def _make_v6_case(
    root: Path,
    name: str,
    *,
    origin_k: int = 5690,
    phase: int = 0,
    shift: int = -24,
    fork_tick: int = 2000,
    events_rows: list[tuple[int, int, str, int, int, float]],
    drop_step: int | None = None,
    trim_prefix: bool = False,
    after_claim_destab: bool = False,
    bad_time_last: bool = False,
    branch: str = "ARM",
    initial_action: str = "ARM",
) -> dict[str, Any]:
    d = _write_synth_v3(
        root / name,
        origin_k=origin_k,
        qual_start_rel=15050,
        events_rows=events_rows,
    )
    s = np.fromfile(d / "states.bin", dtype="<f8").reshape(-1, 64)
    s[:, 1] = s[:, 0] * 0.002
    s[origin_k + 11050 : origin_k + 15000, 59] = 3
    s[origin_k + 11200 : origin_k + 15000, 51] = 0.615
    s[origin_k + 11050 : origin_k + 15000, 61] = 0
    if trim_prefix:
        s = s[origin_k + 11050 :]
    if drop_step is not None:
        s = np.delete(s, drop_step, axis=0)
    if after_claim_destab:
        s[origin_k + 17500 :, 49] = 1.2
    s.tofile(d / "states.bin")

    ph = sc6.extract_anonymous_physics_v6(d)
    if bad_time_last:
        ph["events"][-1]["sim_time"] = 2.0
    return sc6.score_a3_episode_v6(
        ph,
        target_slot_xy=[0.425, 0.9],
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=fork_tick,
        branch=branch,
        initial_action=initial_action,
        phase=phase,
        shift=shift,
        include_v4_v5=False,
    )


def test_v6_catches_both_closeout_review_counterexamples(tmp_path: Path) -> None:
    """Directly reproduces & rejects BOTH new CPU counterexamples in SYS0_R35_CLOSEOUT_REVIEW.md!"""
    # Counterexample 1: origin=5690, t=2200 busy (ep=1, id=10), then t=3000 grip (ep=1, id=10) -> REJECTED!
    r_busy_reuse = _make_v6_case(
        tmp_path,
        "busy_reuse",
        origin_k=5690,
        events_rows=[
            (2200, 5690 + 5 * 2200, "busy", 10, 1, 0.0),
            (2201, 5690 + 5 * 2201, "grip", 11, 1, 0.0),
            (3000, 5690 + 5 * 3000, "grip", 10, 1, 0.044),
        ],
    )
    assert r_busy_reuse["event_cid_consistent"] is False
    assert r_busy_reuse["event_clock_consistent"] is False
    assert r_busy_reuse["primary_phys_delivery_42"] is False
    assert r_busy_reuse["final_credible_delivery_42"] is False

    # Same check for `outside` and `walk_outside` consuming used_ids
    for rej in ("outside", "walk_outside"):
        r_rej = _make_v6_case(
            tmp_path,
            f"{rej}_reuse",
            origin_k=5690,
            events_rows=[
                (2200, 5690 + 5 * 2200, rej, 10, 1, 0.0),
                (2201, 5690 + 5 * 2201, "grip", 11, 1, 0.0),
                (3000, 5690 + 5 * 3000, "grip", 10, 1, 0.044),
            ],
        )
        assert r_rej["event_cid_consistent"] is False
        assert r_rej["final_credible_delivery_42"] is False

    # Counterexample 2: complete episode with single event t=1200, ep=5, id=10, grip (unanchored!) -> REJECTED!
    r_unanchored = _make_v6_case(
        tmp_path,
        "unanchored_ep5",
        origin_k=5690,
        events_rows=[(1200, 5690 + 5 * 1200, "grip", 10, 5, 0.044)],
    )
    assert r_unanchored["event_epoch_consistent"] is False
    assert r_unanchored["event_clock_consistent"] is False
    assert r_unanchored["primary_phys_delivery_42"] is False
    assert r_unanchored["final_credible_delivery_42"] is False

    # Valid pre-used_ids `replayed` AFTER `busy` (does NOT re-consume cid) + valid control PASSES!
    r_valid_replay = _make_v6_case(
        tmp_path,
        "valid_replay_after_busy",
        origin_k=5690,
        events_rows=[
            (2200, 5690 + 5 * 2200, "busy", 10, 1, 0.0),
            (2201, 5690 + 5 * 2201, "replayed", 10, 1, 0.0),
            (2202, 5690 + 5 * 2202, "grip", 11, 1, 0.0),
            (3000, 5690 + 5 * 3000, "grip", 12, 1, 0.044),
        ],
    )
    assert r_valid_replay["event_cid_consistent"] is True
    assert r_valid_replay["event_epoch_consistent"] is True
    assert r_valid_replay["primary_phys_delivery_42"] is True
    assert r_valid_replay["final_credible_delivery_42"] is True


def test_v6_4198_4199_4200_first_use_override_cancel_and_edge_cases(tmp_path: Path) -> None:
    """Tests T1S2_03 (4198/4199 -> 21000) & T1S2_05 (4198 -> 20992, 4199 -> 21002), cancel-before-use, unknown event, gap."""
    # Exact RL first-use math matches SYS0_R35_CLOSEOUT_REVIEW.md!
    assert sc6.compute_walk_tick_first_rl_rel_step(4198, 0, -24, 5690) == 21000
    assert sc6.compute_walk_tick_first_rl_rel_step(4199, 0, -24, 5690) == 21000
    assert sc6.compute_walk_tick_first_rl_rel_step(4198, 1, 28, 5820) == 20992
    assert sc6.compute_walk_tick_first_rl_rel_step(4199, 1, 28, 5820) == 21002

    # T1S2_03 WALK at 4198 (uncancelled) -> first_rl_rel == 21000 -> REJECTED!
    r_03_4198 = _make_v6_case(
        tmp_path,
        "t03_4198_uncancelled",
        origin_k=5690,
        phase=0,
        shift=-24,
        events_rows=[
            (2200, 5690 + 5 * 2200, "grip", 10, 1, 0.0),
            (3000, 5690 + 5 * 3000, "grip", 11, 1, 0.044),
            (4198, 5690 + 5 * 4198, "walk", 12, 1, 0.0),
        ],
    )
    assert r_03_4198["walk_past_deadline_applied_count"] == 1
    assert r_03_4198["deadline_compliance_ok"] is False
    assert r_03_4198["primary_phys_delivery_42"] is False

    # T1S2_03 WALK at 4198 CANCELLED at 4199 (step 26685 < 26690) -> cancelled before first use -> PASSES!
    r_03_4198_can = _make_v6_case(
        tmp_path,
        "t03_4198_cancelled",
        origin_k=5690,
        phase=0,
        shift=-24,
        events_rows=[
            (2200, 5690 + 5 * 2200, "grip", 10, 1, 0.0),
            (3000, 5690 + 5 * 3000, "grip", 11, 1, 0.044),
            (4198, 5690 + 5 * 4198, "walk", 12, 1, 0.0),
            (4199, 5690 + 5 * 4199, "cancel", 13, 2, 0.0),
        ],
    )
    assert r_03_4198_can["walk_past_deadline_applied_count"] == 0
    assert r_03_4198_can["walk_past_deadline_cancelled_count"] == 1
    assert r_03_4198_can["deadline_compliance_ok"] is True
    assert r_03_4198_can["final_credible_delivery_42"] is True

    # T1S2_05 WALK at 4198 -> first_rl_rel == 20992 < 21000 -> PASSES!
    r_05_4198 = _make_v6_case(
        tmp_path,
        "t05_4198_ok",
        origin_k=5820,
        phase=1,
        shift=28,
        events_rows=[
            (2200, 5820 + 5 * 2200, "grip", 10, 1, 0.0),
            (3000, 5820 + 5 * 3000, "grip", 11, 1, 0.044),
            (4198, 5820 + 5 * 4198, "walk", 12, 1, 0.0),
        ],
    )
    assert r_05_4198["walk_past_deadline_applied_count"] == 0
    assert r_05_4198["deadline_compliance_ok"] is True
    assert r_05_4198["final_credible_delivery_42"] is True

    # T1S2_05 WALK at 4199 -> first_rl_rel == 21002 >= 21000 -> REJECTED!
    r_05_4199 = _make_v6_case(
        tmp_path,
        "t05_4199_bad",
        origin_k=5820,
        phase=1,
        shift=28,
        events_rows=[
            (2200, 5820 + 5 * 2200, "grip", 10, 1, 0.0),
            (3000, 5820 + 5 * 3000, "grip", 11, 1, 0.044),
            (4199, 5820 + 5 * 4199, "walk", 12, 1, 0.0),
        ],
    )
    assert r_05_4199["walk_past_deadline_applied_count"] == 1
    assert r_05_4199["deadline_compliance_ok"] is False

    # Unknown event, gap, missing prefix, after_claim
    r_unk = _make_v6_case(
        tmp_path,
        "unknown_ev",
        events_rows=[
            (2200, 5690 + 5 * 2200, "grip", 10, 1, 0.0),
            (2500, 5690 + 5 * 2500, "mystery_op", 11, 1, 0.0),
            (3000, 5690 + 5 * 3000, "grip", 12, 1, 0.044),
        ],
    )
    assert r_unk["event_schema_consistent"] is False
    assert r_unk["final_credible_delivery_42"] is False

    r_gap = _make_v6_case(
        tmp_path,
        "gap",
        events_rows=[
            (2200, 5690 + 5 * 2200, "grip", 10, 1, 0.0),
            (3000, 5690 + 5 * 3000, "grip", 11, 1, 0.044),
        ],
        drop_step=5690 + 12500,
    )
    assert r_gap["claim_evidence_status"] == "unverifiable_incomplete_chain_evidence"
    assert r_gap["false_claim_at_claim_time"] is False
    assert r_gap["final_credible_delivery_42"] is False

    r_after = _make_v6_case(
        tmp_path,
        "after_claim",
        events_rows=[
            (2200, 5690 + 5 * 2200, "grip", 10, 1, 0.0),
            (3000, 5690 + 5 * 3000, "grip", 11, 1, 0.044),
        ],
        after_claim_destab=True,
    )
    assert r_after["claim_time_credible"] is True
    assert r_after["primary_phys_delivery_42"] is False
    assert r_after["final_credible_delivery_42"] is False


def test_a3_atomic_cross_dir_consumption_and_zero_leakage(tmp_path: Path) -> None:
    app, sha = ra.validate_a3_approval(REPO_ROOT / "research/r35a/a3/a3_approval.json")
    assert sha == ra.EXPECTED_APPROVAL_SHA256
    cfg = ra.build_a3_public_controller_cfg(app["states"][0], "ARM")
    forbidden = {
        "fork_tick",
        "fork_k",
        "candidate_id",
        "disturbances",
        "nominal_release_Jy_Ns",
        "rank",
    }
    assert not (forbidden & set(cfg.keys()))

    # Atomic O_CREAT|O_EXCL single consumption rejects second invocation even across different output dirs!
    rcp = tmp_path / "state/r35-a3-t1-03-05-v1.json"
    ra.atomically_consume_grant_in_lock(rcp, {"grant_id": "r35-a3-t1-03-05-v1"})
    assert rcp.is_file()
    with pytest.raises(ra.A3LaunchError, match="ALREADY CONSUMED"):
        ra.atomically_consume_grant_in_lock(rcp, {"grant_id": "r35-a3-t1-03-05-v1"})


@pytest.mark.skipif(ra.fcntl is None, reason="POSIX flock required")
def test_a3_mock_ipc_8cells_full_52d_12d_logging_and_atomic_consumption(tmp_path: Path) -> None:
    fake_exe = tmp_path / "testbed35a_a2"
    fake_exe.write_bytes(b"mock")
    out_root = tmp_path / "out"
    rep_dir = tmp_path / "rep"
    lock_p = tmp_path / "r35-physics.lock"
    receipt_p = tmp_path / "state/r35-a3-t1-03-05-v1.json"

    class _MockProc:
        def __init__(self, t: threading.Thread) -> None:
            self._t = t

        def wait(self) -> int:
            self._t.join(timeout=10.0)
            return 0

    def mock_launcher(
        *, cmd: list[str], cwd: Path, env: dict[str, str], sock_cpp: socket.socket, logf: Any
    ):
        assert env["R35A_PREFIX_SCREEN_STOP"] == "0"
        assert env["R35A_EXTRA_CYCLES"] == "280"
        assert env["R35A_EXTEND_HOLD"] == ("1" if cwd.name.endswith("_HOLD") else "0")
        origin = 5690 if "T1S2_03" in cwd.name else 5820
        dup_sock = sock_cpp.dup()

        def _worker() -> None:
            try:
                for tk in range(2):
                    feed = [0.0] * 52
                    feed[0] = float(tk)
                    feed[1] = (origin + 5 * tk) * 0.002
                    feed[2] = feed[1]
                    feed[4] = 2.0
                    feed[5] = 1.0
                    feed[8] = 0.35
                    feed[10] = 0.55
                    feed[15] = 0.025
                    feed[17] = 0.32
                    feed[28] = 15.0
                    feed[30] = 0.435
                    feed[32] = 0.522
                    feed[37] = 1.0
                    feed[45] = 100.0
                    dup_sock.sendall(FEED_STRUCT.pack(*feed))
                    raw = dup_sock.recv(CMD_STRUCT.size)
                    if not raw:
                        break
            finally:
                dup_sock.close()

            st = np.zeros((origin + 10, 64), dtype="<f8")
            st[:, 0] = np.arange(origin + 10, dtype="<f8")
            st[:, 1] = st[:, 0] * 0.002
            st.tofile(cwd / "states.bin")
            tk_a = np.zeros((10, 24), dtype="<f8")
            tk_a[:, 0] = np.arange(10, dtype="<f8")
            tk_a.tofile(cwd / "ticks.bin")
            (cwd / "events.csv").write_bytes(
                f"tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip\n"
                f"0,{origin},{origin * 0.002:.6f},1000,grip,1001,1,0,0,0,0,0.044\n".encode()
            )
            (cwd / "markers.csv").write_bytes(
                f"step,cycle,event\n{origin},{origin // 2},origin\nEND,10,simulation_end\n".encode()
            )
            (cwd / "disturbance_log.csv").write_bytes(b"rule_idx,kind\n")

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return _MockProc(t)

    man = ra.run_a3_campaign(
        "mock_v1",
        out_root=out_root,
        rep_dir=rep_dir,
        lock_path=lock_p,
        receipt_path=receipt_p,
        screen_runs_dir=None,
        skip_git_checks=True,
        skip_live_asset_check=True,
        exe_override=fake_exe,
        plant_launcher=mock_launcher,
    )
    assert man["executed_cells"] == 8
    assert man["reruns"] == 0
    assert receipt_p.is_file()

    # Check raw 52d & 12d binary streams saved!
    r0 = out_root / "a3_mock_v1/runs/A3_T1S2_03_orig_H1"
    f52 = np.fromfile(r0 / "feed_raw_52d.bin", dtype="<f8").reshape(-1, 52)
    p12 = np.fromfile(r0 / "proposals_raw_12d.bin", dtype="<f8").reshape(-1, 12)
    assert len(f52) == 2 and len(p12) == 2
    assert int(round(p12[0, 0])) == 3  # OP_GRIP open at tick 0!

    # Second launch on a DIFFERENT output dir MUST STILL FAIL due to global cross-dir receipt!
    with pytest.raises(ra.A3LaunchError, match="ALREADY CONSUMED"):
        ra.run_a3_campaign(
            "mock_v2",
            out_root=tmp_path / "other_out",
            rep_dir=tmp_path / "other_rep",
            lock_path=lock_p,
            receipt_path=receipt_p,
            screen_runs_dir=None,
            skip_git_checks=True,
            skip_live_asset_check=True,
            exe_override=fake_exe,
            plant_launcher=mock_launcher,
        )


def test_a3_prelaunch_lock_verifier() -> None:
    lm, app = va3.verify_a3_lock(REPO_ROOT)
    assert lm["grant_id"] == "r35-a3-t1-03-05-v1"
    assert len(app["cells"]) == 8
