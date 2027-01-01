"""Isolated cold-start async XR MuJoCo batch runner for R45 (`M`, `T`).

Directly reuses the proven R44 execution & real public settlement chain (A1.1–A1.4, A4):
- Verifies single-thread BLAS env (`OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`).
- Initializes inside `authority.exclusive()` using `tail.verify_build()["original"]` and atomic
  `assigned.json` + `preflight.json`.
- Spawns plant ONCE ONLY after XR is ready via `_exchange(run, child, spawn, key, folder, state)`.
- Calls real `_freeze(folder, cell, exit_code=..., summary=...)`, `evidence.archive(run)`, and
  real `_finish(...)` -> `assessment.json`, `g1_grade._settle`, `g1_grade.reconcile`, `caller.json`,
  `grade.json` (NEVER hand-rolled fake settlement).
- Checks `ok = island._enter(...)`, passes `(folder, cell, report, cost_s)` to `summarize_cell`
  and `(row, bool(ok))` to `should_hard_stop`, plus `wg_retract_unverified`, `active_4200`,
  `dup_pending`, and unsettled-ticket STOP checks.
- Cross-checks `claim_tick` from `assessment.json` / `causal.json` / `record.json` (fixing R44
  Erratum #1), restricts `internal_false_done` strictly to `final_phase == "DONE" and at42 == 0`
  (fixing R44 Erratum #2), and records full `REGRASP_B_DESCEND` progress & early-close telemetry.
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
from datetime import UTC, datetime
from pathlib import Path

from research.r35b.b2.intake import digest, load, require, same
from research.r36_joint.launch import _exchange
from research.r36b import evidence
from research.r36b.allocation import goal_history
from research.r36b.g1 import grade as g1_grade
from research.r37 import authority, deadline, island
from research.r37.records import check, save, sha
from research.r38 import tail
from research.r41a.runner import _freeze, _git_head, should_hard_stop, summarize_cell
from rua.harness.mobile import MobileTask

from . import design, policy, runtime
from .design import request_for


class _R45Supervisor:
    def __init__(self, folder: Path, cell: dict, task, session_id: str, start_ns: int):
        req = task.request
        require(
            type(task) is MobileTask
            and req == request_for(cell)
            and req.task_id == cell["run_id"]
            and req.max_retries == 3
            and req.goal_xy == goal_history(cell["template"])[0][1],
            "foreign R45 runtime",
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


def _finish(folder: Path, cell: dict, supervisor: _R45Supervisor | None, *, selector):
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


def extract_r45_extras(folder: Path, cell: dict, report: dict, row: dict) -> dict:
    """Compute R45 boundary, cross-checked claim_tick, fixed false_done, and REGRASP telemetry."""
    rec = load(folder / "record.json") if (folder / "record.json").exists() else {}
    assess = load(folder / "assessment.json") if (folder / "assessment.json").exists() else {}
    causal = load(folder / "causal.json") if (folder / "causal.json").exists() else {}
    pol = rec.get("policy", {})
    sh = rec.get("shadow", [])
    props = rec.get("proposals", [])
    cmds = causal.get("commands", [])

    active_4200 = sum(
        1
        for c in cmds
        if c.get("accepted")
        and int(c.get("rx_tick", -1)) >= 4200
        and c.get("event") in ("submit", "walk", "grip", "cancel", "release")
    )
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

    sent_cids = [
        int(p["packet"][1]) for p in props if p.get("state") == "sent" and int(p["packet"][0]) != 0
    ]
    dup_pending = sum(cnt - 1 for cnt in Counter(sent_cids).values() if cnt > 1)
    late_4191 = sum(
        1
        for p in props
        if p.get("state") == "sent" and int(p["packet"][0]) in (1, 5) and int(p["tick"]) >= 4192
    )

    # A1.3: Cross-check claim_tick from assessment replay + causal replay + online record
    replay_claim = assess.get("replay", {}).get("claim_tick")
    causal_claim = causal.get("replay", {}).get("claim_tick")
    online_claim = rec.get("online", {}).get("claim_tick")
    claim_tick = replay_claim if replay_claim is not None else causal_claim
    if claim_tick is None:
        claim_tick = online_claim
    if replay_claim is not None and causal_claim is not None:
        check(replay_claim == causal_claim, f"claim_tick drift: {replay_claim} != {causal_claim}")

    done_tick = pol.get("done_tick", -1)
    claimed_internal = int(bool(pol.get("claimed_success", False)))
    cred = report["outcome"].get("credible_claim")
    false_claim = report["outcome"].get("false_claim")
    final_phase = str(row.get("final_phase", ""))
    at42_v = _safe_int(row.get("at42"))
    # Fixed Erratum #2: true internal_false_done ONLY when final_phase == "DONE" and at42 == 0
    internal_false_done = int(final_phase == "DONE" and at42_v == 0)

    wg_unver = sum(
        1 for s in sh if s.get("kind") == "wg_safe_retract" and s.get("action") == "unverified_halt"
    )
    dl_holds = sum(1 for s in sh if s.get("kind") == "r43_deadline_guard")

    # R45 REGRASP_B_DESCEND progress, early-close, rebound, and actual close-grip telemetry
    trace = pol.get("trace", [])
    reg_idxs = [i for i, (_, ph) in enumerate(trace) if ph == "REGRASP_B_DESCEND"]
    if reg_idxs:
        i0 = reg_idxs[-1]
        t_enter = int(trace[i0][0])
        t_exit = int(trace[i0 + 1][0]) if i0 + 1 < len(trace) else 4200
        reg_cmds = [
            p
            for p in props
            if p.get("state") == "sent"
            and p.get("phase") == "REGRASP_B_DESCEND"
            and t_enter <= int(p["tick"]) <= t_exit
        ]
        reg_ms = (t_exit - t_enter) * 10
    else:
        reg_cmds = []
        reg_ms = 0

    ec_ev = [s for s in sh if s.get("kind") == "r45_regrasp_early_close"]
    ec_eval = [s for s in sh if s.get("kind") == "r45_regrasp_eval"]
    wg_reg = [
        s.get("decision")
        for s in sh
        if s.get("kind") == "windup"
        and s.get("phase") == "REGRASP_B_DESCEND"
        and s.get("decision") != "KEEP"
    ]
    close_sent = [
        p
        for p in props
        if p.get("state") == "sent"
        and p.get("phase") == "REGRASP_B_CLOSE"
        and int(p["packet"][0]) == 3
    ]
    first_ec = ec_ev[0] if ec_ev else None

    return dict(
        stage=cell["stage"],
        xr_added_ms=cell["xr_added_ms"],
        relative_rl_phase=cell["relative_rl_phase"],
        vision_seed=cell["vision_seed"],
        done_tick=done_tick if isinstance(done_tick, int) else "NA",
        claimed_internal=claimed_internal,
        claim_tick="NA" if claim_tick is None else int(claim_tick),
        credible_claim="NA" if cred is None else int(bool(cred)),
        false_claim="NA" if false_claim is None else int(bool(false_claim)),
        unauthorized=int(bool(report["outcome"].get("unauthorized"))),
        internal_false_done=internal_false_done,
        entered_regrasp_b_descend=int(bool(reg_idxs)),
        r45_regrasp_descend_cmds=len(reg_cmds),
        r45_regrasp_descend_ms=reg_ms,
        r45_eval_count=len(ec_eval),
        r45_early_close=int(bool(ec_ev)),
        r45_early_close_tick=int(first_ec["tick"]) if first_ec else "NA",
        r45_early_close_drop_mm=first_ec["actual_drop_mm"] if first_ec else "NA",
        r45_early_close_gain=first_ec["gain"] if first_ec else "NA",
        r45_early_close_rebound=(int(float(first_ec["actual_drop_mm"]) < 0.0) if first_ec else 0),
        r45_early_close_age_ms=(
            first_ec["age_ms"] if (first_ec and first_ec.get("age_ms") is not None) else "NA"
        ),
        r45_close_grip_sent_tick=int(close_sent[-1]["tick"]) if close_sent else "NA",
        r45_wg_nonkeep=len(wg_reg),
        wg_retract_unverified=wg_unver,
        r45_deadline_holds=dl_holds,
        active_accept_at_or_after_4200=active_4200,
        dup_pending_cmds=dup_pending,
        late_cmd_after_4191=late_4191,
    )


def check_single_thread_blas() -> None:
    """Guard against OpenBLAS/OMP multi-threaded fork crash observed on R44 G2 Cell #1."""
    for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"):
        val = os.environ.get(key)
        if val != "1":
            raise RuntimeError(
                f"R45 requires {key}=1 before Python startup to guarantee single-threaded fork "
                f"(got {val!r})."
            )


