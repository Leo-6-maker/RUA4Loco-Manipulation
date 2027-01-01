"""Isolated cold-start async XR MuJoCo batch runner for R45 (`M`, `T`).

Fixes R44 Errata:
1. Reads `claim_tick` from `settlement.json` (never missing `report["outcome"]["claim_tick"]`).
2. Sets `internal_false_done` strictly as `int(final_phase == "DONE" and at42 == 0)`.
3. Verifies single-thread BLAS env (`OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`) before fork
   to prevent the OpenBLAS multi-thread pre-spawn failure observed on R44 G2 Cell #1.
4. Enforces `design.assert_authorized()` (default-deny `LAUNCH_AUTHORIZED=False`) and STOP checks.
"""

from __future__ import annotations

import argparse
import csv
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

from research.r35b.b2.intake import digest, load, require, same
from research.r36_joint.launch import _exchange
from research.r36b import evidence
from research.r36b.allocation import goal_history
from research.r36b.g1 import grade as g1_grade
from research.r37 import authority, island
from research.r37.records import check, save, sha
from research.r38 import tail
from research.r41a.runner import _freeze, should_hard_stop, summarize_cell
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
            folder / "settlement.json",
            dict(
                task_id=bind["task_id"],
                session_id=bind["session_id"],
                claim_tick=v.claim_tick,
                public_decision=decision,
                online=asdict(online),
                quality=quality,
            ),
        )
    except Exception as exc:
        technical = True
        errors.append(type(exc).__name__ + ": " + str(exc))
        out["eligible_for_acceptance"] = False if protected or p["at42"] is False else None
    else:
        if decision == "accepted" and not out["eligible_for_acceptance"]:
            out["false_public"] = True
        out["full_acceptance"] = decision == "accepted" and bool(out["eligible_for_acceptance"])
    out["technical_failure"] = bool(technical)
    out["errors"] = errors
    return out


def extract_r45_extras(folder: Path, cell: dict, report: dict, row: dict) -> dict:
    """Compute R45 boundary, fixed claim_tick/internal_false_done, and REGRASP_B_DESCEND columns."""
    rec = load(folder / "record.json") if (folder / "record.json").exists() else {}
    stl = load(folder / "settlement.json") if (folder / "settlement.json").exists() else {}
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

    # Fixed Erratum #1: read claim_tick from settlement.json (fallback policy done_tick if claimed)
    done_tick = pol.get("done_tick", -1)
    claimed = bool(pol.get("claimed_success", False))
    claim_tick = stl.get("claim_tick")
    if claim_tick is None and claimed and isinstance(done_tick, int) and done_tick >= 0:
        claim_tick = done_tick

    cred = report["outcome"].get("credible_claim")
    false_claim = report["outcome"].get("false_claim")
    # Fixed Erratum #2: true internal_false_done ONLY when final_phase == "DONE" and at42 == 0
    final_phase = str(row.get("final_phase", ""))
    internal_false_done = int(final_phase == "DONE" and row.get("at42") == 0)

    # R45 REGRASP_B_DESCEND progress & early-close telemetry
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
    wg_reg = [
        s.get("decision")
        for s in sh
        if s.get("kind") == "windup"
        and s.get("phase") == "REGRASP_B_DESCEND"
        and s.get("decision") != "KEEP"
    ]

    return dict(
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
        r45_regrasp_descend_cmds=len(reg_cmds),
        r45_regrasp_descend_ms=reg_ms,
        r45_early_close=int(bool(ec_ev)),
        r45_early_close_tick=int(ec_ev[0]["tick"]) if ec_ev else "NA",
        r45_early_close_drop_mm=ec_ev[0]["actual_drop_mm"] if ec_ev else "NA",
        r45_early_close_gain=ec_ev[0]["gain"] if ec_ev else "NA",
        r45_wg_nonkeep=len(wg_reg),
        active_accept_at_or_after_4200=active_4200,
        dup_pending_cmds=dup_pending,
        late_cmd_after_4191=late_4191,
    )


def _check_single_thread_blas() -> None:
    """Guard against OpenBLAS/OMP multi-threaded fork crash observed on R44 G2 Cell #1."""
    for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"):
        val = os.environ.get(key)
        if val != "1":
            raise RuntimeError(
                f"R45 requires {key}=1 before Python startup to guarantee single-threaded fork "
                f"(got {val!r})."
            )


