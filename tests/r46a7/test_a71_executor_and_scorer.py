"""A7.1 dual-arm sync executor, mock AF_UNIX transport, boundary, injection, suffix-swap & scorer tests.

Runs 100% on CPU with ZERO native `plant34` process launches.
"""

from __future__ import annotations

import copy
import socket
import threading
from typing import Any

import numpy as np
import pytest

from research.r36b.vision import VisionStream
from research.r46a7 import config
from research.r46a7.executor import (
    CMD_BIN_FMT,
    CMD_TOKEN_IDX,
    FEED_WIRE_FMT,
    SocketTransport,
    StrictPrefixBundle,
    compare_feed_row,
    patch_packet_token,
    run_sync_session,
)
from research.r46a7.scorer import (
    compare_pair,
    continuous_tail_lift_ms,
    evaluate_a73_continuation,
    min_obb_table_b_clearance_mm,
    score_path_and_timing,
)
from research.r46a_relift.policy_a62 import LiftStep


def _synth_feed_row(
    tick: int,
    *,
    auth: int = 2,
    epoch: int = 1,
    cid: int = 1130,
    arm_busy: float = 0.0,
    ee_x: float = 0.425,
    ee_y: float = 1.000,
    ee_z: float = 0.604,
    obj_z: float = 0.590,
    grip_half: float = 0.017,
    grip_force: float = 0.5,
    protected: float = 0.0,
    base_x: float = -0.02,
    base_y: float = 1.00,
    feet: float = 15.0,
) -> tuple[float, ...]:
    r = [0.0] * 52
    r[0] = float(tick)
    r[1] = tick * 0.01
    r[2] = tick * 0.01
    r[3] = float((tick + 1) * 10_000_000)
    r[4] = float(auth)
    r[5] = float(epoch)
    r[6] = float(cid)
    r[7] = float(arm_busy)
    r[8] = ee_x
    r[9] = ee_y
    r[10] = ee_z
    r[15] = base_x
    r[16] = base_y
    r[17] = 0.328
    r[24] = grip_half
    r[25] = grip_half
    r[28] = feet
    r[29] = protected
    r[30] = ee_x
    r[31] = ee_y
    r[32] = obj_z
    r[36] = 3.0 if (0.009 <= grip_half <= 0.026 and grip_force > 0.20) else 0.0
    r[37] = 0.0 if obj_z > 0.545 else 4.0
    r[44] = grip_force
    r[45] = 60.0
    r[47] = 1.0
    r[48] = 1.0  # identity quaternion w=1
    return tuple(r)


def _build_synthetic_bundle(
    *,
    fork_tick: int = 20,
    delay_ms: int = 0,
    lifted_at_f: bool = True,
    vision_seed: int = 12345,
    base_y: float = 1.00,
    ee_y: float = 1.000,
) -> tuple[StrictPrefixBundle, dict[int, tuple[float, ...]]]:
    """Create a pure-CPU synthetic prefix bundle in REGRASP_B_LIFT with 1 completed lift step.

    We monkeypatch `replay_arm_strict_pre_fork` in unit tests that use this tiny 20-tick synthetic
    bundle so we can exercise the exact live fork/post-fork socketpair transport in <50 ms!
    """
    obj_z = 0.592 if lifted_at_f else 0.562
    ee_z = 0.604 if lifted_at_f else 0.580
    feeds: dict[int, tuple[float, ...]] = {}
    sensor = VisionStream(vision_seed)
    pre_frames: dict[int, Any] = {}
    fork_frame: Any = None
    delay_ns = delay_ms * 1_000_000
    for tk in range(fork_tick + 1):
        row = _synth_feed_row(tk, base_y=base_y, ee_y=ee_y, ee_z=ee_z, obj_z=obj_z)
        feeds[tk] = row
        arr = int(row[3])
        vf = sensor.push(row, arr, arr + delay_ns)
        if tk < fork_tick:
            pre_frames[tk] = vf
        else:
            fork_frame = vf

    cell = {
        "block_id": "SYNTH_01",
        "run_id": "synth_run_01",
        "template": "SL",
        "delay_ms": delay_ms,
        "xr_added_ms": delay_ms,
        "vision_seed": vision_seed,
        "origin_step": 5730,
        "phase": 1,
        "relative_rl_phase": 3,
        "script_sha256": "0" * 64,
    }
    pre_cmds = {5: (1.0, 1130.0, 1.0, 0.0, 0.0, 0.08, 0.6, 0.0, 0.0, 0.0, 0.0, 0.0)}
    bundle = StrictPrefixBundle(
        source_block_id="SYNTH_01",
        source_run_id="synth_run_01",
        split="dev_r44_g2",
        template="SL",
        delay_ms=delay_ms,
        vision_seed=vision_seed,
        origin_step=5730,
        rl_phase=1,
        relative_rl_phase=3,
        fork_tick=fork_tick,
        script_sha256="0" * 64,
        source_cell=cell,
        prefix_cmds=pre_cmds,
        prefix_feeds=feeds,
        hist_pre_frames=pre_frames,
        hist_fork_frame=fork_frame,
        pre_proposals=[],
        sent_pre_map={},
        withdrawn_pre_map={},
    )
    return bundle, feeds


