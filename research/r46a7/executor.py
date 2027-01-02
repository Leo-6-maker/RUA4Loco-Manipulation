"""A7.1 dual-arm synchronous causal executor for R46-A7 (DEFAULT-DISABLED for native launch).

Key boundary contract (fixing R45 d_replay.py off-by-one boundary):
  Let f = fork_tick from frozen sync_draft_24cells.csv.
  - Historical actions (`prefix_cmds`) are replayed STRICTLY for t < f (propose_tick < f AND
    rx_tick < f). Tick f is NEVER pre-loaded into `prefix_cmds`.
  - Prefix observations (`feed.bin` + live VisionFrame) are verified for 0 <= t <= f.
  - Each arm (`V` and `LIFT_handoff`) cold-starts independently, replays t < f WITHOUT
    ingesting tick f during replay, then at live t == f ingests its OWN live VisionFrame
    EXACTLY ONCE, locks `fork_snapshot`, and proposes live from t == f onward.
  - Post-fork (t >= f), each arm consumes ONLY its own live frames under the deterministic
    synchronous schedule (`lag_ticks = 2 + delay_ms // 10`, zero historical wall-clock
    control), preserving active-command cutoff t >= 4192 and 42.0 s deadline t >= 4200.
  - Supports pure-CPU mock transport (`SeqPacketTransport` / Unix socketpair) for full
    offline verification without ever spawning `plant34`.
"""

from __future__ import annotations

import csv
import hashlib
import math
import os
import secrets
import socket
import struct
import subprocess
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from research.r35b import b13_evidence
from research.r35b.b2.intake import load
from research.r36b.allocation import goal_history
from research.r36b.g1 import grade as g1_grade
from research.r36b.vision import VisionStream
from research.r37 import authority, island
from research.r37.records import check, sha
from research.r37.replay import effective
from research.r38 import tail
from research.r41a.runner import _freeze
from research.r46a_relift.policy_a62 import R46A6ReliftPolicy, select
from rua.harness.mobile import IDLE, MobileRequest

from . import config
from .verify_sources import CMD_BIN_FMT, FEED_BIN_FMT, StrictWirePayload, read_exact_frames

FEED_WIRE_FMT = struct.Struct("<52d")
CMD_TOKEN_IDX = 8
DISCRETE_FEED_INDICES = frozenset((0, 4, 5, 6, 7, 28, 29, 36, 37, 38, 45, 46))
CLOCK_FEED_IDX = 3


class SeqPacketTransport(Protocol):
    """Minimal transport interface shared by live Unix SEQPACKET sockets and CPU mocks."""

    def recv_feed(self) -> bytes: ...
    def send_cmd(self, raw_cmd: bytes) -> None: ...
    def close(self) -> None: ...


