"""Dedicated synchronous same-prefix causal diagnostic adapter for R45 Stage D ONLY.

Fixes BOTH bugs discovered in R44 `g1_replay.py`:
1. `CmdPacket.token` is index `8` (`plant34.cpp:204`: `op, id, version, v0, v1, v2, dur_s,
   grip_m, token, r0, r1, r2`), NOT index `11` (which caused `bad_token` in R44 G1 Cell #1).
2. Explicitly calls `channel.close()` BEFORE `proc.wait(timeout=30)` so early termination on a
   determinism mismatch NEVER hangs 30 s waiting for `plant34` to receive EOF.
3. Advances a live `VisionStream(vision_seed)` from tick 0 anchored to live monotonic `row[3]`
   and records `send_ns = min(int(round(row[3])), arr_ns)` so `R40Policy.ingest` confirmation
   (`min(r[3], frame.arrival_ns) >= d.send_ns`) ALWAYS succeeds post-fork regardless of host uptime.
4. NEVER fabricates public XR `full_acceptance` or `J` (both remain `"NA"`, `sync_diagnostic=1`).
"""

from __future__ import annotations

import argparse
import csv
import os
import secrets
import shutil
import socket
import struct
import subprocess
import time
from collections import Counter
from copy import deepcopy
from pathlib import Path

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
from research.r44.policy import R44Policy
from rua.harness.mobile import IDLE

from . import design, policy
from .design import request_for

FEED_FMT = struct.Struct("<52d")
CMD_FMT = struct.Struct("<12d")
FEED_BIN_FMT = struct.Struct("<52dQ")
CMD_TOKEN_IDX = 8
FORK_TOL = 1e-7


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
    """Patch CmdPacket token field at exact index 8 (`plant34.cpp:204`)."""
    check(len(packet) == 12, f"expected 12-double CmdPacket, got {len(packet)}")
    patched = list(float(x) for x in packet)
    patched[CMD_TOKEN_IDX] = float(key)
    return tuple(patched)


