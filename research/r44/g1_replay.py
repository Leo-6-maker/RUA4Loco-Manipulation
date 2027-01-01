"""Dedicated synchronous deterministic same-prefix causal diagnostic adapter for R44 G1 ONLY.

Strict architectural separation from G2/G3 async XR (`runtime.R44Execution` is NEVER relaxed):
- Accepts ONLY `stage == "G1"` cells (`16` historical R43 states x `4` arms = `64` max cells).
- Replays exact historical prefix commands from R43 `events.csv` + `record.json` up to `fork_tick`
  under frozen `tail.PLANT` (`ASYNC_REALTIME=0`), verifying bit-exact live `feed` parity against
  R43 `feed.bin[fork_tick]` (excluding wall-clock `feed[3]`) BEFORE arm divergence.
- If a source state fails preflight or shows a pure determinism mismatch at `fork_tick`
  (`fork_max_abs_diff > 1e-7`), marks `attributable=0`, preserves the sample, and skips remaining
  arms of that block (NEVER triggers a fake global STOP unless a safety/integrity fault occurs).
- Post-fork runs closed-loop policy with deterministic `VisionStream(vision_seed)` continued from
  `fork_tick` and deterministic command queue lag `lag_ticks = 2 + delay_ms // 10`, enforcing the
  exact tick-4200 cutoff.
- NEVER fabricates public XR `full_acceptance` or `J` (both remain `"NA"`; `sync_diagnostic=1`).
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
from copy import deepcopy
from pathlib import Path

from research.r35b import b13_evidence
from research.r35b.b2.intake import load
from research.r36b.allocation import goal_history
from research.r36b.g1 import grade as g1_grade
from research.r36b.vision import VisionStream
from research.r37 import authority, deadline, island
from research.r37.records import check, save, sha
from research.r37.replay import effective
from research.r38 import tail
from rua.harness.mobile import IDLE

from . import design, policy, runtime
from .design import request_for

FEED_FMT = struct.Struct("<52d")
CMD_FMT = struct.Struct("<12d")
FEED_BIN_FMT = struct.Struct("<52dQ")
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


def inspect_source_prefix(cell: dict, *, exp_root: Path | None = None) -> dict:
    """Offline preflight & prefix extraction from a sealed R43 source run (0 physics starts)."""
    root = exp_root if exp_root is not None else design.experiments_root()
    src_dir = root / f"r43-agy-v1-{cell['source_stage']}" / cell["source_run_id"]
    fork_tick = int(cell["fork_tick"])
    for req_name in ("events.csv", "record.json", "feed.bin", "disturbances.txt"):
        if not (src_dir / req_name).is_file():
            return dict(ok=False, reason=f"missing_source_file:{req_name}")

    if sha(src_dir / "disturbances.txt") != cell["script_sha256"]:
        return dict(ok=False, reason="source_disturbances_sha_mismatch")

    rec = load(src_dir / "record.json")
    s = b13_evidence.restore(src_dir, rec)

    # Extract exact historical packets received by plant at tick <= fork_tick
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

    # Verify zero in-flight commands crossing fork_tick
    for p in rec["proposals"]:
        if p.get("state") == "sent" and int(p["tick"]) <= fork_tick and int(p["packet"][0]) != 0:
            cid = int(p["packet"][1])
            rx = ev_by_cid.get(cid, -1)
            if rx > fork_tick or rx < 0:
                return dict(ok=False, reason=f"in_flight_cmd_crossing_fork:{cid}:{p['tick']}->{rx}")

    # Read exact historical feed at fork_tick
    raw_fb = (src_dir / "feed.bin").read_bytes()
    n_rec = len(raw_fb) // FEED_BIN_FMT.size
    if fork_tick >= n_rec:
        return dict(ok=False, reason=f"fork_tick_out_of_feed_range:{fork_tick}>={n_rec}")
    fork_feed = FEED_BIN_FMT.unpack_from(raw_fb, fork_tick * FEED_BIN_FMT.size)[:52]

    # Replay historical VisionStream + source_arm R44Policy strictly up to fork_tick
    req = request_for(cell)
    src_arm = cell["source_arm"]
    src_model = policy.select(req, src_arm)
    sensor = VisionStream(cell["vision_seed"])

    frames: dict[int, object] = {}
    for (row, ns), visible, _obs in zip(s.rows, s.visibility_ns, rec["vision"], strict=True):
        v = sensor.push(row, ns, visible)
        if not v.protected:
            frames[v.tick] = v
            if v.tick == fork_tick:
                break

    cursor = iter(frames.values())
    last_decision_tick = -1
    for saved, (t, _arrival, _decision_ns, _phase, pkt) in zip(
        rec["proposals"], s.decisions, strict=True
    ):
        if t > fork_tick:
            break
        v = frames[t]
        for x in cursor:
            if x.tick <= t:
                src_model.ingest(x, effective(cell, x.tick)[1])
            if x.tick == t:
                break
        if saved["proposal"] is not None:
            xy, version = effective(cell, t)
            p = src_model.propose(
                v.row,
                goal_xy=xy,
                goal_version=version,
                vision_tick=v.source_tick,
                vision_age_ms=v.vision_age_ms,
            )
            if p.packet != pkt:
                return dict(ok=False, reason=f"prefix_policy_mismatch_at_tick:{t}")
            cid = int(pkt[1])
            st = "idle" if not pkt[0] else s.checks[cid]["state"]
            if st == "withdrawn":
                src_model.withdraw(p, s.withdrawn[cid]["reason"])
            elif st in ("idle", "sent"):
                src_model.commit(p)
                if p.cid:
                    src_model.sent(p, s.sent[p.cid])
        last_decision_tick = t

    # Ingest any remaining frames <= fork_tick after last decision <= fork_tick
    for x in cursor:
        if x.tick <= fork_tick:
            src_model.ingest(x, effective(cell, x.tick)[1])

    return dict(
        ok=True,
        reason="ok",
        src_dir=src_dir,
        fork_tick=fork_tick,
        fork_feed=fork_feed,
        prefix_cmds=prefix_cmds,
        src_model=src_model,
        sensor=sensor,
        prefix_frames=frames,
        last_decision_tick=last_decision_tick,
        source_arm=src_arm,
    )


def _clone_policy_for_arm(src_model: policy.R44Policy, req, target_arm: str) -> policy.R44Policy:
    """Create target arm policy cloned from exact pre-fork FSM/filter/history state."""
    dst = policy.select(req, target_arm)
    dst._model = deepcopy(src_model._model)
    dst._applied = src_model._applied
    dst._version = src_model._version
    dst._base_x_hist = deepcopy(src_model._base_x_hist)
    dst._nose_backoff_count = src_model._nose_backoff_count
    dst._nose_backoff_last_tick = src_model._nose_backoff_last_tick
    dst._wg_retract_unverified = src_model._wg_retract_unverified
    dst._wg_retract_unverified_reason = src_model._wg_retract_unverified_reason
    # Copy base R41B/R36B observation buffers if present
    for attr in (
        "_obs",
        "_frames",
        "_verify_views",
        "_last_vision_tick",
        "_last_goal_version",
        "_pending",
    ):
        if hasattr(src_model, attr):
            setattr(dst, attr, deepcopy(getattr(src_model, attr)))
    # Ensure TV retract-scope buffers start clean (verified RELEASE phase at fork)
    dst._ret_scope_key = None
    dst._ret_start_ee_z = None
    dst._ret_move1_cid = None
    dst._ret_move1_seen = False
    dst._ret_term_views = ()
    # Align model base_arm decision flag to V family for target arms
    dst._model.arm = "H1"
    dst._model.decision = "H"
    return dst


def run_g1_cell(
    fd: int,
    root: Path,
    cell: dict,
    prefix: dict,
    assets_expected: dict,
    *,
    receipt_path: Path,
    base_dir: Path | None = None,
) -> tuple[dict, bool, bool, str]:
    """Execute one sync G1 cell. Returns (row, block_continue, global_proceed, halt_reason)."""
    _tpath, tkt = design.reserve_ticket(root, cell, receipt_path=receipt_path, base=base_dir)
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
                execution_sha=tkt["execution_sha"],
                receipt_sha256=tkt["receipt_sha256"],
                sync_diagnostic=True,
                lag_ticks=lag_ticks,
                source_arm=prefix["source_arm"],
                source_arm_mapped=(prefix["source_arm"] != "V" and prefix["source_arm"] != "R2"),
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
        frames_by_tick: dict[int, object] = dict(prefix["prefix_frames"])
        model = _clone_policy_for_arm(prefix["src_model"], req, cell["arm"])
        sensor = deepcopy(prefix["sensor"])
        # Remap token inside cloned _model to current episode key
        model._model.token = key
        # Deterministic queue: deliver_tick -> packet
        cmd_queue: dict[int, tuple[float, ...]] = {}

        try:
            with channel, child:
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

                prefix_max_ns = max(int(v.visible_ns) for v in prefix["prefix_frames"].values())
                base_ns = prefix_max_ns - fork_tick * 10_000_000
                delay_ns = int(cell["delay_ms"]) * 1_000_000
                with (folder / "feed.bin").open("wb") as fb:
                    while True:
                        raw = _recv_exact(channel, FEED_FMT.size)
                        if len(raw) < FEED_FMT.size:
                            break
                        row = FEED_FMT.unpack(raw)
                        tk = int(round(row[0]))
                        arr_ns = base_ns + tk * 10_000_000
                        fb.write(FEED_BIN_FMT.pack(*row, arr_ns))

                        if tk <= fork_tick:
                            if tk == fork_tick:
                                diffs = [
                                    (abs(row[i] - fork_feed_ref[i]), i)
                                    for i in range(52)
                                    if i != 3  # ignore wall-clock mono_ns
                                ]
                                max_d, max_i = max(diffs, key=lambda x: x[0])
                                state["fork_max_abs_diff"] = float(max_d)
                                state["fork_max_diff_idx"] = int(max_i)
                                state["fork_exact_match"] = bool(max_d <= FORK_TOL)
                                if not state["fork_exact_match"]:
                                    # Stop early on pure determinism mismatch
                                    _send_exact(channel, CMD_FMT.pack(*IDLE))
                                    break
                            hpkt = prefix_cmds.get(tk)
                            if hpkt is not None:
                                patched = list(hpkt)
                                patched[11] = float(key)
                                _send_exact(channel, CMD_FMT.pack(*patched))
                            else:
                                _send_exact(channel, CMD_FMT.pack(*IDLE))
                            continue

                        # Post-fork closed-loop sync execution (strictly visible info only!)
                        vf = sensor.push(row, arr_ns, arr_ns + delay_ns)
                        if not vf.protected:
                            frames_by_tick[tk] = vf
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
                                        pkt_l = list(p.packet)
                                        pkt_l[11] = float(key)
                                        cmd_queue[deliv_tk] = tuple(pkt_l)
                                        model.sent(
                                            p,
                                            dict(
                                                latest_tick=tk,
                                                send_ns=arr_ns + delay_ns + 100,
                                                end_ns=arr_ns + delay_ns + 200,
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

                        # Deliver any scheduled packet strictly before tick 4200
                        out_pkt = cmd_queue.pop(tk, IDLE) if tk < 4200 else IDLE
                        _send_exact(channel, CMD_FMT.pack(*out_pkt))

                proc.wait(timeout=30)
                state["exit_code"] = proc.returncode
        except Exception as exc:
            state["execution_error"] = type(exc).__name__
            state["detail"] = str(exc)[:240]

        p_phys = g1_grade.freeze_physical(
            folder,
            folder / "physical.json",
            goal_history(cell["template"]),
            cell["origin_step"],
            exit_code=state["exit_code"],
        )
        # Check raw events.csv for any active command accepted >= 4200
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
        claim_tick = pol_sum["done_tick"] if pol_sum["claimed_success"] else None
        # Evaluate credible_claim against independent physical windows (post-hoc blind score)
        cred_info = (
            g1_grade.claim(p_phys, claim_tick, [], unresolved=False)
            if claim_tick is not None
            else dict(credible_claim=False, false_claim=False)
        )
        goal_xy = tuple(pol_sum.get("goal_xy") or effective(cell, 4199)[0])
        tv_strict = runtime.audit_strict_tv_window_from_frames(
            frames_by_tick, model.shadow, goal_xy
        )

        g1_grade._write(
            folder / "g1_summary.json",
            dict(
                cell=cell,
                state=state,
                policy=pol_sum,
                shadow=model.shadow,
                post_proposals=post_proposals,
                physical=p_phys,
                claim_tick=claim_tick,
                credible_claim=cred_info.get("credible_claim"),
                false_claim=cred_info.get("false_claim"),
                tv_strict=tv_strict,
            ),
        )
        return not any(k.endswith("error") for k in state) and ev_4200 == 0

    ok = island._enter(folder, fd, work)
    cost_s = time.monotonic() - t0
    if not (folder / "g1_summary.json").exists():
        return (
            dict(
                order=cell["order"],
                block_id=cell["block_id"],
                arm=cell["arm"],
                run_id=cell["run_id"],
                stage="G1",
                attributable=0,
                determinism_match=0,
                at42="NA",
                measured_exit42="NA",
                delivered_exit42="NA",
                full_acceptance="NA",
                J="NA",
                integrity_fault=1,
                cost_s=round(cost_s, 2),
            ),
            False,
            False,
            "g1_worker_crashed_before_summary",
        )

    sdoc = load(folder / "g1_summary.json")
    st = sdoc["state"]
    p_phys = sdoc["physical"]
    pol_sum = sdoc["policy"]
    sh = sdoc["shadow"]
    tv_strict = sdoc["tv_strict"]

    det_ok = int(bool(st.get("fork_exact_match")))
    at42 = "NA" if p_phys.get("at42") is None else int(bool(p_phys["at42"]))
    ind = {}
    if ok and det_ok == 1 and p_phys.get("at42") is not None:
        from research.r37 import retreat

        ind = retreat.independent(
            folder, cell["template"], cell["origin_step"], st["exit_code"], p_phys
        )
        g1_grade._write(folder / "independent.json", ind)
    ind_exit = ind.get("exit", {}) if ind else {}
    m_ex = ind_exit.get("measured_exit42")
    m_ex_v = "NA" if m_ex is None else int(bool(m_ex))
    del_ex = "NA" if (at42 == "NA" or m_ex_v == "NA") else int(at42 == 1 and m_ex_v == 1)

    ss = (
        1
        if p_phys.get("safety_stop") is True
        else (0 if p_phys.get("safety_stop") is False else "NA")
    )
    col = (
        1 if p_phys.get("collision") is True else (0 if p_phys.get("collision") is False else "NA")
    )
    fd_v = (
        1
        if p_phys.get("floor_drop") is True
        else (0 if p_phys.get("floor_drop") is False else "NA")
    )
    act4200 = int(st.get("active_accept_at_or_after_4200", 0))

    rt_ev = [x for x in sh if x.get("kind") == "r43_clean_retract"]
    tv_skip = [
        x for x in sh if x.get("kind") == "r43_term_verify" and x.get("stage") == "skip_ret2"
    ]
    tv_done = [
        x for x in sh if x.get("kind") == "r43_term_verify" and x.get("stage") == "fast_done"
    ]
    mf_ev = [x for x in sh if x.get("kind") == "r43_mf_hold"]
    dl_ev = [x for x in sh if x.get("kind") == "r43_deadline_guard"]
    done_tick = pol_sum.get("done_tick", -1)
    mf_bypass = int(
        cell["arm"] in ("V_TV_MF", "R2")
        and pol_sum.get("claimed_success")
        and isinstance(done_tick, int)
        and done_tick >= 4195
        and len(tv_done) == 0
    )

    row = dict(
        order=cell["order"],
        block_id=cell["block_id"],
        position=cell["position"],
        arm=cell["arm"],
        run_id=cell["run_id"],
        stage="G1",
        sync_diagnostic=1,
        selected_from_r43_history=1,
        is_anchor=cell["is_anchor"],
        source_stage=cell["source_stage"],
        source_block_id=cell["source_block_id"],
        source_arm=cell["source_arm"],
        source_arm_mapped=int(cell["source_arm"] == "B"),
        early_fork=int(cell["block_id"] == "R44_G1_15"),
        fork_tick=fork_tick,
        template=cell["template"],
        xr_added_ms=cell["xr_added_ms"],
        relative_rl_phase=cell["relative_rl_phase"],
        vision_seed=cell["vision_seed"],
        determinism_match=det_ok,
        attributable=det_ok,
        fork_max_abs_diff=(
            "NA" if st.get("fork_max_abs_diff") is None else f"{st['fork_max_abs_diff']:.3e}"
        ),
        at42=at42,
        measured_exit42=m_ex_v,
        delivered_exit42=del_ex,
        full_acceptance="NA",
        J="NA",
        done_tick=done_tick,
        claim_tick="NA" if sdoc["claim_tick"] is None else int(sdoc["claim_tick"]),
        credible_claim="NA"
        if sdoc["credible_claim"] is None
        else int(bool(sdoc["credible_claim"])),
        false_claim="NA" if sdoc["false_claim"] is None else int(bool(sdoc["false_claim"])),
        safety_stop=ss,
        collision=col,
        floor_drop=fd_v,
        unauthorized=0,
        false_public=0,
        integrity_fault=int((not ok) or act4200 > 0),
        r44_rt_cmds=len(rt_ev),
        r44_rt_first_tick=int(rt_ev[0]["tick"]) if rt_ev else "NA",
        r44_tv_skip_ret2=len(tv_skip),
        r44_tv_skip_first_tick=int(tv_skip[0]["tick"]) if tv_skip else "NA",
        r44_tv_fast_done=len(tv_done),
        r44_tv_fast_done_tick=int(tv_done[0]["tick"]) if tv_done else "NA",
        r44_mf_holds=len(mf_ev),
        r44_mf_bypass_after_4195=mf_bypass,
        r44_deadline_holds=len(dl_ev),
        active_accept_at_or_after_4200=act4200,
        strict_tv_200ms_state_ok=(
            "NA"
            if tv_strict["strict_200ms_state_ok"] is None
            else tv_strict["strict_200ms_state_ok"]
        ),
        strict_tv_200ms_geom_ok=(
            "NA" if tv_strict["strict_200ms_geom_ok"] is None else tv_strict["strict_200ms_geom_ok"]
        ),
        strict_tv_200ms_all_ok=(
            "NA" if tv_strict["strict_200ms_all_ok"] is None else tv_strict["strict_200ms_all_ok"]
        ),
        final_phase=pol_sum.get("final_phase", "NA"),
        cost_s=round(cost_s, 2),
        exec_git_sha=tkt["execution_sha"],
        receipt_sha256=tkt["receipt_sha256"],
    )

    # Safety or integrity fault -> global hard STOP!
    if ss == 1 or col == 1:
        return row, False, False, "g1_native_safety_protection"
    if act4200 > 0:
        return row, False, False, f"g1_active_accept_at_or_after_4200:{act4200}"
    if not ok:
        return row, False, False, f"g1_integrity_fault:{st.get('execution_error', 'unknown')}"
    # Pure determinism mismatch -> preserve sample, stop remaining arms of this block, NO global STOP
    if det_ok == 0:
        return row, False, True, "g1_determinism_mismatch_block_stopped"
    return row, True, True, ""


def run_g1(
    *,
    receipt_path: Path = design.DEFAULT_RECEIPT_PATH,
    resume: bool = False,
    base_dir: Path | None = None,
) -> bool:
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage("G1")
    root = design.target("G1", base=base_dir)
    blocks_order = [b["block_id"] for b in design.load_blocks("G1")]
    by_block: dict[str, list[dict]] = {}
    for c in cells:
        by_block.setdefault(c["block_id"], []).append(c)

    rows_out: list[dict] = []
    skipped_blocks: list[dict] = []
    done_run_ids: set[str] = set()
    recent_s: list[float] = []
    stop_reason = ""
    hard_stopped = False

    with authority.exclusive() as fd:
        init_need = 4 * design.WHOLE_BLOCK_MIN_S_PER_CELL + design.WHOLE_BLOCK_EXTRA_S
        auth = design.assert_authorized(
            needed_s=init_need,
            needed_cells=4,
            stage="G1",
            base=base_dir,
            receipt_path=receipt_path,
        )
        if root.exists():
            check(resume, f"R44 G1 output already exists: {root}")
            if (root / "ledger.csv").is_file():
                with (root / "ledger.csv").open(encoding="utf-8", newline="") as fh:
                    rows_out = list(csv.DictReader(fh))
                done_run_ids = {r["run_id"] for r in rows_out}
        else:
            root.mkdir(mode=0o700, parents=True, exist_ok=False)
            save(root / "assigned.json", cells)
            save(
                root / "preflight.json",
                dict(
                    stage="G1",
                    campaign=design.CAMPAIGN,
                    mode="sync_diagnostic_same_prefix",
                    execution_sha=auth["execution_sha"],
                    receipt_sha256=auth["receipt_sha256"],
                    blocks_sha256=design.BLOCKS_SHA256,
                    binary_sha=tail.BINARY_SHA,
                    utc=deadline.utc(time.time()),
                ),
            )

        existing_tickets = design.audit_campaign_tickets(base=base_dir)["run_ids"]
        ok_all = True
        for bid in blocks_order:
            bcells = by_block[bid]
            if all(c["run_id"] in done_run_ids for c in bcells):
                continue

            pref = inspect_source_prefix(bcells[0], exp_root=base_dir)
            if not pref["ok"]:
                skipped_blocks.append(dict(block_id=bid, reason=pref["reason"]))
                print(f"  [R44-G1 SKIP {bid}] preflight failed: {pref['reason']}", flush=True)
                continue

            cons_s = max(design.WHOLE_BLOCK_MIN_S_PER_CELL, max(recent_s[-12:], default=60.0))
            need_blk = len(bcells) * cons_s + design.WHOLE_BLOCK_EXTRA_S
            try:
                design.assert_authorized(
                    needed_s=need_blk,
                    needed_cells=len(bcells),
                    stage="G1",
                    block_id=bid,
                    base=base_dir,
                    receipt_path=receipt_path,
                )
            except Exception as exc:
                stop_reason = f"window_or_quota_guard: {exc}"
                ok_all = False
                print(f"  !! R44-G1 HALT BEFORE {bid}: {stop_reason}", flush=True)
                break

            for c in bcells:
                rid = c["run_id"]
                if rid in done_run_ids or rid in existing_tickets:
                    continue
                island.old.lock_fd(fd)
                print(
                    f"[R44-G1 {c['order']:02d}/64] {bid} ({c['source_block_id']} {c['source_arm']}) "
                    f"d={c['delay_ms']}ms fork={c['fork_tick']} arm={c['arm']} ...",
                    flush=True,
                )
                row, blk_cont, glob_ok, reason = run_g1_cell(
                    fd,
                    root,
                    c,
                    pref,
                    assets_expected,
                    receipt_path=receipt_path,
                    base_dir=base_dir,
                )
                rows_out.append(row)
                done_run_ids.add(rid)
                existing_tickets.add(rid)
                recent_s.append(float(row["cost_s"]))
                print(
                    f"  -> det={row['determinism_match']} diff={row.get('fork_max_abs_diff')} "
                    f"at42={row['at42']} exit42={row['delivered_exit42']} "
                    f"cred={row.get('credible_claim')} rt={row.get('r44_rt_cmds')} "
                    f"tv={row.get('r44_tv_skip_ret2')}/{row.get('r44_tv_fast_done')} "
                    f"({row['cost_s']}s)",
                    flush=True,
                )
                with (root / "ledger.csv").open("w", encoding="utf-8", newline="") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(rows_out[0].keys()), lineterminator="\n")
                    w.writeheader()
                    w.writerows(rows_out)

                if not glob_ok:
                    stop_reason = reason
                    ok_all = False
                    hard_stopped = True
                    design.write_stop_marker(
                        base_dir,
                        dict(
                            campaign=design.CAMPAIGN,
                            stage="G1",
                            block_id=bid,
                            arm=c["arm"],
                            run_id=rid,
                            reason=reason,
                            utc=deadline.utc(time.time()),
                            total_started_in_campaign=design.count_started_cells(base=base_dir),
                        ),
                    )
                    break
                if not blk_cont:
                    skipped_blocks.append(dict(block_id=bid, reason=reason, arm_stopped=c["arm"]))
                    print(
                        f"  [R44-G1 BLOCK STOP {bid}] {reason}; skipping remaining arms", flush=True
                    )
                    break

            if hard_stopped:
                break

        save(
            root / "batch-summary.json",
            dict(
                stage="G1",
                campaign=design.CAMPAIGN,
                complete=ok_all and len(rows_out) == len(cells),
                stopped=not ok_all,
                hard_stopped=hard_stopped,
                stop_reason=stop_reason,
                started=len(rows_out),
                planned=len(cells),
                skipped_blocks=skipped_blocks,
                total_started_in_campaign=design.count_started_cells(base=base_dir),
                utc=deadline.utc(time.time()),
                ledger_sha256=sha(root / "ledger.csv") if rows_out else None,
            ),
        )
    check(authority.assert_free(), "shared lock not released")
    return ok_all and not hard_stopped


def main() -> int:
    ap = argparse.ArgumentParser(description="R44 G1 synchronous same-prefix causal diagnostic")
    ap.add_argument("--receipt", type=Path, default=design.DEFAULT_RECEIPT_PATH)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    ok = run_g1(receipt_path=args.receipt, resume=args.resume)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