class SocketTransport:
    """Real AF_UNIX SOCK_SEQPACKET transport (for future authorized A7.3 or socketpair tests)."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock

    def recv_feed(self) -> bytes:
        buf = bytearray()
        while len(buf) < FEED_WIRE_FMT.size:
            chunk = self._sock.recv(FEED_WIRE_FMT.size - len(buf))
            if not chunk:
                return bytes(buf)
            buf.extend(chunk)
        return bytes(buf)

    def send_cmd(self, raw_cmd: bytes) -> None:
        check(len(raw_cmd) == CMD_BIN_FMT.size, f"bad cmd length: {len(raw_cmd)}")
        view = memoryview(raw_cmd)
        sent = 0
        while sent < len(raw_cmd):
            n = self._sock.send(view[sent:])
            if n <= 0:
                raise EOFError("socket closed during send")
            sent += n

    def close(self) -> None:
        self._sock.close()


@dataclass(frozen=True)
class StrictPrefixBundle:
    """Strict pre-fork bundle containing ZERO historical actions at or after `fork_tick`."""

    source_block_id: str
    source_run_id: str
    split: str
    template: str
    delay_ms: int
    vision_seed: int
    origin_step: int
    rl_phase: int
    relative_rl_phase: int
    fork_tick: int
    script_sha256: str
    source_cell: dict[str, Any]
    prefix_cmds: dict[int, tuple[float, ...]]  # strictly 0 <= rx_tick < fork_tick
    prefix_feeds: dict[int, tuple[float, ...]]  # strictly 0 <= tick <= fork_tick
    hist_pre_frames: dict[int, Any]  # VisionFrame for 0 <= tick < fork_tick
    hist_fork_frame: Any  # VisionFrame at tick == fork_tick (observation check ONLY)
    pre_proposals: list[dict[str, Any]]  # strictly tick < fork_tick
    sent_pre_map: dict[int, dict[str, Any]]  # strictly cid proposed at tick < fork_tick
    withdrawn_pre_map: dict[int, dict[str, Any]]  # strictly cid proposed at tick < fork_tick


def patch_packet_token(packet: tuple[float, ...] | list[float], key: int) -> tuple[float, ...]:
    """Inject wire session credential ONLY at index 8; controller internal token ALWAYS stays 0."""
    check(len(packet) == 12, f"expected 12-double packet, got {len(packet)}")
    patched = [float(x) for x in packet]
    patched[CMD_TOKEN_IDX] = float(key)
    return tuple(patched)


def compare_feed_row(
    live: tuple[float, ...],
    hist: tuple[float, ...],
    *,
    tol: float = config.FORK_CONT_TOL,
) -> tuple[bool, float, int, str]:
    """Compare one FEED row against historical source (exact discrete, `<= tol` continuous).

    Normalizes ONLY column 3 (monotonic wall-clock `row[3]`, audited separately for monotonicity).
    """
    if len(live) != 52 or len(hist) != 52:
        return False, float("inf"), -1, f"bad_len:{len(live)}/{len(hist)}"
    for idx in DISCRETE_FEED_INDICES:
        lv = int(round(live[idx]))
        hv = int(round(hist[idx]))
        if lv != hv:
            return False, abs(live[idx] - hist[idx]), idx, f"discrete_col_{idx}:{lv}!={hv}"
    max_d = 0.0
    max_i = 0
    for idx in range(52):
        if idx == CLOCK_FEED_IDX or idx in DISCRETE_FEED_INDICES:
            continue
        if not (math.isfinite(live[idx]) and math.isfinite(hist[idx])):
            return False, float("inf"), idx, f"nonfinite_col_{idx}"
        d = abs(live[idx] - hist[idx])
        if d > max_d:
            max_d = d
            max_i = idx
    if max_d > tol:
        return False, max_d, max_i, f"cont_col_{max_i}_diff_{max_d:.3e}"
    return True, max_d, max_i, "ok"


def extract_strict_prefix(
    src_dir: Path,
    *,
    split: str,
    fork_tick: int,
) -> StrictPrefixBundle:
    """Extract strictly bounded prefix bundle (actions t < f, observations 0 <= t <= f).

    Guarantees suffix-replacement invariance: NOTHING at t > f (and NO historical action at t == f)
    is ever stored in the returned `StrictPrefixBundle`.
    """
    for req_name in (
        "inputs.json",
        "record.json",
        "feed.bin",
        "policy.bin",
        "events.csv",
        "disturbances.txt",
    ):
        check((src_dir / req_name).is_file(), f"missing source file: {req_name}")

    inputs = load(src_dir / "inputs.json")
    cell = inputs["cell"]
    rec = load(src_dir / "record.json")
    s = b13_evidence.restore(src_dir, rec)
    script_sha = sha(src_dir / "disturbances.txt")
    check(script_sha == cell["script_sha256"], "source disturbances sha mismatch")

    # Exact whole-frame binary reads (rejects trailing bytes / non-finite floats)
    feed_rows = read_exact_frames(src_dir / "feed.bin", FEED_BIN_FMT)
    policy_rows = read_exact_frames(src_dir / "policy.bin", CMD_BIN_FMT)
    check(len(policy_rows) == len(rec["proposals"]) == len(s.decisions), "decision length drift")

    # Extract historical sent proposals STRICTLY for t < fork_tick
    prop_pkt_by_cid: dict[int, tuple[float, ...]] = {}
    pre_proposals: list[dict[str, Any]] = []
    sent_pre_map: dict[int, dict[str, Any]] = {}
    withdrawn_pre_map: dict[int, dict[str, Any]] = {}
    pre_sent_cids: list[tuple[int, int]] = []

    for saved, (t, _arr, _dec, ph, bin_pkt) in zip(rec["proposals"], s.decisions, strict=True):
        if t >= fork_tick:
            break
        wire_saved = StrictWirePayload.from_packet(saved["packet"])
        wire_bin = StrictWirePayload.from_packet(bin_pkt)
        check(wire_saved.raw_bytes_96 == wire_bin.raw_bytes_96, f"policy.bin mismatch at t={t}")
        st_name = str(saved["state"])
        pre_proposals.append(
            {
                "tick": int(t),
                "phase": str(ph),
                "packet": tuple(float(v) for v in bin_pkt),
                "state": st_name,
                "reason": saved.get("reason"),
                "has_proposal": saved.get("proposal") is not None,
            }
        )
        if wire_bin.cid is not None:
            if st_name == "sent":
                check(
                    wire_bin.cid not in prop_pkt_by_cid, f"duplicate pre-fork cid: {wire_bin.cid}"
                )
                prop_pkt_by_cid[wire_bin.cid] = tuple(float(v) for v in bin_pkt)
                sent_pre_map[wire_bin.cid] = dict(s.sent[wire_bin.cid])
                pre_sent_cids.append((wire_bin.cid, int(t)))
            elif st_name == "withdrawn":
                withdrawn_pre_map[wire_bin.cid] = dict(s.withdrawn[wire_bin.cid])

    # Extract historical accepted wire commands STRICTLY for rx_tick < fork_tick!
    prefix_cmds: dict[int, tuple[float, ...]] = {}
    rx_ticks: list[int] = []
    ev_rx_by_cid: dict[int, int] = {}
    with (src_dir / "events.csv").open("r", encoding="utf-8", newline="") as fh:
        for er in csv.DictReader(fh):
            tk = int(er["tick"])
            cid = int(er["id"])
            ev_rx_by_cid[cid] = tk
            if tk < fork_tick and er["event"] in ("submit", "walk", "grip", "cancel", "release"):
                rx_ticks.append(tk)
                check(cid in prop_pkt_by_cid, f"pre-fork event cid {cid} missing pre-fork proposal")
                prefix_cmds[tk] = prop_pkt_by_cid[cid]

    # Assert NO multi-packet tick and ZERO in-flight command crossing fork_tick
    multi = {k: v for k, v in Counter(rx_ticks).items() if v > 1}
    check(not multi, f"multi-packet pre-fork ticks: {multi}")
    for cid, ptk in pre_sent_cids:
        rx = ev_rx_by_cid.get(cid, -1)
        check(
            0 <= rx < fork_tick,
            f"in-flight cmd crossing fork_tick: cid={cid} {ptk}->{rx} vs f={fork_tick}",
        )

    # Hard boundary invariant: fork_tick MUST NOT appear in prefix_cmds
    check(fork_tick not in prefix_cmds, f"forbidden historical action at fork_tick={fork_tick}")
    check(all(tk < fork_tick for tk in prefix_cmds), "prefix_cmds contains tick >= fork_tick")

    # Observations verified through 0 <= tick <= fork_tick (and NEVER > fork_tick)
    prefix_feeds: dict[int, tuple[float, ...]] = {}
    for row in feed_rows:
        tk = int(round(row[0]))
        if 0 <= tk <= fork_tick:
            prefix_feeds[tk] = tuple(float(v) for v in row[:52])
    check(
        fork_tick in prefix_feeds and len(prefix_feeds) == fork_tick + 1,
        f"incomplete prefix feed 0..{fork_tick}: got {len(prefix_feeds)}",
    )

    sensor = VisionStream(int(cell["vision_seed"]))
    hist_pre_frames: dict[int, Any] = {}
    hist_fork_frame: Any = None
    for (row, arr_ns), vis_ns in zip(s.rows, s.visibility_ns, strict=True):
        tk = int(round(row[0]))
        if tk > fork_tick:
            break
        vf = sensor.push(row, arr_ns, vis_ns)
        if not vf.protected:
            if tk < fork_tick:
                hist_pre_frames[tk] = vf
            elif tk == fork_tick:
                hist_fork_frame = vf
    check(
        hist_fork_frame is not None, f"missing non-protected VisionFrame at fork_tick={fork_tick}"
    )

    return StrictPrefixBundle(
        source_block_id=str(cell["block_id"]),
        source_run_id=str(cell["run_id"]),
        split=split,
        template=str(cell["template"]),
        delay_ms=int(cell.get("xr_added_ms", cell.get("delay_ms", 0))),
        vision_seed=int(cell["vision_seed"]),
        origin_step=int(cell["origin_step"]),
        rl_phase=int(cell["phase"]),
        relative_rl_phase=int(cell["relative_rl_phase"]),
        fork_tick=fork_tick,
        script_sha256=script_sha,
        source_cell=dict(cell),
        prefix_cmds=prefix_cmds,
        prefix_feeds=prefix_feeds,
        hist_pre_frames=hist_pre_frames,
        hist_fork_frame=hist_fork_frame,
        pre_proposals=pre_proposals,
        sent_pre_map=sent_pre_map,
        withdrawn_pre_map=withdrawn_pre_map,
    )


def replay_arm_strict_pre_fork(
    prefix: StrictPrefixBundle,
    arm: str,
) -> tuple[R46A6ReliftPolicy, int]:
    """Cold-start `R46A6ReliftPolicy(req, arm)` and replay STRICTLY t < fork_tick.

    Does NOT ingest `tick == fork_tick` so the live loop ingests `fork_tick` EXACTLY ONCE.
    Returns `(model, n_pre_proposals_verified)`.
    """
    check(arm in config.ALLOWED_ARMS, f"invalid arm: {arm}")
    req = MobileRequest(
        task_id=prefix.source_run_id,
        goal_xy=goal_history(prefix.template)[0][1],
        max_retries=3,
    )
    model = select(req, arm)
    pre_frames_ordered = [prefix.hist_pre_frames[k] for k in sorted(prefix.hist_pre_frames)]
    cur_idx = 0
    verified = 0

    for pp in prefix.pre_proposals:
        t = int(pp["tick"])
        check(t < prefix.fork_tick, f"proposal tick {t} >= fork_tick {prefix.fork_tick}")
        while cur_idx < len(pre_frames_ordered) and pre_frames_ordered[cur_idx].tick <= t:
            x = pre_frames_ordered[cur_idx]
            cur_idx += 1
            _, gv_x = effective(prefix.source_cell, x.tick)
            model.ingest(x, gv_x)
        if not pp["has_proposal"]:
            continue
        vf = prefix.hist_pre_frames[t]
        xy, ver = effective(prefix.source_cell, t)
        p = model.propose(
            vf.row,
            goal_xy=xy,
            goal_version=ver,
            vision_tick=vf.source_tick,
            vision_age_ms=vf.vision_age_ms,
        )
        want_w = StrictWirePayload.from_packet(pp["packet"])
        got_w = StrictWirePayload.from_packet(p.packet)
        check(
            got_w.raw_bytes_96 == want_w.raw_bytes_96 and p.phase == pp["phase"],
            f"pre-fork divergence arm={arm} t={t}: {p.phase} vs {pp['phase']}",
        )
        verified += 1
        st_name = pp["state"]
        if st_name == "withdrawn":
            cid = int(round(pp["packet"][1]))
            reason = str(pp["reason"] or prefix.withdrawn_pre_map[cid]["reason"])
            model.withdraw(p, reason)
        elif st_name in ("idle", "sent"):
            model.commit(p)
            if p.cid is not None:
                model.sent(p, prefix.sent_pre_map[int(p.cid)])
        else:
            raise ValueError(f"unresolved_in_pre_fork_at:{t}")

    # Drain remaining strictly pre-fork frames (< fork_tick ONLY; NEVER ingest fork_tick!)
    while cur_idx < len(pre_frames_ordered):
        x = pre_frames_ordered[cur_idx]
        cur_idx += 1
        check(x.tick < prefix.fork_tick, "pre-fork frame leaked >= fork_tick")
        _, gv_x = effective(prefix.source_cell, x.tick)
        model.ingest(x, gv_x)

    check(model._model.token == 0, "controller internal token MUST remain 0")
    check(
        model._pending is None and model._writing is None and not model._unresolved,
        "dirty boundary state",
    )
    check(model.phase == "REGRASP_B_LIFT", f"unexpected pre-fork phase: {model.phase}")
    return model, verified


def _is_active_motion_op(op: int) -> bool:
    return op in (1, 3, 5)


def run_sync_session(
    transport: SeqPacketTransport,
    prefix: StrictPrefixBundle,
    *,
    arm: str,
    key: int,
    feed_out_path: Path | None = None,
    injected_prefix_cmds: dict[int, tuple[float, ...]] | None = None,
) -> dict[str, Any]:
    """Execute one cold-start arm over `SeqPacketTransport` (mock CPU or authorized native plant).

    Boundary rules:
      - `tk < f`: verify live FEED vs `prefix.prefix_feeds[tk]`, send `prefix.prefix_cmds.get(tk)`
        (or IDLE). Historical action at `tk == f` is FORBIDDEN (enforced by check).
      - `tk == f`: verify live FEED + live VisionFrame vs historical `f`, ingest live `vf`
        EXACTLY ONCE, lock `fork_snapshot`, and immediately run live proposal + scheduling.
      - `tk > f`: arm consumes ONLY its own live frames under deterministic `lag_ticks = 2 + delay_ms//10`.
    """
    f = prefix.fork_tick
    lag_ticks = config.sync_lag_ticks(prefix.delay_ms)
    cmds_table = prefix.prefix_cmds if injected_prefix_cmds is None else injected_prefix_cmds

    # Hard guard against historical fork-tick injection (catches deliberate injection tests!)
    if f in cmds_table or any(tk >= f for tk in cmds_table):
        raise ValueError(f"forbidden_historical_action_at_or_after_fork:f={f}")

    model, n_pre_verified = replay_arm_strict_pre_fork(prefix, arm)
    sensor = VisionStream(prefix.vision_seed)
    delay_ns = prefix.delay_ms * 1_000_000

    state: dict[str, Any] = {
        "arm": arm,
        "source_block_id": prefix.source_block_id,
        "source_run_id": prefix.source_run_id,
        "fork_tick": f,
        "delay_ms": prefix.delay_ms,
        "sync_lag_ticks": lag_ticks,
        "n_pre_proposals_verified": n_pre_verified,
        "prefix_exact_match": True,
        "prefix_max_abs_diff": 0.0,
        "prefix_max_diff_tick": None,
        "prefix_max_diff_idx": None,
        "prefix_mismatch_detail": "ok",
        "fork_exact_match": False,
        "fork_max_abs_diff": None,
        "fork_max_diff_idx": None,
        "fork_vis_max_abs_diff": None,
        "fork_ingest_count": 0,
        "clock_monotonic_ok": True,
        "last_feed_tick": None,
        "protected_stop_tick": None,
        "eof_clean": False,
    }
    fork_snapshot: dict[str, Any] | None = None
    post_proposals: list[dict[str, Any]] = []
    wire_sends: list[dict[str, Any]] = []
    withdrawals: list[dict[str, Any]] = []
    buffered_frames: list[tuple[int, Any, int]] = []
    # Single in-flight pending wire command: (deliv_tk, proposal, wire_pkt_with_token)
    queued_cmd: tuple[int, Any, tuple[float, ...]] | None = None

    prev_arr_ns = 0
    prev_row3 = -1.0
    fb_fh = feed_out_path.open("wb") if feed_out_path is not None else None
    try:
        while True:
            raw = transport.recv_feed()
            if len(raw) == 0:
                state["eof_clean"] = True
                break
            if len(raw) < FEED_WIRE_FMT.size:
                state["eof_clean"] = False
                state["execution_error"] = f"partial_wire_feed:{len(raw)}"
                break
            row = FEED_WIRE_FMT.unpack(raw)
            tk = int(round(row[0]))
            state["last_feed_tick"] = tk
            if row[3] <= 0.0 or row[3] < prev_row3:
                state["clock_monotonic_ok"] = False
            prev_row3 = row[3]
            live_ns = max(1, int(round(row[3])))
            arr_ns = max(prev_arr_ns, live_ns)
            prev_arr_ns = arr_ns
            if fb_fh is not None:
                fb_fh.write(FEED_BIN_FMT.pack(*row, arr_ns))

            # Live deterministic VisionStream (zero historical wall-clock feedback!)
            vf = sensor.push(row, arr_ns, arr_ns + delay_ns)
            if vf.protected and state["protected_stop_tick"] is None:
                state["protected_stop_tick"] = tk

            # 1. Strict prefix phase: 0 <= tk < f (replay historical actions ONLY for tk < f!)
            if tk < f:
                hist_row = prefix.prefix_feeds.get(tk)
                if hist_row is None:
                    state["prefix_exact_match"] = False
                    state["prefix_mismatch_detail"] = f"unexpected_prefix_tick:{tk}"
                    transport.send_cmd(CMD_BIN_FMT.pack(*IDLE))
                    break
                row_ok, max_d, max_i, detail = compare_feed_row(row, hist_row)
                if max_d >= float(state["prefix_max_abs_diff"]):
                    state["prefix_max_abs_diff"] = float(max_d)
                    state["prefix_max_diff_tick"] = tk
                    state["prefix_max_diff_idx"] = max_i
                if not row_ok:
                    state["prefix_exact_match"] = False
                    state["prefix_mismatch_detail"] = f"tk={tk}:{detail}"
                    transport.send_cmd(CMD_BIN_FMT.pack(*IDLE))
                    break
                hpkt = cmds_table.get(tk)
                out_pkt = patch_packet_token(hpkt, key) if hpkt is not None else IDLE
                transport.send_cmd(CMD_BIN_FMT.pack(*out_pkt))
                continue

            # 2. Exact fork tick tk == f: verify observation parity, lock state, then DIVERGE LIVE!
            if tk == f:
                hist_row = prefix.prefix_feeds.get(f)
                row_ok, max_d, max_i, detail = compare_feed_row(row, hist_row)
                if max_d >= float(state["prefix_max_abs_diff"]):
                    state["prefix_max_abs_diff"] = float(max_d)
                    state["prefix_max_diff_tick"] = f
                    state["prefix_max_diff_idx"] = max_i
                vis_ok = False
                vis_d = float("inf")
                vis_detail = "protected_at_fork"
                if (
                    not vf.protected
                    and vf.row is not None
                    and prefix.hist_fork_frame.row is not None
                ):
                    vis_ok, vis_d, _vi, vis_detail = compare_feed_row(
                        vf.row, prefix.hist_fork_frame.row
                    )
                state["fork_max_abs_diff"] = float(max_d)
                state["fork_max_diff_idx"] = int(max_i)
                state["fork_vis_max_abs_diff"] = float(vis_d) if math.isfinite(vis_d) else None
                if not (row_ok and vis_ok):
                    state["prefix_exact_match"] = False
                    state["prefix_mismatch_detail"] = (
                        f"fork_feed:{detail}" if not row_ok else f"fork_vis:{vis_detail}"
                    )
                    transport.send_cmd(CMD_BIN_FMT.pack(*IDLE))
                    break
                state["fork_exact_match"] = bool(
                    state["prefix_exact_match"] and state["clock_monotonic_ok"]
                )
                # Lock complete pre-decision boundary snapshot (before live propose at tk == f)
                fork_snapshot = {
                    "origin_step": prefix.origin_step,
                    "fork_tick": f,
                    "fork_step": prefix.origin_step + f * 5,
                    "rl_phase": prefix.rl_phase,
                    "relative_rl_phase": prefix.relative_rl_phase,
                    "vision_seed": prefix.vision_seed,
                    "vision_tape_sha256": sensor.tape_sha256,
                    "delay_ms": prefix.delay_ms,
                    "sync_lag_ticks": lag_ticks,
                    "goal_version": int(model._version),
                    "applied_version": int(model._applied),
                    "epoch": int(round(row[5])),
                    "phase": str(model.phase),
                    "active_cid": int(round(row[6])),
                    "next_cid": getattr(model._model, "next_cid", None),
                    "sub_iters": int(model._model.sub_iters),
                    "pending_none": model._pending is None,
                    "writing_none": model._writing is None,
                    "unresolved": bool(model._unresolved),
                    "n_lift_steps": len(model._lift_steps),
                    "completed_lift_cids": [
                        int(st.cid) for st in model._lift_steps if st.completed_tick is not None
                    ],
                    "normalized_fields": [
                        "feed_col_3_mono_ns",
                        "arrival_ns",
                        "visible_ns",
                        "cmd_col_8_token",
                    ],
                    "internal_solver_state": "reconstructed_via_cold_prefix_replay_unlogged_in_source",
                }
                # Fall straight into live post-fork decision handling at tk == f!
                state["fork_ingest_count"] += 1

            # 3. Post-fork independent closed-loop execution (tk >= f)
            if queued_cmd is not None:
                q_deliv, q_prop, q_wire = queued_cmd
                if tk < q_deliv:
                    if not vf.protected:
                        buffered_frames.append((tk, vf, effective(prefix.source_cell, tk)[1]))
                    transport.send_cmd(CMD_BIN_FMT.pack(*IDLE))
                    continue

                # tk == q_deliv: pre-write arbitration BEFORE ingesting buffered frames!
                queued_cmd = None
                q_op = int(round(q_wire[0]))
                q_epoch = int(round(q_wire[2]))
                cur_epoch = int(round(row[5]))
                cutoff_ok = (
                    tk < config.ACTIVE_CMD_CUTOFF_TICK
                    if _is_active_motion_op(q_op)
                    else tk < config.DEADLINE_TICK
                )
                pre_write_ok = (
                    cutoff_ok
                    and int(round(row[4])) == 2
                    and row[29] == 0.0
                    and cur_epoch == q_epoch
                    and not model._halted
                )
                if pre_write_ok:
                    wire_t0 = time.monotonic_ns()
                    transport.send_cmd(CMD_BIN_FMT.pack(*q_wire))
                    wire_t1 = time.monotonic_ns()
                    send_ns = min(live_ns, arr_ns)
                    model.commit(q_prop)
                    model.sent(
                        q_prop,
                        {
                            "latest_tick": tk,
                            "send_ns": send_ns,
                            "end_ns": max(live_ns, arr_ns) + 100,
                            "wire_send_ns": wire_t0,
                            "wire_end_ns": wire_t1,
                        },
                    )
                    wire_sends.append(
                        {
                            "cid": q_prop.cid,
                            "op": q_op,
                            "epoch": q_epoch,
                            "propose_tick": int(q_prop.tick),
                            "wire_tick": tk,
                            "pre_write_verdict": "allow",
                            "wire_12d_sha256": hashlib.sha256(
                                StrictWirePayload.from_packet(q_prop.packet).raw_bytes_96
                            ).hexdigest(),
                        }
                    )
                else:
                    reason = (
                        "protected"
                        if row[29] != 0.0
                        else (
                            "deadline_cutoff"
                            if not cutoff_ok
                            else ("epoch_mismatch" if cur_epoch != q_epoch else "revoked")
                        )
                    )
                    model.withdraw(q_prop, reason)
                    withdrawals.append(
                        {
                            "cid": q_prop.cid,
                            "op": q_op,
                            "propose_tick": int(q_prop.tick),
                            "withdraw_tick": tk,
                            "reason": reason,
                        }
                    )
                    transport.send_cmd(CMD_BIN_FMT.pack(*IDLE))

                # Drain buffered intermediate frames in strict tick order now that _pending is None
                for _btk, bvf, bver in buffered_frames:
                    model.ingest(bvf, bver)
                buffered_frames.clear()
                if not vf.protected:
                    model.ingest(vf, effective(prefix.source_cell, tk)[1])
                continue

            # Normal idle / post-write tick at tk >= f (no queued command pending)
            if not vf.protected:
                xy, ver = effective(prefix.source_cell, tk)
                model.ingest(vf, ver)
                if (
                    tk < config.DEADLINE_TICK
                    and int(round(vf.row[4])) == 2
                    and not model._halted
                    and not model._unresolved
                    and model._pending is None
                    and model._writing is None
                    and not model.summary()["claimed_success"]
                ):
                    p = model.propose(
                        vf.row,
                        goal_xy=xy,
                        goal_version=ver,
                        vision_tick=vf.source_tick,
                        vision_age_ms=vf.vision_age_ms,
                    )
                    check(model._model.token == 0, "controller internal token drifted post-fork")
                    p_op = int(round(float(p.packet[0])))
                    queued_for: int | None = None
                    verdict = "idle_commit"
                    if p.cid is not None and p_op != 0:
                        deliv_tk = tk + lag_ticks
                        limit_tk = (
                            config.ACTIVE_CMD_CUTOFF_TICK
                            if _is_active_motion_op(p_op)
                            else config.DEADLINE_TICK
                        )
                        if deliv_tk < limit_tk:
                            queued_cmd = (deliv_tk, p, patch_packet_token(p.packet, key))
                            queued_for = deliv_tk
                            verdict = "queued"
                        else:
                            model.withdraw(p, "deadline_cutoff")
                            withdrawals.append(
                                {
                                    "cid": p.cid,
                                    "op": p_op,
                                    "propose_tick": tk,
                                    "withdraw_tick": tk,
                                    "reason": "deadline_cutoff",
                                }
                            )
                            verdict = "withdrawn_deadline_cutoff"
                    else:
                        model.commit(p)
                    post_proposals.append(
                        {
                            "tick": tk,
                            "phase": str(p.phase),
                            "op": p_op,
                            "cid": p.cid,
                            "packet": [float(v) for v in p.packet],
                            "packet_12d_sha256": hashlib.sha256(
                                StrictWirePayload.from_packet(p.packet).raw_bytes_96
                            ).hexdigest(),
                            "reason": str(p.reason),
                            "visible_source_tick": vf.source_tick,
                            "vision_age_ms": vf.vision_age_ms,
                            "queued_for_tick": queued_for,
                            "verdict": verdict,
                        }
                    )
            transport.send_cmd(CMD_BIN_FMT.pack(*IDLE))

        if queued_cmd is not None:
            _, q_prop, q_wire = queued_cmd
            model.withdraw(q_prop, "eof")
            withdrawals.append(
                {
                    "cid": q_prop.cid,
                    "op": int(round(q_wire[0])),
                    "propose_tick": int(q_prop.tick),
                    "withdraw_tick": state["last_feed_tick"],
                    "reason": "eof",
                }
            )
            queued_cmd = None
    finally:
        if fb_fh is not None:
            fb_fh.close()

    return {
        "state": state,
        "fork_snapshot": fork_snapshot,
        "policy": model.summary(),
        "shadow": list(model.shadow),
        "post_proposals": post_proposals,
        "wire_sends": wire_sends,
        "withdrawals": withdrawals,
    }


def run_authorized_native_cell(
    fd: int,
    out_root: Path,
    cell_row: dict[str, str],
    prefix: StrictPrefixBundle,
    *,
    ticket_path: Path | None = None,
) -> dict[str, Any]:
    """Native isolated MuJoCo runner for future A7.3 ONLY (fail-closed without ticket)."""
    tkt = config.assert_batch_authorized(ticket_path)
    config.verify_frozen_artifacts()
    build_proof = tail.verify_build()
    assets_expected = build_proof["original"]

    arm = cell_row["arm"]
    run_id = f"a7_{cell_row['candidate_id']}_{arm}_{secrets.token_hex(4)}"
    folder = out_root / run_id
    folder.mkdir(mode=0o700, exist_ok=False)

    exec_cell = dict(prefix.source_cell)
    exec_cell.update(
        run_id=run_id,
        arm=arm,
        stage="A7",
        async_rt=False,
        delay_ms=prefix.delay_ms,
        fork_tick=prefix.fork_tick,
    )

    def work(bound) -> bool:
        bound()
        cmd, assets = island.linux.prepare(folder, exec_cell)
        check(assets == assets_expected, "frozen controller asset drift")
        cmd[0] = str(tail.PLANT)
        check(sha(Path(cmd[0])) == tail.BINARY_SHA == config.FROZEN_PLANT_SHA256, "plant drift")
        g1_grade._write(
            folder / "inputs.json",
            {
                "cell": exec_cell,
                "assets": assets,
                "ticket": tkt,
                "policy_sha256": config.FROZEN_POLICY_SHA256,
                "matrix_sha256": config.FROZEN_MATRIX_SHA256,
                "sync_lag_ticks": config.sync_lag_ticks(prefix.delay_ms),
            },
        )
        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        proc: subprocess.Popen | None = None
        session_out: dict[str, Any] = {}
        exit_code: int | None = None
        try:
            env = dict(
                os.environ,
                R34_ISLAND="1",
                CHANNEL=str(child.fileno()),
                TOKEN=str(key),
                OCS2_CODEGEN_DIR=str(folder / "cache"),
                ASYNC_REALTIME="0",
            )
            with (folder / "plant.log").open("xb") as log:
                proc = subprocess.Popen(
                    cmd,
                    cwd=folder,
                    pass_fds=[child.fileno()],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            child.close()
            session_out = run_sync_session(
                SocketTransport(channel),
                prefix,
                arm=arm,
                key=key,
                feed_out_path=folder / "feed.bin",
            )
        finally:
            channel.close()
            child.close()
            if proc is not None:
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                exit_code = proc.returncode
        phys = _freeze(folder, exec_cell, exit_code=exit_code, summary=session_out.get("state", {}))
        g1_grade._write(
            folder / "a7_summary.json",
            {**session_out, "exit_code": exit_code, "physical": phys},
        )
        return exit_code in (0, 2)

    with authority.exclusive():
        island._enter(folder, fd, work)
    return load(folder / "a7_summary.json")


def main(argv: list[str] | None = None) -> int:
    """Default-disabled CLI entrypoint for future authorized A7.3 batch runs.

    Refuses launch immediately when `ticket_path` is omitted or invalid (0 physics starts).
    """
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="R46-A7 dual-arm sync executor (DEFAULT-DISABLED; requires signed A7.3 ticket)."
    )
    parser.add_argument(
        "--ticket",
        type=Path,
        default=None,
        help="Path to signed single-batch A7.3 authorization ticket JSON.",
    )
    args = parser.parse_args(argv)
    try:
        config.assert_batch_authorized(args.ticket)
    except PermissionError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(
        "REFUSED: batch orchestrator must be invoked via an authorized A7.3 release runner.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
