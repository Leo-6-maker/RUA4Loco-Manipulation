"""A7.0 counterexample inversion, 50 ms boundary, 3-way neg-ctrl, and sealed integrity tests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from research.r46a7 import config
from research.r46a7.verify_sources import (
    FEED_BIN_FMT,
    StrictDecisionMeta,
    StrictRecord,
    StrictWirePayload,
    TerminalEvidence,
    classify_terminal_from_fields,
    decode_exact_bytes,
    read_exact_frames,
    verify_strict_stream_pair,
)
from research.r46a_relift.fork_audit import PacketRecord as OldPacketRecord
from research.r46a_relift.fork_audit import StreamExitStatus as OldExitStatus
from research.r46a_relift.fork_audit import verify_ordered_packet_stream as old_verify_stream
from research.r46a_relift.policy_a62 import (
    LiftStep,
    evaluate_lift_handoff_gate,
)
from research.r46a_relift.shadow_a62 import FEED_BIN_FMT as OLD_FEED_FMT
from research.r46a_relift.shadow_a62 import _read_feed as old_read_feed
from rua.harness.mobile import IDLE

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "reports" / "r46a7"
CODE_DIR = ROOT / "research" / "r46a7"
TEST_DIR = ROOT / "tests" / "r46a7"


def _valid_terminal() -> TerminalEvidence:
    return classify_terminal_from_fields(
        has_terminal_record=True,
        exit_code=0,
        terminal_cause="EOFError",
        terminal_ns=2000,
        last_visible_ns=1500,
        export_ns=2500,
        markers_ended=True,
        protective_stop=False,
        tail_verified=True,
        hashes_ok=True,
    )


def _mk_strict(tick: int, phase: str, pkt: tuple[float, ...], state: str = "sent") -> StrictRecord:
    return StrictRecord(
        meta=StrictDecisionMeta(tick, phase, state, "", 1000 + tick, 900 + tick),
        wire=StrictWirePayload.from_packet(pkt),
    )


def test_counterexample_1_double_precision_old_accepts_new_rejects() -> None:
    """audit_r46a7 Counterexample #1: 0.03 vs 0.030000000001."""
    p_a = (1.0, 100.0, 1.0, 0.0, 0.0, 0.03, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0)
    p_b = (1.0, 100.0, 1.0, 0.0, 0.0, 0.030000000001, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0)
    assert p_a[5] != p_b[5]

    # OLD A6 verifier (`:.9g`) FALSELY ACCEPTS
    old_a = OldPacketRecord(10, "REGRASP_B_LIFT", 1, 100, p_a, "sent")
    old_b = OldPacketRecord(10, "REGRASP_B_LIFT", 1, 100, p_b, "sent")
    old_res = old_verify_stream(
        [old_a], [old_b], OldExitStatus(eof_seen=True, expected_min_packets=1)
    )
    assert old_res.ok is True

    # NEW A7 verifier (`<12d` 96-byte exact binary) REJECTS
    new_a = _mk_strict(10, "REGRASP_B_LIFT", p_a)
    new_b = _mk_strict(10, "REGRASP_B_LIFT", p_b)
    ok, reason, idx = verify_strict_stream_pair([new_a], [new_b], _valid_terminal())
    assert ok is False and idx == 0 and "wire_12d_bit_mismatch" in reason


def test_counterexample_2_incomplete_no_terminal_old_accepts_new_rejects() -> None:
    """audit_r46a7 Counterexample #2: 1 feed + 1 proposal without terminal record."""
    p = (0.0,) * 12
    # OLD A6 rule: eof_seen = bool(len(raw_feeds) > 0 and len(proposals) > 0) -> FALSELY ACCEPTS
    old_r = OldPacketRecord(0, "INIT", 0, None, p, "idle")
    old_eof = bool(len([0]) > 0 and len([old_r]) > 0)
    assert (
        old_verify_stream(
            [old_r], [old_r], OldExitStatus(eof_seen=old_eof, expected_min_packets=1)
        ).ok
        is True
    )

    # NEW A7 classifier REJECTS missing terminal record / unbound timestamps
    term_bad = classify_terminal_from_fields(
        has_terminal_record=False,
        exit_code=None,
        terminal_cause=None,
        terminal_ns=None,
        last_visible_ns=100,
        export_ns=None,
        markers_ended=False,
        protective_stop=False,
        tail_verified=False,
        hashes_ok=True,
    )
    assert term_bad.ok is False and term_bad.eof_class == "incomplete_no_terminal"
    rec = _mk_strict(0, "INIT", p, state="idle")
    ok, reason, _ = verify_strict_stream_pair([rec], [rec], term_bad)
    assert ok is False and "incomplete_no_terminal" in reason