def inspect_source_prefix(cell: dict, *, exp_root: Path | None = None) -> dict:
    """Offline preflight & prefix extraction from a sealed R44 G2 V source run (0 physics starts)."""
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
            prop_pkt_by_cid[int(pkt[1])] = tuple(float(x) for x in pkt)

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
    fork_feed: tuple[float, ...] | None = None
    for idx in range(n_rows):
        vals = FEED_BIN_FMT.unpack_from(raw_fb, idx * FEED_BIN_FMT.size)
        if int(round(vals[0])) == fork_tick:
            fork_feed = vals[:52]
            break
    if fork_feed is None:
        return dict(ok=False, reason=f"missing_fork_tick_in_feed:{fork_tick}")

    # Reconstruct frozen V policy state cleanly up to fork_tick (in REGRASP_B_PRE idle!)
    req = request_for(cell)
    src_model = R44Policy(req, "V")
    sensor = VisionStream(int(cell["vision_seed"]))
    frames: dict[int, object] = {}
    for (row, ns), visible in zip(s.rows, s.visibility_ns, strict=True):
        vf = sensor.push(row, ns, visible)
        if not vf.protected:
            frames[vf.tick] = vf

    cursor = iter(frames.values())
    for saved, (t, _arr, _dec_ns, _ph, pkt) in zip(rec["proposals"], s.decisions, strict=True):
        if t > fork_tick:
            break
        for x in cursor:
            src_model.ingest(x, effective(cell, x.tick)[1])
            if x.tick == t:
                break
        if saved["proposal"] is None:
            continue
        xy, ver = effective(cell, t)
        v = frames[t]
        p = src_model.propose(
            v.row,
            goal_xy=xy,
            goal_version=ver,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        cid = int(pkt[1])
        st_name = "idle" if not pkt[0] else s.checks[cid]["state"]
        if st_name == "withdrawn":
            src_model.withdraw(p, s.withdrawn[cid]["reason"])
        elif st_name in ("idle", "sent"):
            src_model.commit(p)
            if p.cid:
                src_model.sent(p, s.sent[p.cid])
        else:
            return dict(ok=False, reason=f"unresolved_in_prefix_at:{t}")

    for x in cursor:
        if x.tick > fork_tick:
            break
        src_model.ingest(x, effective(cell, x.tick)[1])

    if src_model.phase != "REGRASP_B_PRE":
        return dict(ok=False, reason=f"unexpected_fork_phase:{src_model.phase}")
    if src_model._pending is not None or src_model._writing is not None:
        return dict(ok=False, reason="pending_or_writing_at_fork")

    return dict(
        ok=True,
        reason="ok",
        fork_tick=fork_tick,
        fork_phase=src_model.phase,
        n_prefix_cmds=len(prefix_cmds),
        prefix_cmds=prefix_cmds,
        fork_feed=fork_feed,
        src_model=src_model,
    )


def _clone_policy_for_arm(src_model: R44Policy, req, arm: str) -> policy.R45Policy:
    """Instantiate R45Policy(req, arm) and transplant committed V state at fork_tick."""
    dst = policy.select(req, arm)
    for attr in (
        "_model",
        "_applied",
        "_version",
        "_pending",
        "_writing",
        "_unresolved",
        "_halted",
        "scope",
        "reviewed",
        "_grasp_steps",
        "_grasp_phase",
        "_grasp_scope",
        "_verify_views",
        "_verify_holds",
        "_verify_domain",
        "_cd_reviewed",
        "_eo_release",
        "_eo_up",
        "_eo_opportunity",
        "_eo_history",
        "_eo_finished",
        "_eo_close_on_commit",
        "_wg_retract_active",
        "_wg_retract_box",
        "_wg_retract_steps",
        "_wg_retract_cid",
        "_wg_retract_sent_tick",
        "_wg_retract_seen_active",
        "_wg_retract_pending_box",
        "_base_x_hist",
        "_nose_backoff_count",
        "_nose_backoff_last_tick",
        "_wg_retract_unverified",
        "_wg_retract_unverified_reason",
        "current",
        "shadow",
        "choices",
        "clocks",
    ):
        if hasattr(src_model, attr):
            setattr(dst, attr, deepcopy(getattr(src_model, attr)))
    return dst


def run_d_cell(
    root: Path,
    cell: dict,
    prefix: dict,
    assets_expected: dict,
    fd: int,
    *,
    base: Path | None = None,
) -> tuple[dict, bool, str]:
    check(cell["stage"] == "D" and cell["async_rt"] is False, "d_replay handles Stage D only")
    design.reserve_ticket(root, cell, base=base)
    folder = root / cell["run_id"]
    folder.mkdir(mode=0o700, exist_ok=False)
    t0 = time.monotonic()

    fork_tick = int(cell["fork_tick"])
    lag_ticks = 2 + int(cell["delay_ms"]) // 10
    prefix_cmds: dict[int, tuple[float, ...]] = prefix["prefix_cmds"]
    fork_feed_ref: tuple[float, ...] = prefix["fork_feed"]
    req = request_for(cell)

    def work(bound):
        bound()
        cmd, assets = island.linux.prepare(folder, cell)
        check(assets == assets_expected, "frozen controller asset drift")
        cmd[0] = str(tail.PLANT)
        check(sha(Path(cmd[0])) == tail.BINARY_SHA == design.PLANT_SHA256, "frozen plant drift")
        g1_grade._write(
            folder / "inputs.json",
            dict(
                cell=cell,
                assets=assets,
                actual_testbed=tail.BINARY_SHA,
                policy_sha256=design.POLICY_SHA256,
                sync_diagnostic=True,
                lag_ticks=lag_ticks,
            ),
        )

        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        state: dict[str, object] = dict(
            exit_code=None,
            fork_exact_match=False,
            fork_max_abs_diff=None,
            fork_max_diff_idx=None,
            active_accept_at_or_after_4200=0,
        )
        post_proposals: list[dict] = []
        model = _clone_policy_for_arm(prefix["src_model"], req, cell["arm"])
        model._model.token = key
        # Live VisionStream from tick 0 anchored to live row[3] monotonic clock
        sensor = VisionStream(int(cell["vision_seed"]))
        cmd_queue: dict[int, tuple[float, ...]] = {}
        delay_ns = int(cell["delay_ms"]) * 1_000_000
        prev_arr_ns = 0
        proc: subprocess.Popen | None = None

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

            with (folder / "feed.bin").open("wb") as fb:
                while True:
                    raw = _recv_exact(channel, FEED_FMT.size)
                    if len(raw) < FEED_FMT.size:
                        break
                    row = FEED_FMT.unpack(raw)
                    tk = int(round(row[0]))
                    live_ns = max(1, int(round(row[3])))
                    arr_ns = max(prev_arr_ns, live_ns)
                    prev_arr_ns = arr_ns
                    fb.write(FEED_BIN_FMT.pack(*row, arr_ns))

                    vf = sensor.push(row, arr_ns, arr_ns + delay_ns)
                    if tk <= fork_tick:
                        if tk == fork_tick:
                            diffs = [
                                (abs(row[i] - fork_feed_ref[i]), i) for i in range(52) if i != 3
                            ]
                            max_d, max_i = max(diffs, key=lambda x: x[0])
                            state["fork_max_abs_diff"] = float(max_d)
                            state["fork_max_diff_idx"] = int(max_i)
                            state["fork_exact_match"] = bool(max_d <= FORK_TOL)
                            if not vf.protected:
                                model.current = vf
                            if not state["fork_exact_match"]:
                                _send_exact(channel, CMD_FMT.pack(*IDLE))
                                break
                        hpkt = prefix_cmds.get(tk)
                        out_pkt = patch_packet_token(hpkt, key) if hpkt is not None else IDLE
                        _send_exact(channel, CMD_FMT.pack(*out_pkt))
                        continue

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
                            if p.cid and int(p.packet[0]) != 0:
                                deliv_tk = tk + lag_ticks
                                while deliv_tk in cmd_queue and deliv_tk < 4200:
                                    deliv_tk += 1
                                if deliv_tk < 4200:
                                    model.commit(p)
                                    cmd_queue[deliv_tk] = patch_packet_token(p.packet, key)
                                    send_ns = min(live_ns, arr_ns)
                                    model.sent(
                                        p,
                                        dict(
                                            latest_tick=tk,
                                            send_ns=send_ns,
                                            end_ns=send_ns + 100,
                                        ),
                                    )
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
                                )
                            )

                    out_pkt = cmd_queue.pop(tk, IDLE) if tk < 4200 else IDLE
                    _send_exact(channel, CMD_FMT.pack(*out_pkt))
        except Exception as exc:
            state["execution_error"] = type(exc).__name__
            state["detail"] = str(exc)[:240]
        finally:
            # Fixed Bug #2: ALWAYS close socket BEFORE waiting on plant34!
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

        p_phys = g1_grade.freeze_physical(
            folder,
            folder / "physical.json",
            goal_history(cell["template"]),
            cell["origin_step"],
            exit_code=state["exit_code"],
        )
        ev_4200 = 0
        if (folder / "events.csv").is_file():
            with (folder / "events.csv").open(encoding="utf-8", newline="") as fh:
                ev_4200 = sum(
                    1
                    for er in csv.DictReader(fh)
                    if int(er["tick"]) >= 4200
                    and er.get("event") in ("submit", "walk", "grip", "cancel", "release")
                )
        state["active_accept_at_or_after_4200"] = ev_4200
        pol_sum = model.summary()
        g1_grade._write(
            folder / "d_summary.json",
            dict(
                cell=cell,
                state=state,
                policy=pol_sum,
                shadow=model.shadow,
                post_proposals=post_proposals,
                physical=p_phys,
            ),
        )
        return not any(k.endswith("error") for k in state) and ev_4200 == 0

    island._enter(folder, fd, work)
    cost_s = round(time.monotonic() - t0, 2)
    summ = load(folder / "d_summary.json")
    st = summ["state"]
    phys = summ["physical"]
    pol = summ["policy"]
    sh = summ["shadow"]
    ec_ev = [x for x in sh if x.get("kind") == "r45_regrasp_early_close"]
    at42 = None if phys.get("at42") is None else int(bool(phys["at42"]))
    exit42 = None if phys.get("measured_exit42") is None else int(bool(phys["measured_exit42"]))
    de42 = None if (at42 is None or exit42 is None) else int(at42 == 1 and exit42 == 1)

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
        fork_max_abs_diff=st["fork_max_abs_diff"],
        at42="NA" if at42 is None else at42,
        measured_exit42="NA" if exit42 is None else exit42,
        delivered_exit42="NA" if de42 is None else de42,
        full_acceptance="NA",
        J="NA",
        b_relift=int(bool(phys.get("b_relift"))),
        safety_stop=int(bool(phys.get("safety_stop"))),
        collision=int(bool(phys.get("collision"))),
        floor_drop=int(bool(phys.get("floor_drop"))),
        final_phase=pol.get("final_phase", ""),
        r45_early_close=int(bool(ec_ev)),
        r45_early_close_tick=int(ec_ev[0]["tick"]) if ec_ev else "NA",
        active_accept_at_or_after_4200=int(st["active_accept_at_or_after_4200"]),
        integrity_fault=int(
            bool(st.get("execution_error")) or st["active_accept_at_or_after_4200"] > 0
        ),
        cost_s=cost_s,
    )
    stop_hit = bool(row["safety_stop"] == 1 or row["collision"] == 1 or row["integrity_fault"] == 1)
    stop_reason = (
        "safety_stop"
        if row["safety_stop"] == 1
        else "collision"
        if row["collision"] == 1
        else "integrity_fault"
        if row["integrity_fault"] == 1
        else ""
    )
    if stop_hit:
        design.write_stop_marker(
            base,
            dict(
                campaign=design.CAMPAIGN,
                stage="D",
                block_id=cell["block_id"],
                arm=cell["arm"],
                run_id=cell["run_id"],
                reason=stop_reason,
            ),
        )
    return row, stop_hit, stop_reason