def run_cell(
    root: Path,
    cell: dict,
    assets_expected: dict,
    fd: int,
    *,
    base: Path | None = None,
) -> tuple[dict, bool, str]:
    check(cell["stage"] in ("M", "T"), "runner.py runs async XR stages M/T only")
    design.reserve_ticket(root, cell, base=base)
    folder = root / cell["run_id"]
    folder.mkdir(mode=0o700, exist_ok=False)
    t0 = time.monotonic()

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
                blocks_sha256=cell["blocks_sha256"],
            ),
        )
        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        state = dict(exit_code=None)
        sup: _R45Supervisor | None = None
        try:
            with channel, child:
                env = dict(
                    os.environ,
                    R34_ISLAND="1",
                    CHANNEL=str(child.fileno()),
                    TOKEN=str(key),
                    OCS2_CODEGEN_DIR=str(folder / "cache"),
                    ASYNC_REALTIME="1",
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
                try:
                    exe = runtime.R45Execution(cell, channel, key, folder, selector=policy.select)
                    sup = _R45Supervisor(folder, cell, exe.task, exe.s.session_id, exe.s.start_ns)
                    try:
                        _exchange(exe, proc, folder, state, cancel_when=None)
                    finally:
                        save(folder / "record.json", exe.audit())
                        evidence.durable(folder, exe.s)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=5)
                    state["exit_code"] = proc.returncode
        except Exception as exc:
            state["execution_error"] = type(exc).__name__
            state["detail"] = str(exc)[:240]

        p = g1_grade.freeze_physical(
            folder,
            folder / "physical.json",
            goal_history(cell["template"]),
            cell["origin_step"],
            exit_code=state["exit_code"],
        )
        g1_grade._write(
            folder / "termination.json",
            dict(
                exit_code=state["exit_code"],
                physical=g1_grade._hash(p),
                error=state.get("execution_error"),
            ),
        )
        out = _finish(folder, cell, sup, selector=policy.select)
        g1_grade._write(
            folder / "report.json",
            dict(cell=cell, physical=p, outcome=out, state=state),
        )
        return not out["technical_failure"]

    island._enter(folder, fd, work)
    cost_s = round(time.monotonic() - t0, 2)
    report = load(folder / "report.json")
    row = summarize_cell(folder, cell, cost_s=cost_s)
    row.update(extract_r45_extras(folder, cell, report, row))

    stop_hit, stop_reason = should_hard_stop(row)
    if not stop_hit and int(row["active_accept_at_or_after_4200"]) > 0:
        stop_hit, stop_reason = True, "active_accept_at_or_after_4200"
    if not stop_hit and int(row["dup_pending_cmds"]) > 0:
        stop_hit, stop_reason = True, "duplicate_pending_cmd"
    if not stop_hit and int(row["unauthorized"]) > 0:
        stop_hit, stop_reason = True, "unauthorized_write"
    if not stop_hit and report["outcome"].get("technical_failure"):
        stop_hit, stop_reason = True, f"technical_failure:{report['outcome'].get('errors')}"

    if stop_hit:
        design.write_stop_marker(
            base,
            dict(
                campaign=design.CAMPAIGN,
                stage=cell["stage"],
                block_id=cell["block_id"],
                arm=cell["arm"],
                run_id=cell["run_id"],
                reason=stop_reason,
            ),
        )
    return row, stop_hit, stop_reason


def run_stage(
    stage: str,
    *,
    base: Path | None = None,
    resume: bool = False,
) -> Path:
    check(stage in ("M", "T"), f"runner.py supports stages M/T only (got {stage})")
    design.assert_authorized(stage=stage, needed_cells=1, base=base)
    _check_single_thread_blas()
    cells = design.expand_stage(stage)
    root = design.target(stage, base)
    if not resume:
        check(not root.exists(), f"{root.name} already exists; pass --resume to continue")
        root.mkdir(parents=True, mode=0o700)
        _freeze(root, cells)
    else:
        check(root.is_dir(), f"cannot resume missing directory {root.name}")
        existing = load(root / "assigned.json")
        check(existing == cells, "assigned.json drift on resume")

    ledger_path = root / "ledger.csv"
    done_rows: list[dict] = []
    done_ids: set[str] = set()
    if ledger_path.is_file():
        with ledger_path.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                done_rows.append(r)
                done_ids.add(r["run_id"])

    with authority.exclusive(design.DEFAULT_LOCK_PATH) as fd:
        assets_expected = island.linux.assets()
        for cell in cells:
            if cell["run_id"] in done_ids:
                continue
            design.check_stop_free(base)
            row, stop_hit, stop_reason = run_cell(root, cell, assets_expected, fd, base=base)
            done_rows.append(row)
            fields = list(done_rows[0].keys())
            tmp = root / "ledger.csv.tmp"
            with tmp.open("w", encoding="utf-8", newline="\n") as fh:
                w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
                w.writeheader()
                w.writerows(done_rows)
            shutil.move(str(tmp), str(ledger_path))
            if stop_hit:
                raise RuntimeError(
                    f"R45 STOP triggered on {cell['block_id']} {cell['arm']}: {stop_reason}"
                )
    return ledger_path


def main() -> None:
    ap = argparse.ArgumentParser(description="R45 async XR isolated runner (Stages M, T)")
    ap.add_argument("--stage", required=True, choices=("M", "T"))
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    run_stage(args.stage, resume=args.resume)


if __name__ == "__main__":
    main()
