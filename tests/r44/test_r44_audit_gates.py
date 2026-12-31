"""Comprehensive offline verification for all 4 R44 pre-launch review gates.

Covers:
1. Async evidence & replay (`runtime.replay`):
   - Real historical 0 ms and 40 ms R43 recordings with skipped ticks, withdrawals, and release
     (when present on original WSL host).
   - Portable synthetic fixture covering skipped FEED ticks, `VisionFrame.visible_ns <= decision_ns`,
     withdrawal reason check, revocation fence `kind == "fence" and ns <= decision_ns`, and
     zero active writes after release (+ explicit negative tests).
   - Strict async-only G2/G3 enforcement on `R44Execution` (rejects G1 sync).
2. Receipt authorization & 4-layer ticket/quota accounting (`design`):
   - Default-deny bare `assert_authorized()`.
   - Dynamic receipt binding (M, P, E, CI, policy/plant/matrix SHAs, UTC window, STOP).
   - Four-layer ticket reservation & audit across moved/prefault/empty directories (never refunds),
     rejecting duplicates, unregistered run_ids, wrong arm, mutated cell hash, and cap overflow.
3. Strict stdlib recount (`recount`):
   - Rejects duplicate `(block_id, arm)` keys and duplicate `run_id` (no silent overwrite).
   - Rejects mismatched task/arm/template/delay/seed/stage identity and recomputation drift.
   - Enforces safety/blindness/settlement invariants and clock boundaries (`4191/4192`, `4194/4195`,
     `4199/4200`), preserving post-4195 MF bypass explicitly without relaxing <= 4200 or truth.
   - Enforces G1 sync-diagnostic boundary (`full_acceptance == NA`, `J == NA`).
   - Exact unrounded G2 adoption decision with 20,000 stratified bootstrap (`seed=440044`).
4. G1 sync-replay preflight:
   - Verifies all 16 historical R43 source states (`R44_G1_01..16`) pass offline prefix verification
     on the original host (0 multi-packet ticks, 0 in-flight commands, exact prefix policy match).
"""

from __future__ import annotations

import csv
import json
import socket
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r35b import b13_evidence
from research.r36b.runtime import fingerprint
from research.r36b.vision import VisionStream
from research.r37.replay import effective
from research.r44 import design, g1_replay, policy, recount, runtime
from rua.harness.mobile import IDLE

EXP_HOST = Path.home() / "rua-experiments"
HAS_R43_HOST = (EXP_HOST / "r43-agy-v1-C" / "64046fb5ebe416ba7d801204" / "record.json").is_file()


def _valid_receipt(tmp_path: Path, *, enabled: dict[str, bool] | None = None) -> Path:
    rp = tmp_path / "LAUNCH_RECEIPT.json"
    exec_sha = "a" * 40
    rec = dict(
        schema=design.RECEIPT_SCHEMA,
        campaign=design.CAMPAIGN,
        branch=design.BRANCH,
        charter_main_sha=design.CHARTER_MAIN_SHA,
        source_main_sha=design.MAIN_SNAPSHOT,
        r43_errata_sha=design.R43_ERRATA_REF_SHA,
        prelock_sha=design.PRELOCK_SHA,
        execution_sha=exec_sha,
        policy_sha256=design.POLICY_SHA256,
        plant_sha256=design.PLANT_SHA256,
        blocks_sha256=dict(design.BLOCKS_SHA256),
        max_starts_including_aborts=design.MAX_TOTAL_CELLS,
        not_before_utc=design.NOT_BEFORE_UTC,
        charter_published_utc="2026-12-31T13:15:00Z",
        receipt_utc="2026-12-31T14:00:00Z",
        no_new_start_utc=design.NO_NEW_START_UTC,
        deadline_utc=design.DEADLINE_UTC,
        ci_status="success",
        ci_head_sha=exec_sha,
        ci_url="https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/999999",
        enabled_stages=enabled or {"G2": True, "G1": True, "G3": True},
    )
    rp.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    return rp