def run_stage_d(*, base: Path | None = None, resume: bool = False) -> Path:
    design.assert_authorized(stage="D", needed_cells=1, base=base)
    cells = design.expand_stage("D")
    root = design.target("D", base)
    if not resume:
        check(not root.exists(), f"{root.name} already exists; pass --resume to continue")
        root.mkdir(parents=True, mode=0o700)
        _freeze(root, cells)
    else:
        check(root.is_dir(), f"cannot resume missing directory {root.name}")
        check(load(root / "assigned.json") == cells, "assigned.json drift on resume")

    ledger_path = root / "ledger.csv"
    done_rows: list[dict] = []
    done_ids: set[str] = set()
    if ledger_path.is_file():
        with ledger_path.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                done_rows.append(r)
                done_ids.add(r["run_id"])

    by_block: dict[str, list[dict]] = {}
    for c in cells:
        by_block.setdefault(c["block_id"], []).append(c)

    with authority.exclusive(design.DEFAULT_LOCK_PATH) as fd:
        assets_expected = island.linux.assets()
        for bid, bcells in by_block.items():
            if all(c["run_id"] in done_ids for c in bcells):
                continue
            prefix = inspect_source_prefix(bcells[0], exp_root=base)
            check(prefix["ok"], f"Stage D prefix preflight failed for {bid}: {prefix['reason']}")
            for cell in bcells:
                if cell["run_id"] in done_ids:
                    continue
                design.check_stop_free(base)
                row, stop_hit, stop_reason = run_d_cell(
                    root, cell, prefix, assets_expected, fd, base=base
                )
                done_rows.append(row)
                fields = list(done_rows[0].keys())
                tmp = root / "ledger.csv.tmp"
                with tmp.open("w", encoding="utf-8", newline="\n") as fh:
                    w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
                    w.writeheader()
                    w.writerows(done_rows)
                shutil.move(str(tmp), str(ledger_path))
                if stop_hit:
                    raise RuntimeError(f"R45 Stage D STOP on {bid} {cell['arm']}: {stop_reason}")
                if row["attributable"] == 0:
                    break
    return ledger_path


def main() -> None:
    ap = argparse.ArgumentParser(
        description="R45 Stage D synchronous same-prefix diagnostic runner"
    )
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    run_stage_d(resume=args.resume)


if __name__ == "__main__":
    main()
