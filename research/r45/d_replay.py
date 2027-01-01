"""Dedicated synchronous same-prefix causal diagnostic adapter for R45 Stage D ONLY.

Implements ALL D0 charter requirements:
1. Controller internal `token` ALWAYS stays `0` (`research/r36b/policy.py#L229`); session key is
   injected ONLY at outgoing wire CmdPacket index `8` (`plant34.cpp:204`).
2. Full tick-0-to-fork replay for EACH arm (`V, V_Cap2, V_DS, V_DS_Ratio`) independently from the
   same sealed R44 G2 V source recording — ZERO attribute whitelist cloning (`_last`, `_previous`,
   `_selected`, `_d2_history`, FSM, execution memory, pending queue all 100% intact).
3. Verifies EVERY prefix FEED tick `0..fork_tick` against source `feed.bin`: continuous physical
   columns `max_abs_diff <= 1e-7`, discrete columns exact equality, monotonic clock `row[3]`
   verified separately.
4. Strictly separates proposal/queue tick, actual wire-send tick, and plant reception tick:
   buffers intermediate frames while a queued command is pending wire write (identical to XR
   single-pending invariant), calls `model.commit(p)` + `model.sent(p, ev)` ONLY at actual wire
   transmission with real monotonic wire timestamps (NEVER fabricates send receipts at queue time).
5. Always closes `channel` BEFORE `proc.wait(timeout=30)` with clean terminate/kill fallback.
6. Enforces `tail.verify_build()["original"]`, `authority.exclusive()`, receipt-bound
   `design.assert_authorized`, `reserve_ticket`, `retreat.independent` scoring (`b_relift`,
   `measured_exit42`), and STOP rules; NEVER fabricates public XR `full_acceptance` or `J` (`NA`).
"""

from __future__ import annotations

import argparse
import csv
import os
import secrets
import socket
import struct
import subprocess
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from research.r35b import b13_evidence
from research.r35b.b2.intake import load, same
from research.r36b.g1 import grade as g1_grade
from research.r36b.vision import VisionStream
from research.r37 import authority, deadline, island
from research.r37.records import check, save, sha
from research.r37.replay import effective
from research.r38 import tail
from research.r41a.runner import _freeze, _git_head
from rua.harness.mobile import IDLE

from . import design, policy, runner
from .design import request_for

FEED_FMT = struct.Struct("<52d")
CMD_FMT = struct.Struct("<12d")
FEED_BIN_FMT = struct.Struct("<52dQ")
CMD_TOKEN_IDX = 8
FORK_TOL = 1e-7

# Discrete integer physical/protocol columns in 52-double FEED packet
DISCRETE_FEED_INDICES = frozenset((0, 4, 5, 6, 7, 28, 29, 36, 37, 38, 45, 46))
# Excluded from value parity because wall-clock mono_ns is checked separately for monotonicity
CLOCK_FEED_IDX = 3


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return bytes(buf)
        buf.extend(chunk)
    return bytes(buf)


def _send_exact(sock: socket.socket, data: bytes) -> None:
    view = memoryview(data)
    sent = 0
    while sent < len(data):
        n = sock.send(view[sent:])
        if n <= 0:
            raise EOFError("socket closed during send")
        sent += n


def patch_packet_token(packet: tuple[float, ...] | list[float], key: int) -> tuple[float, ...]:
    """Inject wire session token ONLY at CmdPacket index 8 (`plant34.cpp:204`), leaving controller token=0."""
    check(len(packet) == 12, f"expected 12-double CmdPacket, got {len(packet)}")
    patched = [float(x) for x in packet]
    patched[CMD_TOKEN_IDX] = float(key)
    return tuple(patched)


def compare_feed_row(
    live: tuple[float, ...], hist: tuple[float, ...]
) -> tuple[bool, float, int, str]:
    """Compare one prefix FEED row against historical source (`<= 1e-7` cont, exact discrete)."""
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
        d = abs(live[idx] - hist[idx])
        if d > max_d:
            max_d = d
            max_i = idx
    if max_d > FORK_TOL:
        return False, max_d, max_i, f"cont_col_{max_i}_diff_{max_d:.3e}"
    return True, max_d, max_i, "ok"