def _prepare_model_in_regrasp_lift(prefix: StrictPrefixBundle, arm: str):
    """Initialize a real R46A6ReliftPolicy cleanly at REGRASP_B_LIFT after 1 completed lift cmd."""
    from research.r36b.allocation import goal_history
    from research.r46a_relift.policy_a62 import select
    from rua.harness.mobile import MobileRequest

    init_gxy = goal_history(prefix.template)[0][1]
    req = MobileRequest(task_id=prefix.source_run_id, goal_xy=init_gxy, max_retries=3)
    pol = select(req, arm)
    pol._version = 1
    pol._applied = 1
    pol._last = (15, 0.15, 1)
    pol._model._go("REGRASP_B_LIFT", 4)
    pol._model.sub_iters = 1
    pol._model.last_cmd_tick = 5
    pol._b_close_confirmed_ver = 1
    pol._b_relift_entered_ver = 1
    # Ingest ONLY strictly pre-fork frames (0..f-1; NEVER ingest f!)
    for tk in sorted(prefix.hist_pre_frames):
        pol.ingest(prefix.hist_pre_frames[tk], 1)
    pol._lift_steps = (
        LiftStep(
            cid=1130,
            epoch=1,
            version=1,
            scope=pol.scope,
            phase_enter_tick=4,
            proposal_tick=4,
            write_tick=5,
            send_ns=1_000_000,
            dx=0.0,
            dy=0.0,
            dz=0.08,
            dur=0.6,
            seen_busy=True,
            active_tick=8,
            active_start_z=0.535,
            completed_tick=15,
        ),
    )
    pol._lift_domain = (pol.scope, 4)
    return pol, 1


def _run_over_unix_socketpair(
    prefix: StrictPrefixBundle,
    post_rows: list[tuple[float, ...]],
    arm: str,
    key: int,
    *,
    injected_cmds: dict[int, tuple[float, ...]] | None = None,
) -> tuple[dict[str, Any], list[tuple[int, tuple[float, ...]]]]:
    """Run `run_sync_session` over a real AF_UNIX SOCK_SEQPACKET socketpair (ZERO plant34!)."""
    host_sock, plant_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    received_cmds: list[tuple[int, tuple[float, ...]]] = []

    all_rows = [prefix.prefix_feeds[tk] for tk in range(prefix.fork_tick + 1)] + post_rows

    def _mock_plant() -> None:
        try:
            for row in all_rows:
                tk = int(round(row[0]))
                plant_sock.sendall(FEED_WIRE_FMT.pack(*row))
                raw_cmd = plant_sock.recv(CMD_BIN_FMT.size)
                if len(raw_cmd) < CMD_BIN_FMT.size:
                    break
                received_cmds.append((tk, CMD_BIN_FMT.unpack(raw_cmd)))
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            plant_sock.close()

    t = threading.Thread(target=_mock_plant, daemon=True)
    t.start()
    try:
        out = run_sync_session(
            SocketTransport(host_sock),
            prefix,
            arm=arm,
            key=key,
            injected_prefix_cmds=injected_cmds,
        )
    finally:
        host_sock.close()
        t.join(timeout=5)
    return out, received_cmds