def test_counterexample_3_trailing_byte_old_discards_new_rejects(tmp_path: Path) -> None:
    """audit_r46a7 Counterexample #3: 1 whole FEED frame + 1 extra trailing byte."""
    frame_bytes = OLD_FEED_FMT.pack(*([0.0] * 52), 123456)
    corrupted = frame_bytes + b"\x7f"
    fp = tmp_path / "feed.bin"
    fp.write_bytes(corrupted)

    # OLD A6 reader silently drops the trailing byte and returns 1 row
    old_rows = old_read_feed(fp)
    assert len(old_rows) == 1

    # NEW A7 whole-frame reader REJECTS partial trailing byte
    with pytest.raises(ValueError, match="partial trailing bytes"):
        read_exact_frames(fp, FEED_BIN_FMT)
    with pytest.raises(ValueError, match="partial trailing bytes"):
        decode_exact_bytes(corrupted, FEED_BIN_FMT, "feed")


def test_negative_tail_mutation_missing_mapping_and_nonfinite_rejected() -> None:
    """Additional A7.0 checks: tail mutation on neg-ctrl, missing decision mapping, non-finite."""
    p0 = (0.0,) * 12
    p1 = (1.0, 101.0, 1.0, 0.0, 0.0, 0.05, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0)
    p1_tail_mut = (1.0, 101.0, 1.0, 0.0, 0.0, 0.050000000001, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0)
    term = _valid_terminal()

    # Tail mutation after fork caught by 3-way check
    sealed = [_mk_strict(10, "REGRASP_B_LIFT", p0, "idle"), _mk_strict(4000, "RETRACT", p1, "sent")]
    cand_mut = [
        _mk_strict(10, "REGRASP_B_LIFT", p0, "idle"),
        _mk_strict(4000, "RETRACT", p1_tail_mut, "sent"),
    ]
    ok, reason, idx = verify_strict_stream_pair(sealed, cand_mut, term)
    assert ok is False and idx == 1 and "wire_12d_bit_mismatch" in reason

    # Missing decision / truncated tail caught
    ok_short, reason_short, idx_short = verify_strict_stream_pair(sealed, sealed[:1], term)
    assert ok_short is False and idx_short == 1 and "length_mismatch" in reason_short

    # Missing decision mapping (tick mismatch) caught
    wrong_tk = [
        _mk_strict(10, "REGRASP_B_LIFT", p0, "idle"),
        _mk_strict(4001, "RETRACT", p1, "sent"),
    ]
    ok_tk, reason_tk, idx_tk = verify_strict_stream_pair(sealed, wrong_tk, term)
    assert ok_tk is False and idx_tk == 1 and "tick_mismatch" in reason_tk

    # Non-finite float rejected by StrictWirePayload
    with pytest.raises(ValueError, match="non-finite"):
        StrictWirePayload.from_packet((float("nan"),) + (0.0,) * 11)