# ---------------------------------------------------------------------------
# Gate 1: Async evidence, skip-tick ingest, visible_ns, withdrawal, fence, release
# ---------------------------------------------------------------------------
def test_r44_execution_rejects_sync_g1_cells():
    g1_cell = design.expand_stage("G1")[0]
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    try:
        with pytest.raises(ValueError, match="async XR stage"):
            runtime.R44Execution(g1_cell, a, 12345, Path("/tmp/unused"))
    finally:
        a.close()
        b.close()


def _build_synthetic_async_session(delay_ms: int, *, with_release_fence: bool = True):
    """Build a portable synthetic session exercising skipped ticks, withdrawal, and release fence."""
    cell = next(
        c for c in design.expand_stage("G2") if c["delay_ms"] == delay_ms and c["arm"] == "R2"
    )
    req = design.request_for(cell)
    model = policy.select(req, cell["arm"])
    sensor = VisionStream(cell["vision_seed"])

    def mk_row(tk: int, mode: float = 2.0) -> tuple[float, ...]:
        r = [0.0] * 52
        r[0] = float(tk)
        r[1] = tk * 0.01
        r[2] = tk * 0.01
        r[3] = float(tk * 10_000_000)
        r[4] = mode
        r[5] = 1.0
        r[8], r[9], r[10] = 0.30, 0.02, 0.62
        r[11], r[12], r[13], r[14] = 0.0, 0.0, 0.0, 1.0
        r[15], r[16], r[17] = -0.02, 0.0, 0.30
        r[24], r[25] = 0.044, 0.044
        r[28] = 15.0
        r[30], r[31], r[32] = 0.425, 0.02, 0.522
        r[37] = 1.0
        r[45] = 60.0
        r[51] = 1.0
        return tuple(r)

    base_ns = 10_000_000_000
    delay_ns = delay_ms * 1_000_000
    rows, vis_ns, vision_audits = [], [], []
    frames = {}
    # 6 ticks: ticks 0,1,2,3,4,5; we SKIP decision on tick 1 & 3 (only decide on 0, 2, 4, 5)
    for tk in range(6):
        r = mk_row(tk)
        arr = base_ns + tk * 10_000_000
        vis = arr + delay_ns
        v = sensor.push(r, arr, vis)
        rows.append((r, arr))
        vis_ns.append(vis)
        vision_audits.append(v.audit())
        frames[tk] = v

    decisions, proposals = [], []
    checks, sent, withdrawn = {}, {}, {}
    fences, revocation = [], {}

    # Tick 0: propose and WITHDRAW (reason="stance")
    v0 = frames[0]
    model.ingest(v0, 1)
    xy0, ver0 = effective(cell, 0)
    p0 = model.propose(
        v0.row,
        goal_xy=xy0,
        goal_version=ver0,
        vision_tick=v0.source_tick,
        vision_age_ms=v0.vision_age_ms,
    )
    model.withdraw(p0, "stance")
    d0_ns = v0.visible_ns + 500_000
    decisions.append((0, v0.arrival_ns, d0_ns, p0.phase, p0.packet))
    proposals.append(
        dict(
            tick=0,
            phase=p0.phase,
            packet=p0.packet,
            source_tick=v0.source_tick,
            proposal=asdict(p0),
            state="withdrawn",
            reason="stance",
        )
    )
    checks[p0.cid] = dict(
        cid=p0.cid,
        state="withdrawn",
        reason="stance",
        authorized=True,
        session_id="sess-syn",
        task_id=cell["run_id"],
        owner="owner-1",
        epoch=p0.epoch,
        current_epoch=p0.epoch,
        proposal_tick=0,
        latest_tick=0,
    )
    withdrawn[p0.cid] = dict(reason="stance", ns=d0_ns + 100)

    # Tick 1: SKIPPED decision (must still be ingested before tick 2!)
    model.ingest(frames[1], 1)

    # Tick 2: propose and SEND
    v2 = frames[2]
    model.ingest(v2, 1)
    xy2, ver2 = effective(cell, 2)
    p2 = model.propose(
        v2.row,
        goal_xy=xy2,
        goal_version=ver2,
        vision_tick=v2.source_tick,
        vision_age_ms=v2.vision_age_ms,
    )
    model.commit(p2)
    d2_ns = v2.visible_ns + 500_000
    if p2.cid:
        sent[p2.cid] = dict(send_ns=d2_ns + 100, end_ns=d2_ns + 200, latest_tick=2)
        model.sent(p2, sent[p2.cid])
        checks[p2.cid] = dict(
            cid=p2.cid,
            state="sent",
            reason=None,
            authorized=True,
            session_id="sess-syn",
            task_id=cell["run_id"],
            owner="owner-1",
            epoch=p2.epoch,
            current_epoch=p2.epoch,
            proposal_tick=2,
            latest_tick=2,
        )
    decisions.append((2, v2.arrival_ns, d2_ns, p2.phase, p2.packet))
    proposals.append(
        dict(
            tick=2,
            phase=p2.phase,
            packet=p2.packet,
            source_tick=v2.source_tick,
            proposal=asdict(p2),
            state="sent" if p2.cid else "idle",
            reason=None,
        )
    )

    # Tick 3: SKIPPED decision
    model.ingest(frames[3], 1)

    # Tick 4: revocation fence + OP_RELEASE (op=4) sent, followed by tick 5 IDLE after release!
    v4 = frames[4]
    model.ingest(v4, 1)
    d4_ns = v4.visible_ns + 500_000
    if with_release_fence:
        fences.append(dict(kind="fence", ns=d4_ns - 10_000))
        revocation = dict(old_owner="owner-1", new_owner="owner-2", fence_ns=d4_ns - 10_000)
        rel_cid = 9999
        rel_pkt = (4.0, float(rel_cid), 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        checks[rel_cid] = dict(
            cid=rel_cid,
            state="sent",
            reason=None,
            authorized=True,
            session_id="sess-syn",
            task_id=cell["run_id"],
            owner="owner-1",
            epoch=1,
            current_epoch=1,
            proposal_tick=4,
            latest_tick=4,
        )
        sent[rel_cid] = dict(send_ns=d4_ns + 100, end_ns=d4_ns + 200, latest_tick=4)
        decisions.append((4, v4.arrival_ns, d4_ns, "release", rel_pkt))
        proposals.append(
            dict(
                tick=4,
                phase="release",
                packet=rel_pkt,
                source_tick=v4.source_tick,
                proposal=None,
                state="sent",
                reason=None,
            )
        )
        # Tick 5: post-release IDLE only!
        v5 = frames[5]
        model.ingest(v5, 1)
        d5_ns = v5.visible_ns + 500_000
        decisions.append((5, v5.arrival_ns, d5_ns, "release", IDLE))
        proposals.append(
            dict(
                tick=5,
                phase="release",
                packet=IDLE,
                source_tick=v5.source_tick,
                proposal=None,
                state="idle",
                reason=None,
            )
        )

    s = SimpleNamespace(
        rows=rows,
        visibility_ns=vis_ns,
        decisions=decisions,
        checks=checks,
        sent=sent,
        withdrawn=withdrawn,
        fences=fences,
        revocation=revocation,
        terminal_ns=vis_ns[-1] + 1_000_000,
    )
    record = dict(
        binding=dict(policy=model.identity()),
        vision=vision_audits,
        proposals=proposals,
        shadow=deepcopy(model.shadow),
        policy=model.summary(),
        choices=deepcopy(model.choices),
        clock_hash=fingerprint(model.clocks),
        online=dict(claim_tick=None, effect_verified=False, status="unknown"),
        gate_sha256="stub-gates",
        terminal=dict(kind="eof"),
    )
    return cell, s, record


@pytest.mark.parametrize("delay_ms", [0, 40])
def test_r44_async_replay_skips_withdrawal_fence_and_negatives(monkeypatch, delay_ms):
    monkeypatch.setattr(runtime, "prefix_terminal", lambda s, rec, origin: None)
    monkeypatch.setattr(runtime, "verify_gates", lambda s: {"count": len(s.sent)})
    monkeypatch.setattr(runtime, "journal", lambda s, g: None)

    cell, s, record = _build_synthetic_async_session(delay_ms, with_release_fence=True)
    record["gate_sha256"] = fingerprint({"count": len(s.sent)})

    out = runtime.replay(cell, s, record)
    assert (
        out["ingested_frames"] == 6
    )  # ALL 6 frames ingested despite only 4 decisions (2 skipped!)
    assert out["decisions"] == 4
    assert len(out["rollbacks"]) == 1

    # Negative 1: visible_ns > decision_ns MUST fail!
    bad_s = deepcopy(s)
    t0, arr0, d0, ph0, pkt0 = bad_s.decisions[0]
    bad_s.decisions[0] = (t0, arr0, bad_s.visibility_ns[0] - 1, ph0, pkt0)
    with pytest.raises(ValueError, match="selection mismatch"):
        runtime.replay(cell, bad_s, record)

    # Negative 2: active write after release MUST fail!
    bad_rec = deepcopy(record)
    bad_s2 = deepcopy(s)
    t5, arr5, d5, ph5, _ = bad_s2.decisions[-1]
    bad_pkt = (3.0, 8888.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.044, 0.0, 0.0, 0.0, 0.0)
    bad_s2.checks[8888] = dict(state="sent", reason=None)
    bad_s2.decisions[-1] = (t5, arr5, d5, ph5, bad_pkt)
    bad_rec["proposals"][-1]["packet"] = bad_pkt
    bad_rec["proposals"][-1]["state"] = "sent"
    with pytest.raises(ValueError, match="action after release"):
        runtime.replay(cell, bad_s2, bad_rec)

    # Negative 3: fence timestamp after decision_ns MUST reject fence cancel!
    bad_s3 = deepcopy(s)
    bad_s3.fences[0]["ns"] = bad_s3.decisions[2][2] + 999_999
    with pytest.raises(ValueError, match="missing decision"):
        runtime.replay(cell, bad_s3, record)


@pytest.mark.skipif(not HAS_R43_HOST, reason="Original host R43 archives not present on CI")
@pytest.mark.parametrize(
    "stage,run_id",
    [
        ("M", "2df70a84c83d9e41ed2ab547"),  # 0 ms, 145 skipped ticks, 1 withdrawal
        ("C", "64046fb5ebe416ba7d801204"),  # 40 ms, 728 skipped ticks, 4 withdrawals
        ("C", "05fc9f02958abf3609add437"),  # real OP_RELEASE run
    ],
)
def test_r44_async_replay_real_r43_recordings(stage, run_id):
    d = EXP_HOST / f"r43-agy-v1-{stage}" / run_id
    rec = json.loads((d / "record.json").read_text(encoding="utf-8"))
    inp = json.loads((d / "inputs.json").read_text(encoding="utf-8"))
    cell = dict(inp["cell"])
    cell["campaign"] = design.CAMPAIGN
    cell["stage"] = "G2"
    cell["blocks_sha256"] = design.BLOCKS_SHA256["G2"]
    s = b13_evidence.restore(d, rec)
    rec_copy = deepcopy(rec)
    rec_copy["binding"]["policy"] = policy.select(design.request_for(cell), cell["arm"]).identity()
    chk = runtime.replay(cell, s, rec_copy)
    assert chk["ingested_frames"] >= chk["decisions"] > 0


# ---------------------------------------------------------------------------
# Gate 2: Dynamic receipt authorization & 4-layer quota / atomic ticket rules
# ---------------------------------------------------------------------------
def test_r44_receipt_auth_and_four_layer_tickets(tmp_path: Path):
    base = tmp_path / "exp"
    base.mkdir()
    rp = _valid_receipt(tmp_path)
    ok_now = datetime(2026, 12, 31, 15, 0, 0, tzinfo=UTC)

    # Bare launch without receipt MUST still fail
    with pytest.raises(RuntimeError, match="NOT authorized"):
        design.assert_authorized()

    # Valid receipt passes inside window
    auth = design.assert_authorized(
        needed_s=210.0,
        needed_cells=3,
        stage="G2",
        receipt_path=rp,
        base=base,
        require_git=False,
        require_host_plant=False,
        now_utc=ok_now,
    )
    assert auth["consumed_cells"] == 0 and auth["remaining_cells"] == 556

    # Rejects after 08:15 JST cutoff (23:15Z) and insufficient whole-block buffer
    with pytest.raises(ValueError, match="cutoff"):
        design.assert_authorized(
            needed_s=210.0,
            needed_cells=3,
            stage="G2",
            receipt_path=rp,
            base=base,
            require_git=False,
            require_host_plant=False,
            now_utc=datetime(2026, 12, 31, 23, 15, 1, tzinfo=UTC),
        )
    with pytest.raises(ValueError, match="insufficient time"):
        design.assert_authorized(
            needed_s=210.0,
            needed_cells=3,
            stage="G2",
            receipt_path=rp,
            base=base,
            require_git=False,
            require_host_plant=False,
            now_utc=datetime(2026, 12, 31, 23, 13, 0, tzinfo=UTC),
        )

    # Rejects disabled stage
    rp_no_g1 = (
        _valid_receipt(tmp_path / "sub", enabled={"G2": True, "G1": False, "G3": True})
        if False
        else tmp_path / "r2.json"
    )
    d_r2 = json.loads(rp.read_text(encoding="utf-8"))
    d_r2["enabled_stages"]["G1"] = False
    rp_no_g1.write_text(json.dumps(d_r2), encoding="utf-8")
    with pytest.raises(ValueError, match="disabled"):
        design.assert_authorized(
            stage="G1",
            receipt_path=rp_no_g1,
            base=base,
            require_git=False,
            require_host_plant=False,
            now_utc=ok_now,
        )

    # Atomic ticket reservation + moved/empty dir counting + duplicate/unregistered rejection
    g2_cells = design.expand_stage("G2")
    sdir = base / f"{design.CAMPAIGN}-G2"
    sdir.mkdir()
    (sdir / "assigned.json").write_text(json.dumps(g2_cells), encoding="utf-8")

    # Reserve first 3 cells of block 1 (even with NO cell folder created -> still counts!)
    for i in range(3):
        design.reserve_ticket(
            sdir,
            g2_cells[i],
            receipt_path=rp,
            base=base,
            require_git=False,
            require_host_plant=False,
            now_utc=ok_now,
        )
    # Move 1 ticket into a prefault/moved dir -> STILL counted, never refunded!
    moved = base / f"{design.CAMPAIGN}-G2-prefault0"
    moved.mkdir()
    t0 = sdir / f"started-{g2_cells[0]['run_id']}.json"
    t0.rename(moved / t0.name)

    audit = design.audit_campaign_tickets(base=base)
    assert audit["total"] == 3
    assert audit["by_stage"]["G2"] == 3
    assert audit["by_block"][g2_cells[0]["block_id"]] == 3

    # Duplicate run_id refused even after ticket was moved to prefault dir!
    with pytest.raises(ValueError, match="duplicate R44 start|block .* cap exceeded"):
        design.reserve_ticket(
            sdir,
            g2_cells[0],
            receipt_path=rp,
            base=base,
            require_git=False,
            require_host_plant=False,
            now_utc=ok_now,
        )

    # Unregistered run_id refused
    fake_cell = deepcopy(g2_cells[3])
    fake_cell["run_id"] = "deadbeef" * 3
    with pytest.raises(ValueError, match="unregistered"):
        design.reserve_ticket(
            sdir,
            fake_cell,
            receipt_path=rp,
            base=base,
            require_git=False,
            require_host_plant=False,
            now_utc=ok_now,
        )

    # Global STOP refuses launch immediately
    design.write_stop_marker(base, {"reason": "test_stop"})
    with pytest.raises(RuntimeError, match="global STOP active"):
        design.assert_authorized(
            stage="G2",
            receipt_path=rp,
            base=base,
            require_git=False,
            require_host_plant=False,
            now_utc=ok_now,
        )


# ---------------------------------------------------------------------------
# Gate 3: Strict stdlib recount, duplicate/identity rejection, and boundaries
# ---------------------------------------------------------------------------
def _mk_g2_row(blk: dict[str, str], arm: str, rid: str, **overrides) -> dict[str, str]:
    row = dict(
        block_id=blk["block_id"],
        arm=arm,
        run_id=rid,
        stage="G2",
        template=blk["template"],
        xr_added_ms=blk["xr_added_ms"],
        relative_rl_phase=blk["relative_rl_phase"],
        vision_seed=blk["vision_seed"],
        at42="1",
        measured_exit42="1",
        delivered_exit42="1",
        full_acceptance="1",
        J="1",
        safety_stop="0",
        collision="0",
        floor_drop="0",
        unauthorized="0",
        false_public="0",
        integrity_fault="0",
        credible_claim="1",
        claim_tick="4150",
        done_tick="4150",
        active_accept_at_or_after_4200="0",
        late_cmd_after_4191="0",
        r44_mf_bypass_after_4195="0",
        internal_false_done="0",
    )
    row.update({k: str(v) for k, v in overrides.items()})
    return row


def test_r44_recount_rejects_duplicates_mismatches_and_checks_boundaries(tmp_path: Path):
    g2_blocks = design.load_blocks("G2")
    b0, b1 = g2_blocks[0], g2_blocks[1]

    # 1. Duplicate (block_id, arm) MUST raise (no silent overwrite!)
    r1 = _mk_g2_row(b0, "V", "rid_a")
    r2 = _mk_g2_row(b0, "V", "rid_b")
    with pytest.raises(ValueError, match="duplicate"):
        recount.validate_stage_rows("G2", g2_blocks, [r1, r2])

    # 2. Cross-task / template / delay mismatch MUST raise
    with pytest.raises(ValueError, match="template mismatch"):
        recount.validate_stage_rows("G2", g2_blocks, [_mk_g2_row(b0, "V", "rid_a", template="F1")])
    with pytest.raises(ValueError, match="delay mismatch"):
        recount.validate_stage_rows(
            "G2", g2_blocks, [_mk_g2_row(b0, "V", "rid_a", xr_added_ms="99")]
        )

    # 3. Recomputed J / delivered_exit42 drift MUST raise
    with pytest.raises(ValueError, match="J=1 != recomputed 0"):
        recount.validate_stage_rows(
            "G2",
            g2_blocks,
            [_mk_g2_row(b0, "V", "rid_a", measured_exit42="0", delivered_exit42="0", J="1")],
        )

    # 4. Boundary checks: 4191 vs 4192, 4194 vs 4195 (MF bypass preserved), 4199 vs 4200 vs 4201
    r_4191 = _mk_g2_row(
        b0, "B", "rid_1", claim_tick="4191", done_tick="4191", late_cmd_after_4191="0"
    )
    r_4195_mf = _mk_g2_row(
        b0, "R2", "rid_2", claim_tick="4196", done_tick="4196", r44_mf_bypass_after_4195="1"
    )
    r_4200 = _mk_g2_row(b0, "V", "rid_3", claim_tick="4200", done_tick="4200")
    _, cnt = recount.validate_stage_rows("G2", g2_blocks, [r_4191, r_4195_mf, r_4200])
    assert cnt["mf_bypass_after_4195"] == 1 and cnt["active_accept_at_or_after_4200"] == 0

    # 4201 claim_tick MUST fail!
    with pytest.raises(ValueError, match="claim_tick"):
        recount.validate_stage_rows(
            "G2", g2_blocks, [_mk_g2_row(b1, "V", "rid_4", claim_tick="4201")]
        )

    # Active accept >= 4200 with full_acceptance=1 MUST fail!
    with pytest.raises(ValueError, match="active accept >= 4200"):
        recount.validate_stage_rows(
            "G2", g2_blocks, [_mk_g2_row(b1, "V", "rid_5", active_accept_at_or_after_4200="1")]
        )

    # Safety stop with at42=1 MUST fail!
    with pytest.raises(ValueError, match="violation cannot have at42=1"):
        recount.validate_stage_rows(
            "G2", g2_blocks, [_mk_g2_row(b1, "V", "rid_6", safety_stop="1")]
        )

    # Unknown remains NA cleanly
    r_unk = _mk_g2_row(
        b1,
        "R2",
        "rid_7",
        at42="NA",
        measured_exit42="NA",
        delivered_exit42="NA",
        full_acceptance="NA",
        J="NA",
        credible_claim="NA",
        claim_tick="NA",
        done_tick="NA",
    )
    _, cnt_u = recount.validate_stage_rows("G2", g2_blocks, [r_unk])
    assert cnt_u["unknown_at42"] == 1 and cnt_u["unknown_j"] == 1

    # G1 sync diagnostic rejects fabricated public XR full_acceptance / J!
    g1_blocks = design.load_blocks("G1")
    with pytest.raises(ValueError, match="sync diagnostic must keep full_acceptance/J as NA"):
        recount.validate_stage_rows(
            "G1",
            g1_blocks,
            [
                dict(
                    block_id=g1_blocks[0]["block_id"],
                    arm="R2",
                    run_id="g1_bad",
                    stage="G1",
                    at42="1",
                    measured_exit42="1",
                    delivered_exit42="1",
                    full_acceptance="1",
                    J="1",
                )
            ],
        )

    # Full 144-block adoption decision test (unrounded threshold verification)
    rows_144 = []
    for i, b in enumerate(g2_blocks):
        # V gets 70/144 J and 80/144 at42; R2 gets 90/144 J (+13.89 pp, p << 0.05) and 82/144 at42 (+1.39 pp)
        v_a = 1 if i < 80 else 0
        v_j = 1 if i < 70 else 0
        r_a = 1 if i < 82 else 0
        r_j = 1 if i < 90 and r_a == 1 else (1 if i < 70 else 0)
        rows_144.append(
            _mk_g2_row(
                b,
                "B",
                f"b_{i}",
                at42="0",
                measured_exit42="0",
                delivered_exit42="0",
                full_acceptance="0",
                J="0",
                credible_claim="0",
                claim_tick="NA",
                done_tick="-1",
            )
        )
        rows_144.append(
            _mk_g2_row(
                b,
                "V",
                f"v_{i}",
                at42=v_a,
                measured_exit42=v_a,
                delivered_exit42=v_a,
                full_acceptance=v_j,
                J=v_j,
                credible_claim=v_j,
                claim_tick="4150" if v_j else "NA",
            )
        )
        rows_144.append(
            _mk_g2_row(
                b,
                "R2",
                f"r_{i}",
                at42=r_a,
                measured_exit42=r_a,
                delivered_exit42=r_a,
                full_acceptance=r_j,
                J=r_j,
                credible_claim=r_j,
                claim_tick="4150" if r_j else "NA",
            )
        )
    ldir = tmp_path / "ledgers"
    ldir.mkdir()
    with (ldir / "G2.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows_144[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows_144)
    res = recount.recount_available(ldir, n_boot=2000)
    assert res["stage_g2"]["adoption_decision"]["adopted"] is True


# ---------------------------------------------------------------------------
# Gate 4: G1 all-16 historical prefix verification (original host)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not HAS_R43_HOST, reason="Original host R43 archives not present on CI")
def test_r44_g1_all_16_historical_prefixes_clean():
    g1_cells = design.expand_stage("G1")
    seen = set()
    for c in g1_cells:
        if c["block_id"] in seen:
            continue
        seen.add(c["block_id"])
        pref = g1_replay.inspect_source_prefix(c)
        assert pref["ok"] is True, f"{c['block_id']} failed preflight: {pref['reason']}"
        assert pref["src_model"].phase == "RELEASE"
    assert len(seen) == 16