@pytest.mark.parametrize("delay_ms", [0, 40])
def test_dual_arm_socketpair_triggered_and_negative_controls(
    monkeypatch: pytest.MonkeyPatch, delay_ms: int
) -> None:
    """Verify 0/40 ms sync scheduling, fork at f (NOT f+1), triggered divergence, and neg-ctrl parity."""
    import research.r46a7.executor as ex

    monkeypatch.setattr(ex, "replay_arm_strict_pre_fork", _prepare_model_in_regrasp_lift)
    lag = config.sync_lag_ticks(delay_ms)
    f = 20
    key = 77777

    # --- 1. Triggered source (lifted at f) ---
    bundle_t, _ = _build_synthetic_bundle(fork_tick=f, delay_ms=delay_ms, lifted_at_f=True)
    post_t = [_synth_feed_row(tk, ee_z=0.604, obj_z=0.592) for tk in range(f + 1, f + 12)]

    out_v, cmds_v = _run_over_unix_socketpair(bundle_t, post_t, "V", key)
    out_lh, cmds_lh = _run_over_unix_socketpair(bundle_t, post_t, "LIFT_handoff", key)

    # Both arms ingest f EXACTLY ONCE and match prefix/fork identically
    assert out_v["state"]["fork_exact_match"] is True
    assert out_lh["state"]["fork_exact_match"] is True
    assert out_v["state"]["fork_ingest_count"] == 1
    assert out_lh["state"]["fork_ingest_count"] == 1
    assert out_v["fork_snapshot"] == out_lh["fork_snapshot"]

    # Pre-fork wire commands (0..f-1) are byte-identical with session key ONLY on wire col 8
    pre_v = [(tk, p) for tk, p in cmds_v if tk < f]
    pre_lh = [(tk, p) for tk, p in cmds_lh if tk < f]
    assert pre_v == pre_lh
    assert dict(pre_v)[5][CMD_TOKEN_IDX] == float(key)

    # Exact divergence at tick == f: V proposes REGRASP_B_LIFT cmd #2 (queued for f+lag),
    # LIFT_handoff emits IDLE -> CHECK_ALIGN_B (zero CID, immediate commit)
    pf_v = out_v["post_proposals"][0]
    pf_lh = out_lh["post_proposals"][0]
    assert pf_v["tick"] == f and pf_v["op"] == 1 and pf_v["phase"] == "REGRASP_B_LIFT"
    assert pf_v["queued_for_tick"] == f + lag
    assert pf_lh["tick"] == f and pf_lh["op"] == 0 and pf_lh["phase"] == "CHECK_ALIGN_B"
    assert pf_lh["cid"] is None and pf_lh["verdict"] == "idle_commit"

    # Confirm V's cmd #2 hits the wire at exact f + lag, while LIFT_handoff NEVER consumed a CID
    # at f. With misaligned station-B pose (base_y=1.00 vs goal_y=1.12), CHECK_ALIGN_B re-observes
    # after f and NATIVELY selects WALK_EXEC base reposition (NOT forced immediate PRE_PLACE!).
    assert out_v["wire_sends"][0]["wire_tick"] == f + lag
    assert out_v["wire_sends"][0]["propose_tick"] == f
    lh_first_prop_tk = out_lh["wire_sends"][0]["propose_tick"]
    assert lh_first_prop_tk > f
    assert out_lh["wire_sends"][0]["wire_tick"] == lh_first_prop_tk + lag
    assert out_lh["wire_sends"][0]["cid"] == pf_v["cid"]
    assert out_lh["wire_sends"][0]["wire_12d_sha256"] != out_v["wire_sends"][0]["wire_12d_sha256"]
    assert any(
        p["phase"] == "WALK_EXEC" and p["op"] == 5 and p["tick"] == lh_first_prop_tk
        for p in out_lh["post_proposals"]
    )

    # Also test well-aligned station-B pose (base_y=1.12, ee_y=1.04 -> goal_y=1.12): CHECK_ALIGN_B
    # re-observes after f and natively enters arm placement (PRE_PLACE / DESCEND_PLACE, op=1) with unconsumed CID.
    bundle_al, _ = _build_synthetic_bundle(
        fork_tick=f, delay_ms=delay_ms, lifted_at_f=True, base_y=1.12, ee_y=1.04
    )
    post_al = [
        _synth_feed_row(tk, base_y=1.12, ee_y=1.04, ee_z=0.604, obj_z=0.592)
        for tk in range(f + 1, f + 12)
    ]
    out_al, _ = _run_over_unix_socketpair(bundle_al, post_al, "LIFT_handoff", key)
    assert out_al["post_proposals"][0]["phase"] == "CHECK_ALIGN_B"
    assert out_al["post_proposals"][0]["op"] == 0 and out_al["post_proposals"][0]["cid"] is None
    al_prop_tk = out_al["wire_sends"][0]["propose_tick"]
    assert al_prop_tk > f
    assert out_al["wire_sends"][0]["wire_tick"] == al_prop_tk + lag
    assert out_al["wire_sends"][0]["cid"] == pf_v["cid"]
    assert out_al["wire_sends"][0]["op"] == 1
    assert any(
        p["phase"] in ("PRE_PLACE", "DESCEND_PLACE") and p["tick"] == al_prop_tk
        for p in out_al["post_proposals"]
    )

    # --- 2. Negative control (NOT lifted at f -> both arms identical end-to-end!) ---
    bundle_n, _ = _build_synthetic_bundle(fork_tick=f, delay_ms=delay_ms, lifted_at_f=False)
    post_n = [_synth_feed_row(tk, ee_z=0.580, obj_z=0.562) for tk in range(f + 1, f + 12)]
    nv, n_cmds_v = _run_over_unix_socketpair(bundle_n, post_n, "V", key)
    nl, n_cmds_l = _run_over_unix_socketpair(bundle_n, post_n, "LIFT_handoff", key)
    assert n_cmds_v == n_cmds_l
    assert [p["packet_12d_sha256"] for p in nv["post_proposals"]] == [
        p["packet_12d_sha256"] for p in nl["post_proposals"]
    ]


