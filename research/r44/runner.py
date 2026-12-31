"""Isolated cold-start async XR MuJoCo batch runner for R44 (`G2`, `G3`).

Strictly enforces:
- Receipt-bound authorization (`design.assert_authorized` + clean `L` direct child of `E`).
- Atomic 4-layer ticket reservation inside `authority.exclusive()` BEFORE spawning any child.
- Whole-block dynamic time budget (`block_size * max(60s, conservative_recent_s) + 30s`) before
  the hard 08:15 JST (`2026-12-31T23:15:00Z`) cutoff, plus per-cell checks inside active blocks.
- Strict Section 6 STOP governance on any protection, collision, false public success, active
  command acceptance at tick >= 4200, duplicate pending command, asset drift, or integrity fault.
- Safe resume (`--resume`) that strictly skips already-sealed cells and NEVER re-runs or refunds
  any started ticket.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import secrets
import shutil
import socket
import subprocess
import time
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import numpy as np

from research.r35b.b2.intake import digest, load, require, same
from research.r36_joint.launch import _exchange
from research.r36b import evidence
from research.r36b.allocation import goal_history
from research.r36b.g1 import grade as g1_grade
from research.r37 import authority, deadline, island
from research.r37.records import check, save, sha
from research.r38 import tail
from research.r41a.runner import _freeze, _git_head, should_hard_stop, summarize_cell
from research.r42b import docking_guard
from rua.harness.mobile import MobileTask

from . import design, policy, runtime
from .design import request_for


class _R44Supervisor:
    def __init__(self, folder: Path, cell: dict, task, session_id: str, start_ns: int):
        req = task.request
        require(
            type(task) is MobileTask
            and req == request_for(cell)
            and req.task_id == cell["run_id"]
            and req.max_retries == 3
            and req.goal_xy == goal_history(cell["template"])[0][1],
            "foreign R44 runtime",
        )
        require(
            type(session_id) is str and session_id and not (folder / "physical.json").exists(),
            "late binding",
        )
        self.task = task
        self.folder = folder
        self.start_ns = start_ns
        self.binding = dict(
            task_id=req.task_id,
            run_id=req.task_id,
            session_id=session_id,
            assignment_sha256=g1_grade._hash(cell),
            ticket=digest(g1_grade._ticket(folder)),
        )
        task._enrol(self)
        g1_grade._write(folder / "binding.json", self.binding)


def _finish(folder: Path, cell: dict, supervisor: _R44Supervisor | None, *, selector):
    termination = load(folder / "termination.json")
    p = load(folder / "physical.json")
    require(termination["physical"] == g1_grade._hash(p), "unbound physical result")
    out = g1_grade._empty()
    protected = p["safety_stop"] is True
    errors: list[str] = []
    code = termination["exit_code"]
    technical = type(code) is not int or code not in (0, 2) or (code == 2 and not protected)
    if supervisor is not None and supervisor.folder == folder:
        protected |= supervisor.task.query().status == "safety"
    try:
        require(g1_grade._sources(folder) == p["sources"], "changed streams")
        require(supervisor is not None, "missing supervisor")
        record = load(folder / "record.json")
        bind = supervisor.binding
        for key in ("task_id", "session_id", "assignment_sha256"):
            require(same(record["binding"][key], bind[key]), "cross-task record")
        online = supervisor.task.query()
        require(same(asdict(online), record["online"]), "API mismatch")
        v = runtime.verify_run(folder, deepcopy(cell), deepcopy(p), selector=selector)
        out.update(unresolved=v.unresolved, unauthorized=v.unauthorized)
        quality = g1_grade.claim(p, v.claim_tick, v.commands, unresolved=v.unresolved)
        out.update(quality)
        eof_ok = (online.status == "unknown" and online.reason == "eof_pending_evidence") or (
            protected and online.status == "safety"
        )
        technical |= not eof_ok or any(r["late"] or r["missing_effect"] for r in v.commands)
        if protected or v.unauthorized or p["at42"] is False:
            out["eligible_for_acceptance"] = False
        elif technical or v.unresolved or p["at42"] is None or quality["credible_claim"] is None:
            out["eligible_for_acceptance"] = None
        decision = g1_grade._decision(online, p, out)
        g1_grade._write(
            folder / "assessment.json",
            dict(replay=asdict(v), online=asdict(online), criteria=out, decision=asdict(decision)),
        )
        received = g1_grade._settle(folder, supervisor, decision, out)
        final = g1_grade.reconcile(folder, folder.name, v.session_id)
        require(same(asdict(final), asdict(received)), "reloaded caller mismatch")
        if final.status != "unknown":
            out["full_acceptance"] = bool(final.verified and out["eligible_for_acceptance"] is True)
            if not final.verified:
                out["false_public"] = False
            elif out["eligible_for_acceptance"] is not None:
                out["false_public"] = not out["eligible_for_acceptance"]
        elapsed = load(folder / "caller.json")["ns"] - supervisor.start_ns
        out["elapsed_ms"] = max(0.0, elapsed / 1_000_000.0)
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")

    row = g1_grade._row(folder, p, out, protected)
    g1_grade._validate(row)
    integrity_fault = bool(
        errors
        or technical
        or p.get("error")
        or out["unauthorized"]
        or out["unresolved"]
        or out["false_public"] is True
    )
    result = dict(
        row=row,
        physical=p,
        outcome=out,
        exit_code=code,
        protected=protected,
        errors=errors,
        integrity_fault=integrity_fault,
    )
    g1_grade._write(folder / "grade.json", result)
    return result


def _safe_int(val: object) -> int | None:
    if val in ("", "NA", None):
        return None
    return int(val)


def _extract_r44_extras(folder: Path, cell: dict, report: dict, row: dict) -> dict:
    """Compute R44-specific boundary, trigger, first-diff, and strict 200 ms TV audit columns."""
    rec = load(folder / "record.json") if (folder / "record.json").exists() else {}
    causal = load(folder / "causal.json") if (folder / "causal.json").exists() else {}
    pol = rec.get("policy", {})
    sh = rec.get("shadow", [])
    props = rec.get("proposals", [])
    cmds = causal.get("commands", [])

    # Active commands accepted at >= 4200 (Section 6 STOP condition!)
    active_4200 = sum(
        1
        for c in cmds
        if c.get("accepted")
        and int(c.get("rx_tick", -1)) >= 4200
        and c.get("event") in ("submit", "walk", "grip", "cancel", "release")
    )
    # Also scan raw events.csv as belt-and-suspenders check for >= 4200 active accepts
    ev_path = folder / "events.csv"
    if ev_path.is_file():
        with ev_path.open(encoding="utf-8", newline="") as fh:
            ev_4200 = sum(
                1
                for er in csv.DictReader(fh)
                if int(er["tick"]) >= 4200
                and er.get("event") in ("submit", "walk", "grip", "cancel", "release")
            )
        active_4200 = max(active_4200, ev_4200)

    # Duplicate pending cid check
    sent_cids = [
        int(p["packet"][1]) for p in props if p.get("state") == "sent" and int(p["packet"][0]) != 0
    ]
    dup_pending = sum(cnt - 1 for cnt in Counter(sent_cids).values() if cnt > 1)

    # Commands proposed after tick 4191 (4191 allowed; 4192+ subject to deadline guard)
    late_4191 = sum(
        1
        for p in props
        if p.get("state") == "sent" and int(p["packet"][0]) in (1, 5) and int(p["tick"]) >= 4192
    )

    rt_ev = [s for s in sh if s.get("kind") == "r43_clean_retract"]
    tv_skip_ev = [
        s for s in sh if s.get("kind") == "r43_term_verify" and s.get("stage") == "skip_ret2"
    ]
    tv_done_ev = [
        s for s in sh if s.get("kind") == "r43_term_verify" and s.get("stage") == "fast_done"
    ]
    mf_ev = [s for s in sh if s.get("kind") == "r43_mf_hold"]
    dl_ev = [s for s in sh if s.get("kind") == "r43_deadline_guard"]

    # Post-4195 MF bypass exception: fallback VERIFY_TERMINAL -> DONE at t >= 4195 without tv_fast_done
    done_tick = pol.get("done_tick", -1)
    claimed = bool(pol.get("claimed_success", False))
    mf_bypass_4195 = int(
        cell["arm"] in ("V_TV_MF", "R2")
        and claimed
        and isinstance(done_tick, int)
        and done_tick >= 4195
        and len(tv_done_ev) == 0
    )

    claim_tick = report["outcome"].get("claim_tick")
    cred = report["outcome"].get("credible_claim")
    false_claim = report["outcome"].get("false_claim")
    internal_false_done = int(claimed and (cred is False or row.get("at42") == 0))

    trace = pol.get("trace", [])
    ret_ticks = [int(tk) for tk, ph in trace if ph == "RETRACT"]
    ver_ticks = [int(tk) for tk, ph in trace if ph == "VERIFY_TERMINAL"]

    # Strict 200 ms trailing continuous window audit on tv_fast_done runs
    tv_strict = (
        runtime.audit_strict_tv_window(folder, cell, rec)
        if tv_done_ev and (folder / "feed.bin").is_file()
        else dict(
            tv_fast_done_tick=None,
            strict_200ms_n_frames=0,
            strict_200ms_bad_state=0,
            strict_200ms_gray_zone=0,
            strict_200ms_geom_fail=0,
            strict_200ms_dropped=0,
            strict_200ms_state_ok=None,
            strict_200ms_geom_ok=None,
            strict_200ms_all_ok=None,
        )
    )

    extras = dict(
        stage=cell["stage"],
        xr_added_ms=cell["xr_added_ms"],
        relative_rl_phase=cell["relative_rl_phase"],
        vision_seed=cell["vision_seed"],
        done_tick=done_tick if isinstance(done_tick, int) else "NA",
        claim_tick="NA" if claim_tick is None else int(claim_tick),
        credible_claim="NA" if cred is None else int(bool(cred)),
        false_claim="NA" if false_claim is None else int(bool(false_claim)),
        unauthorized=int(bool(report["outcome"].get("unauthorized"))),
        internal_false_done=internal_false_done,
        retract_enter_tick=ret_ticks[-1] if ret_ticks else "NA",
        verify_enter_tick=ver_ticks[-1] if ver_ticks else "NA",
        r44_rt_cmds=len(rt_ev),
        r44_rt_first_tick=int(rt_ev[0]["tick"]) if rt_ev else "NA",
        r44_tv_skip_ret2=len(tv_skip_ev),
        r44_tv_skip_first_tick=int(tv_skip_ev[0]["tick"]) if tv_skip_ev else "NA",
        r44_tv_fast_done=len(tv_done_ev),
        r44_tv_fast_done_tick=int(tv_done_ev[0]["tick"]) if tv_done_ev else "NA",
        r44_mf_holds=len(mf_ev),
        r44_mf_bypass_after_4195=mf_bypass_4195,
        r44_deadline_holds=len(dl_ev),
        active_accept_at_or_after_4200=active_4200,
        dup_pending_cmds=dup_pending,
        late_cmd_after_4191=late_4191,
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
        wg_safe_retract_lifts=sum(
            1 for s in sh if s.get("kind") == "wg_safe_retract" and s.get("action") == "lift"
        ),
        wg_retract_unverified=sum(
            1 for s in sh if s.get("kind") == "wg_safe_retract_unverified_halt"
        ),
        dock_guard_clamps_b=sum(
            1
            for s in sh
            if s.get("kind") == "r42b_dock_guard"
            and s.get("stage") in ("waypoint_clamp", "cd_waypoint_clamp")
            and s.get("station") == "B"
        ),
        entered_pre_place=int(
            any(p.get("phase") == "PRE_PLACE" for p in props)
            or row.get("final_phase")
            in ("PRE_PLACE", "DESCEND_PLACE", "RELEASE", "RETRACT", "VERIFY_TERMINAL", "DONE")
        ),
    )
    return extras


def run_cell(
    fd: int,
    root: Path,
    cell: dict,
    assets_expected: dict,
    *,
    receipt_path: Path,
    base_dir: Path | None = None,
    selector=policy.select,
) -> tuple[dict, bool, str]:
    # Atomically reserve 1 unique ticket inside the exclusive lock BEFORE spawning any child!
    _tpath, tkt = design.reserve_ticket(
        root,
        cell,
        receipt_path=receipt_path,
        base=base_dir,
    )
    folder = root / cell["run_id"]
    folder.mkdir(mode=0o700, exist_ok=False)
    t0 = time.monotonic()

    def work(bound):
        bound()
        start_ns = time.monotonic_ns()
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
                head_sha=tkt["head_sha"],
                receipt_sha256=tkt["receipt_sha256"],
            ),
        )

        run = supervisor = None
        state: dict[str, object] = dict(exit_code=None)
        try:
            key = secrets.randbelow(2**27) + 1
            channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with channel, child:
                run = runtime.R44Execution(cell, channel, key, folder, selector=selector)
                supervisor = _R44Supervisor(folder, cell, run.task, run.s.session_id, start_ns)

                def spawn(ch_fd, tok):
                    bound()
                    check(
                        sha(folder / "disturbances.txt") == cell["script_sha256"]
                        and not (folder / "start.json").exists(),
                        "tampered inputs",
                    )
                    g1_grade._write(
                        folder / "dispatch.json",
                        dict(
                            run_id=folder.name,
                            ns=time.monotonic_ns(),
                            utc=deadline.utc(time.time()),
                            inputs=sha(folder / "inputs.json"),
                        ),
                    )
                    env = dict(
                        os.environ,
                        R34_ISLAND="1",
                        CHANNEL=str(ch_fd),
                        TOKEN=str(tok),
                        OCS2_CODEGEN_DIR=str(folder / "cache"),
                        ASYNC_REALTIME="1",
                    )
                    with (folder / "plant.log").open("xb") as log:
                        return subprocess.Popen(
                            cmd,
                            cwd=folder,
                            pass_fds=[ch_fd],
                            env=env,
                            stdin=subprocess.DEVNULL,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                        )

                _exchange(run, child, spawn, key, folder, state, monitor=None)
        except Exception as exc:
            state["execution_error"] = type(exc).__name__
            state["detail"] = str(exc)[:240]

        try:
            _freeze(folder, cell, exit_code=state["exit_code"], summary=dict(state))
            if run is not None:
                try:
                    evidence.archive(run)
                except Exception as exc:
                    state["archive_error"] = type(exc).__name__
                    state["archive_detail"] = str(exc)[:240]
                    g1_grade._write(folder / "archive-error.json", state)
            report = _finish(folder, cell, supervisor, selector=selector)
            return not report["integrity_fault"] and not any(k.endswith("error") for k in state)
        finally:
            if run is not None:
                run.s.close()

    ok = island._enter(folder, fd, work)
    cost_s = time.monotonic() - t0
    if not (folder / "grade.json").exists():
        # Preserve unknown cell and halt physically per Section 6!
        row_u = dict(
            order=cell["order"],
            block_id=cell["block_id"],
            position=cell["position"],
            arm=cell["arm"],
            run_id=cell["run_id"],
            stage=cell["stage"],
            template=cell["template"],
            xr_added_ms=cell["xr_added_ms"],
            delay_ms=cell["delay_ms"],
            relative_rl_phase=cell["relative_rl_phase"],
            vision_seed=cell["vision_seed"],
            at42="NA",
            measured_exit42="NA",
            delivered_exit42="NA",
            full_acceptance="NA",
            J="NA",
            safety_stop="NA",
            collision="NA",
            floor_drop="NA",
            unauthorized="NA",
            false_public="NA",
            integrity_fault=1,
            cost_s=round(cost_s, 2),
            errors="worker_crashed_before_grade_json",
        )
        return row_u, False, "worker_crashed_before_grade_json"

    report = load(folder / "grade.json")
    row = summarize_cell(folder, cell, report, cost_s)
    a_v = _safe_int(row["at42"])
    m_v = _safe_int(row["measured_exit42"])
    f_v = _safe_int(row["full_acceptance"])
    row["delivered_exit42"] = "NA" if (a_v is None or m_v is None) else int(a_v == 1 and m_v == 1)
    row["J"] = (
        "NA"
        if (a_v is None or m_v is None or f_v is None)
        else int(a_v == 1 and m_v == 1 and f_v == 1)
    )

    st_path = folder / "states.bin"
    if st_path.exists() and st_path.stat().st_size > 0:
        arr = np.fromfile(st_path, dtype="<f8").reshape(-1, 64)
        nose_info = docking_guard.compute_both_station_nose_clearances(
            arr, int(cell["origin_step"])
        )
    else:
        nose_info = {
            f"{k}_{tag}{suf}": None if k != "entered_station" else 0
            for tag in ("a", "b")
            for k, suf in (
                ("entered_station", ""),
                ("min_nose", "_raw_mm"),
                ("min_nose", "_net_mm"),
                ("max_base_x", "_mm"),
                ("min_cons_margin", "_mm"),
            )
        }
    for k, v in nose_info.items():
        row[k] = "NA" if v is None else v

    extras = _extract_r44_extras(folder, cell, report, row)
    row.update(extras)
    row["exec_git_sha"] = tkt["execution_sha"]
    row["receipt_sha256"] = tkt["receipt_sha256"]

    halt, halt_reason = should_hard_stop(row, bool(ok))
    if not halt and int(row["wg_retract_unverified"]) > 0:
        halt = True
        halt_reason = "no_safe_terminal_state_wg_retract_unverified"
    if not halt and int(row["active_accept_at_or_after_4200"]) > 0:
        halt = True
        halt_reason = f"active_accept_at_or_after_4200:{row['active_accept_at_or_after_4200']}"
    if not halt and int(row["dup_pending_cmds"]) > 0:
        halt = True
        halt_reason = f"duplicate_pending_cmds:{row['dup_pending_cmds']}"
    return row, (not halt), halt_reason


def _conservative_cell_s(recent_s: list[float]) -> float:
    if not recent_s:
        return design.WHOLE_BLOCK_MIN_S_PER_CELL
    window = sorted(recent_s[-24:])
    p90 = window[min(len(window) - 1, int(0.9 * len(window)))]
    return max(design.WHOLE_BLOCK_MIN_S_PER_CELL, p90 + 5.0)


def _write_ledger(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    # Union fieldnames preserving order of first row
    fields = list(rows[0].keys())
    for r in rows[1:]:
        for k in r:
            if k not in fields:
                fields.append(k)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def run_stage(
    stage: str,
    *,
    receipt_path: Path = design.DEFAULT_RECEIPT_PATH,
    resume: bool = False,
    selector=policy.select,
    base_dir: Path | None = None,
) -> bool:
    check(stage in ("G2", "G3"), f"async XR runner only supports G2/G3, got: {stage}")
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage(stage)
    arms_per_block = design.STAGE_ARMS_PER_BLOCK[stage]
    root = design.target(stage, base=base_dir)

    rows_out: list[dict] = []
    done_run_ids: set[str] = set()
    recent_s: list[float] = []
    stop_reason = ""
    hard_stopped = False

    with authority.exclusive() as fd:
        init_need = arms_per_block * design.WHOLE_BLOCK_MIN_S_PER_CELL + design.WHOLE_BLOCK_EXTRA_S
        auth = design.assert_authorized(
            needed_s=init_need,
            needed_cells=arms_per_block,
            stage=stage,
            base=base_dir,
            receipt_path=receipt_path,
        )
        if root.exists():
            check(resume, f"R44 stage output already exists (pass --resume to continue): {root}")
            check(
                same(load(root / "assigned.json"), cells),
                "existing assigned.json does not match locked matrix",
            )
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
                    stage=stage,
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
                    auth_check=auth,
                ),
            )

        existing_tickets = design.audit_campaign_tickets(base=base_dir)["run_ids"]
        ok_all = True
        for c in cells:
            rid = c["run_id"]
            if rid in done_run_ids:
                continue
            # Never re-run a cell that already burned a ticket (e.g. partial crash)
            if rid in existing_tickets:
                stop_reason = f"existing_unsettled_ticket_refused:{rid}"
                ok_all = False
                hard_stopped = True
                break

            rem_in_block = arms_per_block - c["position"] + 1
            cons_s = _conservative_cell_s(recent_s)
            need_s = rem_in_block * cons_s + design.WHOLE_BLOCK_EXTRA_S
            try:
                design.assert_authorized(
                    needed_s=need_s,
                    needed_cells=rem_in_block if c["position"] == 1 else 1,
                    stage=stage,
                    block_id=c["block_id"],
                    run_id=rid,
                    base=base_dir,
                    receipt_path=receipt_path,
                )
            except Exception as exc:
                stop_reason = f"window_or_quota_guard: {exc}"
                ok_all = False
                print(f"  !! R44 HALT BEFORE {stage} #{c['order']}: {stop_reason}", flush=True)
                break

            island.old.lock_fd(fd)
            print(
                f"[R44-{stage} {c['order']:03d}/{len(cells)}] {c['block_id']} {c['template']} "
                f"delay={c['delay_ms']}ms ph={c['relative_rl_phase']} arm={c['arm']} ...",
                flush=True,
            )
            row, proceed, halt_reason = run_cell(
                fd,
                root,
                c,
                assets_expected,
                receipt_path=receipt_path,
                base_dir=base_dir,
                selector=selector,
            )
            rows_out.append(row)
            done_run_ids.add(rid)
            existing_tickets.add(rid)
            if row.get("cost_s") not in ("", "NA", None):
                recent_s.append(float(row["cost_s"]))

            print(
                f"  -> at42={row['at42']} exit42={row['delivered_exit42']} "
                f"full={row['full_acceptance']} J={row['J']} stop={row['safety_stop']} "
                f"rt={row.get('r44_rt_cmds')} tv={row.get('r44_tv_skip_ret2')}/{row.get('r44_tv_fast_done')} "
                f"mf={row.get('r44_mf_holds')}/{row.get('r44_mf_bypass_after_4195')} "
                f"phase={row.get('final_phase')} ({row['cost_s']}s)",
                flush=True,
            )
            _write_ledger(root / "ledger.csv", rows_out)

            # Every 24 completed blocks: non-intrusive resource & telemetry checkpoint
            if c["position"] == arms_per_block and (c["order"] // arms_per_block) % 24 == 0:
                blk_done = c["order"] // arms_per_block
                du = shutil.disk_usage(root)
                snap = dict(
                    stage=stage,
                    blocks_done=blk_done,
                    cells_done=len(rows_out),
                    avg_cost_s=round(sum(recent_s) / max(1, len(recent_s)), 2),
                    conservative_cell_s=round(_conservative_cell_s(recent_s), 2),
                    free_gb=round(du.free / (1024**3), 2),
                    total_campaign_started=design.count_started_cells(base=base_dir),
                    utc=deadline.utc(time.time()),
                )
                with (root / "progress.jsonl").open("a", encoding="utf-8", newline="\n") as pf:
                    pf.write(json.dumps(snap, sort_keys=True) + "\n")
                print(f"  [CHECKPOINT {stage} block {blk_done}] {snap}", flush=True)

            if not proceed:
                stop_reason = halt_reason
                ok_all = False
                hard_stopped = True
                design.write_stop_marker(
                    base_dir,
                    dict(
                        campaign=design.CAMPAIGN,
                        stage=stage,
                        order=c["order"],
                        block_id=c["block_id"],
                        arm=c["arm"],
                        run_id=rid,
                        reason=halt_reason,
                        safety_stop=row.get("safety_stop"),
                        integrity_fault=row.get("integrity_fault"),
                        false_public=row.get("false_public"),
                        active_accept_at_or_after_4200=row.get("active_accept_at_or_after_4200"),
                        errors=row.get("errors"),
                        started_in_stage=len(rows_out),
                        unstarted_in_stage=len(cells) - len(rows_out),
                        total_started_in_campaign=design.count_started_cells(base=base_dir),
                        execution_sha=auth["execution_sha"],
                        receipt_sha256=auth["receipt_sha256"],
                        utc=deadline.utc(time.time()),
                    ),
                )
                print(
                    f"  !! R44 GLOBAL HARD STOP on {stage} #{c['order']} "
                    f"({c['block_id']} {c['arm']}): {halt_reason}",
                    flush=True,
                )
                break

        save(
            root / "batch-summary.json",
            dict(
                stage=stage,
                campaign=design.CAMPAIGN,
                complete=ok_all and len(rows_out) == len(cells),
                stopped=not ok_all,
                hard_stopped=hard_stopped,
                stop_reason=stop_reason,
                started=len(rows_out),
                planned=len(cells),
                total_started_in_campaign=design.count_started_cells(base=base_dir),
                utc=deadline.utc(time.time()),
                ledger_sha256=sha(root / "ledger.csv") if rows_out else None,
            ),
        )
    check(authority.assert_free(), "shared lock not released")
    return ok_all and not hard_stopped


def main() -> int:
    ap = argparse.ArgumentParser(description="R44 async XR runner (G2 / G3)")
    ap.add_argument("stage", choices=("G2", "G3"))
    ap.add_argument("--receipt", type=Path, default=design.DEFAULT_RECEIPT_PATH)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    ok = run_stage(args.stage, receipt_path=args.receipt, resume=args.resume)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