def _conservative_cell_s(recent_s: list[float]) -> float:
    if not recent_s:
        return design.WHOLE_BLOCK_MIN_S_PER_CELL
    window = sorted(recent_s[-design.RECENT_WINDOW_CELLS :])
    p90 = window[min(len(window) - 1, int(0.9 * len(window)))]
    return max(design.WHOLE_BLOCK_MIN_S_PER_CELL, p90 + design.RECENT_P90_PADDING_S)


def _write_ledger(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    for r in rows[1:]:
        for k in r:
            if k not in fields:
                fields.append(k)
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    shutil.move(str(tmp), str(path))


def run_cell(
    fd: int,
    root: Path,
    cell: dict,
    assets_expected: dict,
    *,
    receipt_path: Path,
    base_dir: Path | None = None,
    selector=policy.select,
    require_git: bool = True,
    require_host_plant: bool = True,
    now_utc: datetime | None = None,
    repo_root: Path = design.ROOT,
) -> tuple[dict, bool, str]:
    check(cell["stage"] in ("M", "T"), "runner.py runs async XR stages M/T only")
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

    def work(bound):
        bound()
        start_ns = time.monotonic_ns()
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
            ),
        )

        run = supervisor = None
        state: dict[str, object] = dict(exit_code=None)
        try:
            key = secrets.randbelow(2**27) + 1
            channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with channel, child:
                run = runtime.R45Execution(cell, channel, key, folder, selector=selector)
                supervisor = _R45Supervisor(folder, cell, run.task, run.s.session_id, start_ns)

                def spawn(ch_fd, tok):
                    bound()
                    design.check_stop_free(base=base_dir)
                    now_chk = now_utc.astimezone(UTC) if now_utc is not None else datetime.now(UTC)
                    check(
                        now_chk < design._parse_utc(design.NO_NEW_START_UTC),
                        "past no-new-start cutoff right before spawn",
                    )
                    if require_host_plant:
                        check(
                            sha(Path(cmd[0])) == tail.BINARY_SHA == design.PLANT_SHA256,
                            "frozen plant drift before spawn",
                        )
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
        row_u = dict(
            order=cell["order"],
            stage=cell["stage"],
            block_id=cell["block_id"],
            position=cell["position"],
            arm=cell["arm"],
            run_id=cell["run_id"],
            template=cell["template"],
            delay_ms=cell["delay_ms"],
            xr_added_ms=cell["xr_added_ms"],
            phase=cell["phase"],
            shift=cell["shift"],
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
    row.update(extract_r45_extras(folder, cell, report, row))
    row["exec_git_sha"] = tkt["execution_sha"]
    row["head_sha"] = tkt["head_sha"]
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
    if not halt and int(row["unauthorized"]) > 0:
        halt = True
        halt_reason = "unauthorized_write"
    return row, (not halt), halt_reason


def run_stage(
    stage: str,
    *,
    receipt_path: Path = design.DEFAULT_RECEIPT_PATH,
    resume: bool = False,
    selector=policy.select,
    base_dir: Path | None = None,
    require_git: bool = True,
    require_host_plant: bool = True,
    now_utc: datetime | None = None,
    repo_root: Path = design.ROOT,
    max_cells: int | None = None,
) -> bool:
    check(stage in ("M", "T"), f"async XR runner only supports M/T, got: {stage}")
    check_single_thread_blas()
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
            require_git=require_git,
            require_host_plant=require_host_plant,
            now_utc=now_utc,
            repo_root=repo_root,
        )
        if root.exists():
            check(resume, f"R45 stage output already exists (pass --resume to continue): {root}")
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
                    protocol_sha256=design.PROTOCOL_SHA256,
                    policy_sha256=design.POLICY_SHA256,
                    blocks_sha256=design.BLOCKS_SHA256,
                    binary_sha=tail.BINARY_SHA,
                    assets=assets_expected,
                    n_cells=len(cells),
                    utc=deadline.utc(time.time()),
                    auth_check=auth,
                ),
            )

        tkt_audit = design.audit_campaign_tickets(base=base_dir)
        existing_tickets = set(tkt_audit["run_ids"])
        ok_all = True
        ran_here = 0

        for c in cells:
            if max_cells is not None and ran_here >= max_cells:
                break
            rid = c["run_id"]
            if rid in done_run_ids:
                continue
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
                    require_git=require_git,
                    require_host_plant=require_host_plant,
                    now_utc=now_utc,
                    repo_root=repo_root,
                )
            except Exception as exc:
                stop_reason = f"window_or_quota_guard: {exc}"
                ok_all = False
                print(f"  !! R45 HALT BEFORE {stage} #{c['order']}: {stop_reason}", flush=True)
                break

            island.old.lock_fd(fd)
            print(
                f"[R45-{stage} {c['order']:03d}/{len(cells)}] {c['block_id']} {c['template']} "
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
                require_git=require_git,
                require_host_plant=require_host_plant,
                now_utc=now_utc,
                repo_root=repo_root,
            )
            rows_out.append(row)
            done_run_ids.add(rid)
            existing_tickets.add(rid)
            ran_here += 1
            if row.get("cost_s") not in ("", "NA", None):
                recent_s.append(float(row["cost_s"]))

            print(
                f"  -> at42={row['at42']} exit42={row['delivered_exit42']} "
                f"full={row['full_acceptance']} J={row['J']} stop={row['safety_stop']} "
                f"ec={row.get('r45_early_close')} cmds={row.get('r45_regrasp_descend_cmds')} "
                f"drop={row.get('r45_early_close_drop_mm')} phase={row.get('final_phase')} "
                f"({row['cost_s']}s)",
                flush=True,
            )
            _write_ledger(root / "ledger.csv", rows_out)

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
                        wg_retract_unverified=row.get("wg_retract_unverified"),
                        active_accept_at_or_after_4200=row.get("active_accept_at_or_after_4200"),
                        utc=deadline.utc(time.time()),
                    ),
                )
                print(
                    f"  !! R45 HARD STOP on {c['block_id']} {c['arm']}: {halt_reason}", flush=True
                )
                break

        if hard_stopped and not design.stop_path(base_dir).exists():
            design.write_stop_marker(
                base_dir,
                dict(
                    campaign=design.CAMPAIGN,
                    stage=stage,
                    reason=stop_reason,
                    utc=deadline.utc(time.time()),
                ),
            )

        save(
            root / "summary.json",
            dict(
                campaign=design.CAMPAIGN,
                stage=stage,
                planned_cells=len(cells),
                completed_cells=len(rows_out),
                started_total_campaign=design.count_started_cells(base=base_dir),
                ok_all=ok_all,
                hard_stopped=hard_stopped,
                stop_reason=stop_reason,
                utc=deadline.utc(time.time()),
            ),
        )
    return ok_all


def main() -> None:
    ap = argparse.ArgumentParser(description="R45 async XR isolated runner (Stages M, T)")
    ap.add_argument("--stage", required=True, choices=("M", "T"))
    ap.add_argument("--receipt", type=Path, default=design.DEFAULT_RECEIPT_PATH)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    ok = run_stage(args.stage, receipt_path=args.receipt, resume=args.resume)
    raise SystemExit(0 if ok else 2)


if __name__ == "__main__":
    main()