def test_deliberate_fork_cmd_injection_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deliberately putting historical cmd #2 at tk == f into candidate queue MUST be rejected."""
    import research.r46a7.executor as ex

    monkeypatch.setattr(ex, "replay_arm_strict_pre_fork", _prepare_model_in_regrasp_lift)
    f = 20
    bundle, _ = _build_synthetic_bundle(fork_tick=f, delay_ms=0, lifted_at_f=True)
    bad_cmds = dict(bundle.prefix_cmds)
    bad_cmds[f] = (1.0, 1131.0, 1.0, 0.0, 0.0, 0.03, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="forbidden_historical_action_at_or_after_fork"):
        _run_over_unix_socketpair(bundle, [], "LIFT_handoff", 999, injected_cmds=bad_cmds)


def test_suffix_replacement_invariance_and_prewrite_arbitration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify suffix invariance AND withdrawal on protection, revocation, epoch mismatch & cutoff."""
    import research.r46a7.executor as ex

    monkeypatch.setattr(ex, "replay_arm_strict_pre_fork", _prepare_model_in_regrasp_lift)
    f = 20

    # Suffix replacement: bundle A vs bundle B (same 0..f observations & 0..f-1 actions,
    # completely unrelated post-f history not present in StrictPrefixBundle) -> identical outputs!
    b1, _ = _build_synthetic_bundle(fork_tick=f, delay_ms=40, lifted_at_f=True)
    b2 = copy.deepcopy(b1)
    post = [_synth_feed_row(tk, ee_z=0.604, obj_z=0.592) for tk in range(f + 1, f + 10)]
    o1, c1 = _run_over_unix_socketpair(b1, post, "LIFT_handoff", 42)
    o2, c2 = _run_over_unix_socketpair(b2, post, "LIFT_handoff", 42)
    assert c1 == c2 and o1["fork_snapshot"] == o2["fork_snapshot"]
    assert o1["post_proposals"] == o2["post_proposals"]

    # Withdrawal on protection at q_deliv (f + 6 = 26; protected frame is terminal per plant34.cpp)
    post_prot = [
        _synth_feed_row(tk, ee_z=0.604, obj_z=0.592, protected=(1.0 if tk == f + 6 else 0.0))
        for tk in range(f + 1, f + 7)
    ]
    op, _ = _run_over_unix_socketpair(b1, post_prot, "V", 42)
    assert op["state"]["protected_stop_tick"] == f + 6
    assert any(
        w["reason"] == "protected" and w["withdraw_tick"] == f + 6 for w in op["withdrawals"]
    )

    # Withdrawal on epoch mismatch at q_deliv
    post_ep = [
        _synth_feed_row(tk, ee_z=0.604, obj_z=0.592, epoch=(2 if tk >= f + 6 else 1))
        for tk in range(f + 1, f + 8)
    ]
    oe, _ = _run_over_unix_socketpair(b1, post_ep, "V", 42)
    assert any(w["reason"] == "epoch_mismatch" for w in oe["withdrawals"])

    # Withdrawal on EOF while queued (stop right after f+2 before f+6 delivery)
    post_eof = [_synth_feed_row(tk, ee_z=0.604, obj_z=0.592) for tk in range(f + 1, f + 3)]
    of, _ = _run_over_unix_socketpair(b1, post_eof, "V", 42)
    assert any(w["reason"] == "eof" for w in of["withdrawals"])

    # Withdrawal on t >= 4192 active-command cutoff
    b_late, _ = _build_synthetic_bundle(fork_tick=4188, delay_ms=40, lifted_at_f=True)

    # Prepare late model with completed step inside 4188
    def _prep_late(pref: StrictPrefixBundle, arm: str):
        pol, n = _prepare_model_in_regrasp_lift(pref, arm)
        return pol, n

    monkeypatch.setattr(ex, "replay_arm_strict_pre_fork", _prep_late)
    post_late = [_synth_feed_row(tk, ee_z=0.604, obj_z=0.592) for tk in range(4189, 4196)]
    ol, _ = _run_over_unix_socketpair(b_late, post_late, "V", 42)
    # deliv_tk = 4188 + 6 = 4194 >= 4192 -> immediately withdrawn at propose time!
    assert any(w["reason"] == "deadline_cutoff" for w in ol["withdrawals"])
    assert len(ol["wire_sends"]) == 0


def test_feed_comparison_token_patch_and_scorer_continuation() -> None:
    r1 = _synth_feed_row(10)
    r2 = list(r1)
    r2[3] = r1[3] + 999_999.0  # wall-clock column normalized
    ok, max_d, _, _ = compare_feed_row(tuple(r2), r1)
    assert ok is True and max_d == 0.0

    r3 = list(r1)
    r3[10] += 1e-6  # > 1e-7 continuous tol
    assert compare_feed_row(tuple(r3), r1)[0] is False

    pkt = (1.0, 5.0, 1.0, 0.0, 0.0, 0.03, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0)
    assert patch_packet_token(pkt, 12345)[CMD_TOKEN_IDX] == 12345.0

    # Continuous tail lift vs gap (proving NOT cumulative sum!)
    st = np.zeros((20, 64), dtype=np.float64)
    st[:, 51] = 0.590
    st[:, 59] = 3.0
    st[:, 61] = 0.0
    st[:, 52] = 1.0  # identity quat
    st[:, 18] = 1.0
    st[:, 22] = 1.0
    st[:, 26] = 1.0
    st[:, 15:18] = [0.425, 1.0, 0.610]
    st[12, 59] = (
        0.0  # gap at step 12 -> continuous tail ending at 19 is steps 13..19 = 7*2 = 14 ms!
    )
    assert continuous_tail_lift_ms(st, 19) == 14
    # OBB clearance: 590 - 22 - 500 = 68.0 mm
    assert abs(min_obb_table_b_clearance_mm(st) - 68.0) < 1e-6

    # Scorer & A7.3 continuation rule checks
    summ_v = {
        "state": {"arm": "V", "fork_exact_match": True, "fork_ingest_count": 1},
        "policy": {"final_phase": "RETRACT"},
        "post_proposals": [
            {"tick": 2, "phase": "REGRASP_B_LIFT", "op": 1, "cid": 200},
            {"tick": 3, "phase": "CHECK_ALIGN_B", "op": 0, "cid": None},
        ],
        "wire_sends": [{"cid": 200}],
    }
    sv = score_path_and_timing(
        st,
        [{"tick": "2", "id": "200", "event": "submit", "dz": "0.03", "dur": "0.5"}],
        None,
        summ_v,
        origin_step=0,
        fork_tick=2,
        independent_facts={"at42": False, "safe": True, "last_open_ms": None},
        independent_exit={
            "measured_exit42": False,
            "delivered_exit42": False,
            "exit_confirmed_ms": None,
        },
    )
    sl = dict(
        sv,
        arm="LIFT_handoff",
        at42=1,
        measured_exit42=1,
        delivered_exit42=1,
        check_align_b_rel_ms=0,
    )
    assert sv["J"] == "NA" and sl["J"] == "NA"
    assert "first_qual_window_end_rel_ms" in sv
    assert "fork_prop_target_abs_z_mm" in sv
    assert "lateral_dur_ms" in sv
    assert "reposition_dur_ms" in sv
    assert "transport_base_motion_mm" in sv
    assert "failure_type" in sv

    # Build 10 triggered pairs + 2 neg pairs to verify exact A7.3 continuation criteria
    p_win = compare_pair("S_01", 1, sv, sl, historical_v_at42=0)
    p_tie = compare_pair("S_02", 1, sl, sl, historical_v_at42=1)
    p_neg = compare_pair("S_11", 0, sl, sl, historical_v_at42=1)
    assert p_win["outcome_at42"] == "win" and p_win["J"] == "NA"
    assert "delta_first_qual_window_end_ms" in p_win

    # Default-disabled CLI entrypoint MUST fail closed with exit code 2 (zero physics starts)
    from research.r46a7.executor import main as exec_main

    assert exec_main([]) == 2

    pass_set = [p_win] + [p_tie] * 9 + [p_neg] * 2
    assert (
        evaluate_a73_continuation(pass_set, neg_ctrl_two_arm_exact=True, evidence_complete=True)[
            "proceed_to_new_async_design"
        ]
        is True
    )
    # Zero rescues -> MUST NOT proceed
    assert (
        evaluate_a73_continuation(
            [p_tie] * 10 + [p_neg] * 2, neg_ctrl_two_arm_exact=True, evidence_complete=True
        )["proceed_to_new_async_design"]
        is False
    )
    # Neg ctrl divergence -> MUST NOT proceed
    assert (
        evaluate_a73_continuation(pass_set, neg_ctrl_two_arm_exact=False, evidence_complete=True)[
            "proceed_to_new_async_design"
        ]
        is False
    )