def test_exact_50ms_and_adjacent_ticks_boundary() -> None:
    """Explicit 50 ms boundary coverage (since historical 217 evals only had 30/40 ms)."""
    row = [0.0] * 52
    row[0] = 3800.0
    row[1] = 38.0
    row[2] = 38.0
    row[3] = 38_000_000_000.0
    row[4] = 2.0
    row[5] = 1.0
    row[6] = 1130.0
    row[8] = 0.425
    row[9] = 1.120
    row[10] = 0.602
    row[15] = -0.02
    row[17] = 0.328
    row[28] = 15.0
    row[32] = 0.585
    row[36] = 3.0
    row[37] = 0.0
    row[45] = 60.0
    row[47] = 1.0

    step = LiftStep(
        cid=1130,
        epoch=1,
        version=1,
        scope=("SL", 0),
        phase_enter_tick=3700,
        proposal_tick=3701,
        write_tick=3703,
        send_ns=1_000_000,
        dx=0.0,
        dy=0.0,
        dz=0.08,
        dur=0.6,
        seen_busy=True,
        active_tick=3710,
        active_start_z=0.535,
        completed_tick=3790,
    )
    pkt = (1.0, 1131.0, 1.0, 0.0, 0.0, 0.03, 0.5, 0.0)

    def _eval(age_f: float, src_tk: int, *, use_int: bool = False):
        return evaluate_lift_handoff_gate(
            tick=3800,
            phase="REGRASP_B_LIFT",
            phase_enter_tick=3700,
            goal_version=1,
            applied_version=1,
            scope=("SL", 0),
            lift_steps=(step,),
            row=tuple(row),
            vis_source_tick=src_tk,
            vis_age_ms=age_f,
            v_out_phase="REGRASP_B_LIFT",
            v_out_packet=pkt,
            v_out_reason="regrasp_b_lift",
            pending_none=True,
            writing_none=True,
            unresolved=False,
            halted=False,
            safety_stopped=False,
            aborted=False,
            use_int_tick_age=use_int,
        )

    # Adjacent ticks: 40 ms (src=3796) pass, exact 50.0 ms (src=3795) pass, >50 ms fail, 60 ms fail
    assert _eval(40.0, 3796).vote_handoff is True
    assert _eval(49.999999, 3795).vote_handoff is True
    assert _eval(50.0, 3795).vote_handoff is True
    assert _eval(50.00000000006111, 3795, use_int=False).vote_handoff is False
    assert _eval(50.00000000006111, 3795, use_int=True).vote_handoff is True
    assert _eval(60.0, 3794, use_int=False).vote_handoff is False
    assert _eval(60.0, 3794, use_int=True).vote_handoff is False


def test_default_launch_disabled_and_frozen_digests() -> None:
    assert config.DEFAULT_LAUNCHABLE is False
    with pytest.raises(PermissionError, match="NOT launchable"):
        config.assert_batch_authorized(None)
    digests = config.verify_frozen_artifacts()
    assert digests["policy_a62_py"] == config.FROZEN_POLICY_SHA256
    assert digests["sync_draft_24cells_csv"] == config.FROZEN_MATRIX_SHA256
    assert len(config.load_frozen_matrix()) == 24
    assert len(config.load_frozen_sources()) == 12
    assert config.sync_lag_ticks(0) == 2
    assert config.sync_lag_ticks(40) == 6
    assert IDLE == (0.0,) * 12


def test_stdlib_recount_sealed_and_hygiene() -> None:
    proc = subprocess.run(
        [sys.executable, "-S", "-B", "-m", "research.r46a7.recount"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    live = json.loads(proc.stdout)
    sealed = json.loads((REPORT_DIR / "recount.json").read_text(encoding="utf-8"))
    assert live == sealed
    assert sealed["new_physics_launches"] == 0
    assert sealed["default_launchable"] is False
    assert all(v == 0 for v in sealed["crlf_counts"].values())
    sc = sealed["source_check"]
    assert sc["rows"] == 12
    assert sc["all_12_sources_closed"] is True
    assert sc["triggered_10_ok"] is True
    assert sc["neg_ctrl_2_three_way_ok"] is True
    assert sc["eof_classes"] == {"normal_end": 12}
    assert sc["first_diffs"] == []
    assert sc["summary_json_matches"] is True

    forbidden = [
        "/" + "home" + "/" + "leon",
        "C:" + "\\" + "Users",
        "C:" + "/" + "Users",
        "/" + "mnt" + "/" + "c",
    ]
    for base in (CODE_DIR, TEST_DIR, REPORT_DIR):
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.suffix not in {".py", ".csv", ".json", ".md"}:
                continue
            raw = p.read_bytes()
            assert b"\r\n" not in raw, f"CRLF in {p}"
            txt = raw.decode("utf-8")
            for tok in forbidden:
                assert tok not in txt, f"Private path {tok!r} leaked in {p}"