def replay_arm_to_fork(
    cell: dict,
    arm: str,
    s,
    rec: dict,
    fork_tick: int,
) -> tuple[policy.R45Policy, dict[int, object]]:
    """Full tick-0-to-fork replay of `R45Policy(req, arm)` on exact historical visible records."""
    req = request_for(cell)
    model = policy.select(req, arm)
    sensor = VisionStream(int(cell["vision_seed"]))
    frames: dict[int, object] = {}
    for (row, ns), visible in zip(s.rows, s.visibility_ns, strict=True):
        vf = sensor.push(row, ns, visible)
        if not vf.protected:
            frames[vf.tick] = vf

    cursor = iter(frames.values())
    for saved, (t, _arr, _dec_ns, ph, pkt) in zip(rec["proposals"], s.decisions, strict=True):
        if t > fork_tick:
            break
        for x in cursor:
            model.ingest(x, effective(cell, x.tick)[1])
            if x.tick == t:
                break
        if saved["proposal"] is None:
            continue
        xy, ver = effective(cell, t)
        v = frames[t]
        p = model.propose(
            v.row,
            goal_xy=xy,
            goal_version=ver,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        check(
            p.packet == tuple(pkt) and p.phase == ph,
            f"prefix divergence for arm={arm} at tick={t}: {p.phase}/{p.packet} vs {ph}/{pkt}",
        )
        cid = int(pkt[1])
        st_name = "idle" if not pkt[0] else s.checks[cid]["state"]
        if st_name == "withdrawn":
            model.withdraw(p, s.withdrawn[cid]["reason"])
        elif st_name in ("idle", "sent"):
            model.commit(p)
            if p.cid:
                model.sent(p, s.sent[p.cid])
        else:
            raise ValueError(f"unresolved_in_prefix_at:{t}")

    for x in cursor:
        if x.tick > fork_tick:
            break
        model.ingest(x, effective(cell, x.tick)[1])

    check(model._model.token == 0, "controller internal token MUST remain 0")
    check(model.phase == "REGRASP_B_PRE", f"unexpected fork phase: {model.phase}")
    check(model._pending is None and model._writing is None, "pending/writing active at fork")
    return model, frames


def inspect_source_prefix(cell: dict, *, exp_root: Path | None = None) -> dict:
    """Offline D0 preflight & full prefix extraction for a sealed R44 G2 V source (0 physics)."""
    root = exp_root if exp_root is not None else design.experiments_root()
    src_dir = root / f"r44-agy-v1-{cell['source_stage']}" / cell["source_run_id"]
    fork_tick = int(cell["fork_tick"])
    for req_name in ("events.csv", "record.json", "feed.bin", "disturbances.txt"):
        if not (src_dir / req_name).is_file():
            return dict(ok=False, reason=f"missing_source_file:{req_name}")

    if sha(src_dir / "disturbances.txt") != cell["script_sha256"]:
        return dict(ok=False, reason="source_disturbances_sha_mismatch")

    rec = load(src_dir / "record.json")
    s = b13_evidence.restore(src_dir, rec)

    prop_pkt_by_cid: dict[int, tuple[float, ...]] = {}
    for p in rec["proposals"]:
        pkt = p["packet"]
        if p.get("state") == "sent" and int(pkt[0]) != 0:
            cid = int(pkt[1])
            check(cid not in prop_pkt_by_cid, f"duplicate sent cid in source: {cid}")
            prop_pkt_by_cid[cid] = tuple(float(x) for x in pkt)

    prefix_cmds: dict[int, tuple[float, ...]] = {}
    rx_ticks: list[int] = []
    ev_by_cid: dict[int, int] = {}
    with (src_dir / "events.csv").open(encoding="utf-8", newline="") as fh:
        for er in csv.DictReader(fh):
            tk = int(er["tick"])
            cid = int(er["id"])
            ev_by_cid[cid] = tk
            if tk <= fork_tick and er["event"] in ("submit", "walk", "grip", "cancel", "release"):
                rx_ticks.append(tk)
                if cid not in prop_pkt_by_cid:
                    return dict(ok=False, reason=f"missing_proposal_packet_for_cid:{cid}")
                prefix_cmds[tk] = prop_pkt_by_cid[cid]

    multi = {k: v for k, v in Counter(rx_ticks).items() if v > 1}
    if multi:
        return dict(ok=False, reason=f"multi_packet_prefix_ticks:{multi}")

    for p in rec["proposals"]:
        if p.get("state") == "sent" and int(p["tick"]) <= fork_tick and int(p["packet"][0]) != 0:
            cid = int(p["packet"][1])
            rx = ev_by_cid.get(cid, -1)
            if rx > fork_tick or rx < 0:
                return dict(ok=False, reason=f"in_flight_cmd_crossing_fork:{cid}:{p['tick']}->{rx}")

    raw_fb = (src_dir / "feed.bin").read_bytes()
    n_rows = len(raw_fb) // FEED_BIN_FMT.size
    prefix_feeds: dict[int, tuple[float, ...]] = {}
    for idx in range(n_rows):
        vals = FEED_BIN_FMT.unpack_from(raw_fb, idx * FEED_BIN_FMT.size)
        tk = int(round(vals[0]))
        if 0 <= tk <= fork_tick:
            prefix_feeds[tk] = vals[:52]
    if fork_tick not in prefix_feeds or len(prefix_feeds) < fork_tick + 1:
        return dict(ok=False, reason=f"incomplete_prefix_feed:{len(prefix_feeds)}/{fork_tick + 1}")

    # Verify full tick-0-to-fork replay on V right here (all 4 arms verified identically in D0)
    try:
        model_v, hist_frames = replay_arm_to_fork(cell, "V", s, rec, fork_tick)
    except Exception as exc:
        return dict(ok=False, reason=f"prefix_replay_failed:{type(exc).__name__}:{exc}")

    return dict(
        ok=True,
        reason="ok",
        fork_tick=fork_tick,
        fork_phase=model_v.phase,
        n_prefix_cmds=len(prefix_cmds),
        prefix_cmds=prefix_cmds,
        prefix_feeds=prefix_feeds,
        hist_frames=hist_frames,
        restored_session=s,
        source_record=rec,
    )


def run_d_cell(
    fd: int,
    root: Path,
    cell: dict,
    prefix: dict,
    assets_expected: dict,
    *,
    receipt_path: Path,
    base_dir: Path | None = None,
    require_git: bool = True,
    require_host_plant: bool = True,
    now_utc: datetime | None = None,
    repo_root: Path = design.ROOT,
) -> tuple[dict, bool, str]:
    check(cell["stage"] == "D" and cell["async_rt"] is False, "d_replay handles Stage D only")
    _tpath, tkt = design.reserve_ticket(
        root,
        cell,
        receipt_path=receipt_path,
        base=base_dir,
        require_git=require_git,
        require_host_plant=require_host_plant,
        now_utc=now_utc,
        repo_root=repo_root,
    )
    folder = root / cell["run_id"]
    folder.mkdir(mode=0o700, exist_ok=False)
    t0 = time.monotonic()

    fork_tick = int(cell["fork_tick"])
    lag_ticks = 2 + int(cell["delay_ms"]) // 10
    prefix_cmds: dict[int, tuple[float, ...]] = prefix["prefix_cmds"]
    prefix_feeds: dict[int, tuple[float, ...]] = prefix["prefix_feeds"]
    hist_frames: dict[int, object] = prefix["hist_frames"]

    def work(bound):
        bound()
        cmd, assets = island.linux.prepare(folder, cell)
        check(assets == assets_expected, "frozen controller asset drift")
        cmd[0] = str(tail.PLANT)
        if require_host_plant:
            check(sha(Path(cmd[0])) == tail.BINARY_SHA == design.PLANT_SHA256, "frozen plant drift")
        g1_grade._write(
            folder / "inputs.json",
            dict(
                cell=cell,
                assets=assets,
                actual_testbed=sha(Path(cmd[0])) if Path(cmd[0]).is_file() else tail.BINARY_SHA,
                charter_main_sha=tkt["charter_main_sha"],
                prelock_sha=tkt["prelock_sha"],
                execution_sha=tkt["execution_sha"],
                head_sha=tkt["head_sha"],
                receipt_sha256=tkt["receipt_sha256"],
                sync_diagnostic=True,
                lag_ticks=lag_ticks,
            ),
        )

        # Full tick-0-to-fork replay for THIS arm independently (zero whitelist cloning, token==0!)
        model, _ = replay_arm_to_fork(
            cell, cell["arm"], prefix["restored_session"], prefix["source_record"], fork_tick
        )
        check(model._model.token == 0, "controller token must remain 0")

        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        state: dict[str, object] = dict(
            exit_code=None,
            prefix_exact_match=True,
            prefix_max_abs_diff=0.0,
            prefix_max_diff_tick=None,
            prefix_max_diff_idx=None,
            prefix_mismatch_detail="ok",
            fork_exact_match=False,
            fork_max_abs_diff=None,
            fork_max_diff_idx=None,
            clock_monotonic_ok=True,
            active_accept_at_or_after_4200=0,
        )
        post_proposals: list[dict] = []
        wire_sends: list[dict] = []
        sensor = VisionStream(int(cell["vision_seed"]))
        delay_ns = int(cell["delay_ms"]) * 1_000_000
        prev_arr_ns = 0
        prev_row3 = -1.0
        # Pending wire delivery slot: (deliv_tk, proposal, wire_pkt) — strictly single in-flight!
        queued_cmd: tuple[int, object, tuple[float, ...]] | None = None
        buffered_frames: list[tuple[int, object, int]] = []
        proc: subprocess.Popen | None = None

        try:
            design.check_stop_free(base=base_dir)
            now_chk = now_utc.astimezone(UTC) if now_utc is not None else datetime.now(UTC)
            check(
                now_chk < design._parse_utc(design.NO_NEW_START_UTC),
                "past no-new-start cutoff right before spawn",
            )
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

            with (folder / "feed.bin").open("wb") as fb:
                while True:
                    raw = _recv_exact(channel, FEED_FMT.size)
                    if len(raw) < FEED_FMT.size:
                        break
                    row = FEED_FMT.unpack(raw)
                    tk = int(round(row[0]))
                    if row[3] <= 0.0 or row[3] < prev_row3:
                        state["clock_monotonic_ok"] = False
                    prev_row3 = row[3]
                    live_ns = max(1, int(round(row[3])))
                    arr_ns = max(prev_arr_ns, live_ns)
                    prev_arr_ns = arr_ns
                    fb.write(FEED_BIN_FMT.pack(*row, arr_ns))

                    vf = sensor.push(row, arr_ns, arr_ns + delay_ns)
                    if tk <= fork_tick:
                        hist_row = prefix_feeds.get(tk)
                        if hist_row is None:
                            state["prefix_exact_match"] = False
                            state["prefix_mismatch_detail"] = f"unexpected_prefix_tick:{tk}"
                            _send_exact(channel, CMD_FMT.pack(*IDLE))
                            break
                        row_ok, max_d, max_i, detail = compare_feed_row(row, hist_row)
                        if max_d >= float(state["prefix_max_abs_diff"]):
                            state["prefix_max_abs_diff"] = float(max_d)
                            state["prefix_max_diff_tick"] = tk
                            state["prefix_max_diff_idx"] = max_i
                        if not row_ok:
                            state["prefix_exact_match"] = False
                            state["prefix_mismatch_detail"] = f"tk={tk}:{detail}"
                            _send_exact(channel, CMD_FMT.pack(*IDLE))
                            break
                        if tk == fork_tick:
                            # Also check live VisionFrame parity at fork_tick
                            hvf = hist_frames.get(fork_tick)
                            if hvf is not None and not vf.protected and vf.row is not None:
                                v_ok, vd, vi, vdet = compare_feed_row(vf.row, hvf.row)
                                if not v_ok:
                                    state["prefix_exact_match"] = False
                                    state["prefix_mismatch_detail"] = f"fork_vis:{vdet}"
                                    _send_exact(channel, CMD_FMT.pack(*IDLE))
                                    break
                            state["fork_max_abs_diff"] = float(max_d)
                            state["fork_max_diff_idx"] = int(max_i)
                            state["fork_exact_match"] = bool(
                                state["prefix_exact_match"] and state["clock_monotonic_ok"]
                            )
                        hpkt = prefix_cmds.get(tk)
                        out_pkt = patch_packet_token(hpkt, key) if hpkt is not None else IDLE
                        _send_exact(channel, CMD_FMT.pack(*out_pkt))
                        continue

                    # Post-fork independent closed-loop execution for THIS arm
                    out_pkt = IDLE
                    if queued_cmd is not None:
                        q_deliv, q_prop, q_wire = queued_cmd
                        if tk < q_deliv:
                            if not vf.protected:
                                buffered_frames.append((tk, vf, effective(cell, tk)[1]))
                            _send_exact(channel, CMD_FMT.pack(*IDLE))
                            continue
                        # tk == q_deliv: actual wire transmission OR withdrawal BEFORE ingesting!
                        queued_cmd = None
                        if tk < 4200 and int(round(row[4])) == 2 and not row[29]:
                            out_pkt = q_wire
                            wire_t0 = time.monotonic_ns()
                            _send_exact(channel, CMD_FMT.pack(*out_pkt))
                            wire_t1 = time.monotonic_ns()
                            send_ns = min(live_ns, arr_ns)
                            model.commit(q_prop)
                            model.sent(
                                q_prop,
                                dict(
                                    latest_tick=tk,
                                    send_ns=send_ns,
                                    end_ns=max(live_ns, arr_ns) + 100,
                                    wire_send_ns=wire_t0,
                                    wire_end_ns=wire_t1,
                                ),
                            )
                            wire_sends.append(
                                dict(
                                    cid=q_prop.cid,
                                    propose_tick=q_prop.tick,
                                    wire_tick=tk,
                                    wire_send_ns=wire_t0,
                                    wire_end_ns=wire_t1,
                                    op=int(out_pkt[0]),
                                )
                            )
                        else:
                            reason = (
                                "protected"
                                if row[29]
                                else ("deadline_4200" if tk >= 4200 else "revoked")
                            )
                            model.withdraw(q_prop, reason)
                            _send_exact(channel, CMD_FMT.pack(*IDLE))
                        # Now _pending is None: drain buffered frames in exact tick order
                        for _btk, bvf, bver in buffered_frames:
                            model.ingest(bvf, bver)
                        buffered_frames.clear()
                        if not vf.protected:
                            model.ingest(vf, effective(cell, tk)[1])
                        continue

                    # Normal idle/post-write tick (no queued wire command pending)
                    if not vf.protected:
                        xy, ver = effective(cell, tk)
                        model.ingest(vf, ver)
                        if (
                            tk < 4200
                            and int(round(vf.row[4])) == 2
                            and not model.summary()["claimed_success"]
                        ):
                            p = model.propose(
                                vf.row,
                                goal_xy=xy,
                                goal_version=ver,
                                vision_tick=vf.source_tick,
                                vision_age_ms=vf.vision_age_ms,
                            )
                            check(model._model.token == 0, "controller token drift post-fork")
                            if p.cid and int(p.packet[0]) != 0:
                                deliv_tk = tk + lag_ticks
                                if deliv_tk < 4200:
                                    queued_cmd = (deliv_tk, p, patch_packet_token(p.packet, key))
                                else:
                                    model.withdraw(p, "deadline_4200")
                            else:
                                model.commit(p)
                            post_proposals.append(
                                dict(
                                    tick=tk,
                                    phase=p.phase,
                                    packet=list(p.packet),
                                    reason=p.reason,
                                    cid=p.cid,
                                    queued_for_tick=(
                                        tk + lag_ticks
                                        if (p.cid and tk + lag_ticks < 4200)
                                        else None
                                    ),
                                )
                            )
                    _send_exact(channel, CMD_FMT.pack(*IDLE))

                # Withdraw any still-queued command cleanly on EOF
                if queued_cmd is not None:
                    _, q_prop, _ = queued_cmd
                    model.withdraw(q_prop, "eof")
                    queued_cmd = None
        except Exception as exc:
            state["execution_error"] = type(exc).__name__
            state["detail"] = str(exc)[:240]
        finally:
            # Always close socket BEFORE waiting on plant34!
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
                state["exit_code"] = proc.returncode

        p_phys = _freeze(folder, cell, exit_code=state["exit_code"], summary=dict(state))
        ev_4200 = 0
        bad_tok_ev = 0
        if (folder / "events.csv").is_file():
            with (folder / "events.csv").open(encoding="utf-8", newline="") as fh:
                for er in csv.DictReader(fh):
                    if int(er["tick"]) >= 4200 and er.get("event") in (
                        "submit",
                        "walk",
                        "grip",
                        "cancel",
                        "release",
                    ):
                        ev_4200 += 1
                    if er.get("event") == "bad_token":
                        bad_tok_ev += 1
        state["active_accept_at_or_after_4200"] = ev_4200
        state["bad_token_events"] = bad_tok_ev
        pol_sum = model.summary()
        g1_grade._write(
            folder / "d_summary.json",
            dict(
                cell=cell,
                state=state,
                policy=pol_sum,
                shadow=model.shadow,
                post_proposals=post_proposals,
                wire_sends=wire_sends,
                physical=p_phys,
            ),
        )
        exit_ok = state["exit_code"] in (0, 2) and (
            state["exit_code"] == 0 or bool(p_phys.get("safety_stop"))
        )
        return (
            not any(k.endswith("error") for k in state)
            and ev_4200 == 0
            and bad_tok_ev == 0
            and exit_ok
        )

    ok = island._enter(folder, fd, work)
    cost_s = round(time.monotonic() - t0, 2)
    if not (folder / "d_summary.json").exists():
        row_u = dict(
            order=cell["order"],
            stage="D",
            block_id=cell["block_id"],
            arm=cell["arm"],
            run_id=cell["run_id"],
            source_block_id=cell["source_block_id"],
            stratum=cell["stratum"],
            delay_ms=cell["delay_ms"],
            fork_tick=cell["fork_tick"],
            sync_diagnostic=1,
            attributable=0,
            at42="NA",
            measured_exit42="NA",
            delivered_exit42="NA",
            full_acceptance="NA",
            J="NA",
            integrity_fault=1,
            cost_s=cost_s,
        )
        return row_u, False, "worker_crashed_before_d_summary"

    summ = load(folder / "d_summary.json")
    st = summ["state"]
    phys = summ["physical"]
    pol = summ["policy"]
    sh = summ["shadow"]
    ec_ev = [x for x in sh if x.get("kind") == "r45_regrasp_early_close"]
    wg_unver = sum(
        1 for s in sh if s.get("kind") == "wg_safe_retract" and s.get("action") == "unverified_halt"
    )
    at42 = None if phys.get("at42") is None else int(bool(phys["at42"]))
    exit42 = None if phys.get("measured_exit42") is None else int(bool(phys["measured_exit42"]))
    de42 = None if (at42 is None or exit42 is None) else int(at42 == 1 and exit42 == 1)

    # Read b_relift from independent.json facts when present (same source as summarize_cell)
    ind_path = folder / "independent.json"
    b_relift: object = "NA"
    if ind_path.is_file():
        ind = load(ind_path)
        facts = ind.get("facts", {})
        b_relift = (
            int(bool(facts.get("b_relift")))
            if "b_relift" in facts
            else int(bool(phys.get("b_relift")))
        )
    elif "b_relift" in phys:
        b_relift = int(bool(phys.get("b_relift")))

    pure_prefix_mismatch = (
        not bool(st["fork_exact_match"])
        and not st.get("execution_error")
        and int(st["active_accept_at_or_after_4200"]) == 0
        and int(st.get("bad_token_events", 0)) == 0
        and not bool(phys.get("safety_stop"))
        and not bool(phys.get("collision"))
    )
    integrity_fault = int(
        (not ok and not pure_prefix_mismatch)
        or bool(st.get("execution_error"))
        or int(st["active_accept_at_or_after_4200"]) > 0
        or int(st.get("bad_token_events", 0)) > 0
        or wg_unver > 0
    )

    row = dict(
        order=cell["order"],
        stage="D",
        block_id=cell["block_id"],
        arm=cell["arm"],
        run_id=cell["run_id"],
        source_block_id=cell["source_block_id"],
        stratum=cell["stratum"],
        delay_ms=cell["delay_ms"],
        fork_tick=cell["fork_tick"],
        sync_diagnostic=1,
        attributable=int(bool(st["fork_exact_match"])),
        prefix_exact_match=int(bool(st["prefix_exact_match"])),
        prefix_max_abs_diff=st["prefix_max_abs_diff"],
        fork_max_abs_diff=st["fork_max_abs_diff"],
        prefix_mismatch_detail=st["prefix_mismatch_detail"],
        clock_monotonic_ok=int(bool(st["clock_monotonic_ok"])),
        at42="NA" if (at42 is None or pure_prefix_mismatch) else at42,
        measured_exit42="NA" if (exit42 is None or pure_prefix_mismatch) else exit42,
        delivered_exit42="NA" if (de42 is None or pure_prefix_mismatch) else de42,
        full_acceptance="NA",
        J="NA",
        b_relift="NA" if pure_prefix_mismatch else b_relift,
        safety_stop=int(bool(phys.get("safety_stop"))),
        collision=int(bool(phys.get("collision"))),
        floor_drop=int(bool(phys.get("floor_drop"))),
        final_phase=pol.get("final_phase", ""),
        r45_early_close=int(bool(ec_ev)),
        r45_early_close_tick=int(ec_ev[0]["tick"]) if ec_ev else "NA",
        wg_retract_unverified=wg_unver,
        bad_token_events=int(st.get("bad_token_events", 0)),
        active_accept_at_or_after_4200=int(st["active_accept_at_or_after_4200"]),
        integrity_fault=integrity_fault,
        exec_git_sha=tkt["execution_sha"],
        head_sha=tkt["head_sha"],
        receipt_sha256=tkt["receipt_sha256"],
        cost_s=cost_s,
    )
    hard_stop = bool(
        row["safety_stop"] == 1 or row["collision"] == 1 or row["integrity_fault"] == 1
    )
    stop_reason = (
        "safety_stop"
        if row["safety_stop"] == 1
        else "collision"
        if row["collision"] == 1
        else "integrity_fault"
        if row["integrity_fault"] == 1
        else ""
    )
    return row, (not hard_stop), stop_reason


def run_stage_d(
    *,
    receipt_path: Path = design.DEFAULT_RECEIPT_PATH,
    resume: bool = False,
    base_dir: Path | None = None,
    require_git: bool = True,
    require_host_plant: bool = True,
    now_utc: datetime | None = None,
    repo_root: Path = design.ROOT,
    source_exp_root: Path | None = None,
) -> bool:
    runner.check_single_thread_blas()
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage("D")
    arms_per_block = design.STAGE_ARMS_PER_BLOCK["D"]
    root = design.target("D", base=base_dir)

    rows_out: list[dict] = []
    done_run_ids: set[str] = set()
    recent_s: list[float] = []
    stop_reason = ""
    hard_stopped = False
    prefix_mismatch_ended_d = False

    with authority.exclusive() as fd:
        init_need = arms_per_block * design.WHOLE_BLOCK_MIN_S_PER_CELL + design.WHOLE_BLOCK_EXTRA_S
        auth = design.assert_authorized(
            needed_s=init_need,
            needed_cells=arms_per_block,
            stage="D",
            base=base_dir,
            receipt_path=receipt_path,
            require_git=require_git,
            require_host_plant=require_host_plant,
            now_utc=now_utc,
            repo_root=repo_root,
        )
        if root.exists():
            check(resume, f"R45 Stage D output already exists (pass --resume): {root}")
            check(same(load(root / "assigned.json"), cells), "Stage D assigned.json drift")
            if (root / "ledger.csv").is_file():
                with (root / "ledger.csv").open(encoding="utf-8", newline="") as fh:
                    rows_out = list(csv.DictReader(fh))
                done_run_ids = {r["run_id"] for r in rows_out}
                recent_s = [
                    float(r["cost_s"]) for r in rows_out if r.get("cost_s") not in ("", "NA", None)
                ]
        else:
            root.mkdir(mode=0o700, parents=True, exist_ok=False)
            save(root / "assigned.json", cells)
            save(
                root / "preflight.json",
                dict(
                    stage="D",
                    campaign=design.CAMPAIGN,
                    charter_main_sha=design.CHARTER_MAIN_SHA,
                    prelock_sha=design.PRELOCK_SHA,
                    execution_sha=auth["execution_sha"],
                    head_sha=auth["head_sha"],
                    receipt_sha256=auth["receipt_sha256"],
                    git_head=_git_head(),
                    blocks_sha256=design.BLOCKS_SHA256,
                    policy_sha256=design.POLICY_SHA256,
                    binary_sha=tail.BINARY_SHA,
                    assets=assets_expected,
                    n_cells=len(cells),
                    utc=deadline.utc(time.time()),
                ),
            )

        existing_tickets = set(design.audit_campaign_tickets(base=base_dir)["run_ids"])
        by_block: dict[str, list[dict]] = {}
        for c in cells:
            by_block.setdefault(c["block_id"], []).append(c)

        ok_all = True
        for bid, bcells in by_block.items():
            if all(c["run_id"] in done_run_ids for c in bcells):
                continue
            prefix = inspect_source_prefix(bcells[0], exp_root=source_exp_root or base_dir)
            if not prefix["ok"]:
                stop_reason = f"stage_d_prefix_preflight_failed:{bid}:{prefix['reason']}"
                ok_all = False
                hard_stopped = True
                break
            for c in bcells:
                rid = c["run_id"]
                if rid in done_run_ids:
                    continue
                if rid in existing_tickets:
                    stop_reason = f"existing_unsettled_ticket_refused:{rid}"
                    ok_all = False
                    hard_stopped = True
                    break

                rem_in_block = arms_per_block - c["position"] + 1
                cons_s = runner._conservative_cell_s(recent_s)
                need_s = rem_in_block * cons_s + design.WHOLE_BLOCK_EXTRA_S
                try:
                    design.assert_authorized(
                        needed_s=need_s,
                        needed_cells=rem_in_block if c["position"] == 1 else 1,
                        stage="D",
                        block_id=bid,
                        run_id=rid,
                        base=base_dir,
                        receipt_path=receipt_path,
                        require_git=require_git,
                        require_host_plant=require_host_plant,
                        now_utc=now_utc,
                        repo_root=repo_root,
                    )
                except Exception as exc:
                    stop_reason = f"window_or_quota_guard: {exc}"
                    ok_all = False
                    break

                island.old.lock_fd(fd)
                print(
                    f"[R45-D {c['order']:02d}/{len(cells)}] {bid} ({c['source_block_id']}) "
                    f"arm={c['arm']} fk={c['fork_tick']} ...",
                    flush=True,
                )
                row, proceed, halt_reason = run_d_cell(
                    fd,
                    root,
                    c,
                    prefix,
                    assets_expected,
                    receipt_path=receipt_path,
                    base_dir=base_dir,
                    require_git=require_git,
                    require_host_plant=require_host_plant,
                    now_utc=now_utc,
                    repo_root=repo_root,
                )
                rows_out.append(row)
                done_run_ids.add(rid)
                existing_tickets.add(rid)
                if row.get("cost_s") not in ("", "NA", None):
                    recent_s.append(float(row["cost_s"]))
                runner._write_ledger(root / "ledger.csv", rows_out)
                print(
                    f"  -> attr={row['attributable']} at42={row['at42']} exit42={row['delivered_exit42']} "
                    f"ec={row['r45_early_close']} phase={row['final_phase']} ({row['cost_s']}s)",
                    flush=True,
                )

                if not proceed:
                    stop_reason = halt_reason
                    ok_all = False
                    hard_stopped = True
                    design.write_stop_marker(
                        base_dir,
                        dict(
                            campaign=design.CAMPAIGN,
                            stage="D",
                            order=c["order"],
                            block_id=bid,
                            arm=c["arm"],
                            run_id=rid,
                            reason=halt_reason,
                            utc=deadline.utc(time.time()),
                        ),
                    )
                    break

                # Charter D0.2: on safe prefix mismatch, mark unattributable, preserve ticket & end D!
                if int(row["attributable"]) == 0:
                    prefix_mismatch_ended_d = True
                    stop_reason = (
                        f"safe_prefix_mismatch_ended_D:{bid}:{row['prefix_mismatch_detail']}"
                    )
                    break

            if hard_stopped or prefix_mismatch_ended_d or not ok_all:
                break

        if hard_stopped and not design.stop_path(base_dir).exists():
            design.write_stop_marker(
                base_dir,
                dict(
                    campaign=design.CAMPAIGN,
                    stage="D",
                    reason=stop_reason,
                    utc=deadline.utc(time.time()),
                ),
            )
        save(
            root / "summary.json",
            dict(
                campaign=design.CAMPAIGN,
                stage="D",
                planned_cells=len(cells),
                completed_cells=len(rows_out),
                started_total_campaign=design.count_started_cells(base=base_dir),
                ok_all=ok_all,
                hard_stopped=hard_stopped,
                prefix_mismatch_ended_d=prefix_mismatch_ended_d,
                stop_reason=stop_reason,
                utc=deadline.utc(time.time()),
            ),
        )
    return ok_all


def main() -> None:
    ap = argparse.ArgumentParser(
        description="R45 Stage D synchronous same-prefix diagnostic runner"
    )
    ap.add_argument("--receipt", type=Path, default=design.DEFAULT_RECEIPT_PATH)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    ok = run_stage_d(receipt_path=args.receipt, resume=args.resume)
    raise SystemExit(0 if ok else 2)


if __name__ == "__main__":
    main()
