"""Isolated cold-start MuJoCo batch runner for R43 (`S`, `M`, `C`, `X`) with unified STOP governance."""

from __future__ import annotations

import csv
import os
import secrets
import socket
import subprocess
import sys
import time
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
from research.r37.records import ROOT, check, save, sha
from research.r38 import tail
from research.r41a.runner import _freeze, _git_head, should_hard_stop, summarize_cell
from research.r42b import docking_guard
from rua.harness.mobile import MobileTask

from . import design, policy, runtime
from .design import request_for


def _git_is_clean() -> bool:
    out = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()
    return out == ""


class _R43Supervisor:
    def __init__(self, folder: Path, cell: dict, task, session_id: str, start_ns: int):
        req = task.request
        require(
            type(task) is MobileTask
            and req == request_for(cell)
            and req.task_id == cell["run_id"]
            and req.max_retries == 3
            and req.goal_xy == goal_history(cell["template"])[0][1],
            "foreign R43 runtime",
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


def _finish(folder: Path, cell: dict, supervisor: _R43Supervisor | None, *, selector):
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


def run_cell(
    fd: int, root: Path, cell: dict, assets_expected: dict, *, selector=policy.select
) -> tuple[dict, bool, str]:
    folder = root / cell["run_id"]
    g1_grade._write(
        g1_grade._ticket(folder),
        dict(
            matrix=digest(root / "assigned.json"),
            run_id=folder.name,
            cell=g1_grade._hash(cell),
            start_ns=time.monotonic_ns(),
            git_sha=_git_head(),
        ),
    )
    folder.mkdir(mode=0o700, exist_ok=False)
    t0 = time.monotonic()

    def work(bound):
        bound()
        start_ns = time.monotonic_ns()
        cmd, assets = island.linux.prepare(folder, cell)
        check(assets == assets_expected, "frozen controller asset drift")
        cmd[0] = str(tail.PLANT)
        check(sha(Path(cmd[0])) == tail.BINARY_SHA, "frozen testbed34 binary drift")
        g1_grade._write(
            folder / "inputs.json",
            dict(
                cell=cell,
                assets=assets,
                actual_testbed=tail.BINARY_SHA,
                git_sha=_git_head(),
            ),
        )

        run = supervisor = None
        state: dict[str, object] = dict(exit_code=None)
        try:
            key = secrets.randbelow(2**27) + 1
            channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with channel, child:
                run = runtime.R43Execution(cell, channel, key, folder, selector=selector)
                supervisor = _R43Supervisor(folder, cell, run.task, run.s.session_id, start_ns)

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
        raise RuntimeError(f"isolated worker crashed before sealing grade.json in {folder}")
    report = load(folder / "grade.json")
    row = summarize_cell(folder, cell, report, cost_s)

    a_v = _safe_int(row["at42"])
    m_v = _safe_int(row["measured_exit42"])
    f_v = _safe_int(row["full_acceptance"])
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

    rec = load(folder / "record.json") if (folder / "record.json").exists() else {}
    sh = rec.get("shadow", [])
    row["wg_safe_retract_lifts"] = sum(
        1 for s in sh if s.get("kind") == "wg_safe_retract" and s.get("action") == "lift"
    )
    row["wg_retract_unverified"] = sum(
        1 for s in sh if s.get("kind") == "wg_safe_retract_unverified_halt"
    )
    row["dock_guard_clamps_a"] = sum(
        1
        for s in sh
        if s.get("kind") == "r42b_dock_guard"
        and s.get("stage") in ("waypoint_clamp", "cd_waypoint_clamp")
        and s.get("station") == "A"
    )
    row["dock_guard_clamps_b"] = sum(
        1
        for s in sh
        if s.get("kind") == "r42b_dock_guard"
        and s.get("stage") in ("waypoint_clamp", "cd_waypoint_clamp")
        and s.get("station") == "B"
    )
    row["dock_guard_tapers_a"] = sum(
        1
        for s in sh
        if s.get("kind") == "r42b_dock_guard"
        and s.get("stage") == "clamp_walk"
        and s.get("station") == "A"
    )
    row["dock_guard_tapers_b"] = sum(
        1
        for s in sh
        if s.get("kind") == "r42b_dock_guard"
        and s.get("stage") == "clamp_walk"
        and s.get("station") == "B"
    )
    row["dock_guard_early_stops"] = sum(
        1 for s in sh if s.get("kind") == "r42b_dock_guard" and s.get("stage") == "early_stop"
    )
    row["dock_guard_backoffs"] = sum(
        1
        for s in sh
        if s.get("kind") == "r42b_dock_guard"
        and s.get("stage")
        in (
            "r42b_nose_backoff_check_b",
            "r42b_nose_backoff_preplace_b",
            "r42b_nose_backoff_open_a",
            "r42b_nose_backoff_pregrasp_a",
        )
    )
    row["r43_clean_retract_cmds"] = sum(1 for s in sh if s.get("kind") == "r43_clean_retract")
    row["r43_tv_skip_ret2"] = sum(
        1 for s in sh if s.get("kind") == "r43_term_verify" and s.get("stage") == "skip_ret2"
    )
    row["r43_tv_fast_done"] = sum(
        1 for s in sh if s.get("kind") == "r43_term_verify" and s.get("stage") == "fast_done"
    )
    row["r43_mf_holds"] = sum(1 for s in sh if s.get("kind") == "r43_mf_hold")
    row["r43_deadline_holds"] = sum(1 for s in sh if s.get("kind") == "r43_deadline_guard")
    row["entered_pre_place"] = int(
        any(p.get("phase") == "PRE_PLACE" for p in rec.get("proposals", []))
        or row["final_phase"]
        in ("PRE_PLACE", "DESCEND_PLACE", "RELEASE", "RETRACT", "VERIFY_TERMINAL", "DONE")
    )

    halt, halt_reason = should_hard_stop(row, bool(ok))
    if not halt and int(row["wg_retract_unverified"]) > 0:
        halt = True
        halt_reason = "no_safe_terminal_state_wg_retract_unverified"
    return row, (not halt), halt_reason


def run_stage(
    stage: str,
    *,
    selector=policy.select,
    require_clean_git: bool = True,
    base_dir: Path | None = None,
) -> bool:
    check(stage in ("S", "S2", "M", "C", "X"), f"invalid R43 runner stage: {stage}")
    design.verify_blocks_file()
    if require_clean_git:
        check(_git_is_clean(), "R43 requires clean git working tree before physics launch")
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage(stage)
    root = design.target(stage, base=base_dir)
    check(not root.exists(), f"R43 stage output already exists (never overwrite): {root}")

    rows_out: list[dict] = []
    stop_reason = ""
    with authority.exclusive() as fd:
        win = design.check_window_and_stop(stage, needed_s=120.0, base=base_dir)
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        save(root / "assigned.json", cells)
        save(
            root / "preflight.json",
            dict(
                stage=stage,
                campaign=design.CAMPAIGN,
                parent_r42b_sha=design.PARENT_R42B,
                parent_r42b_stop_intact=(
                    (base_dir or design.experiments_root()) / "r42b-agy-v1-STOP.json"
                ).exists(),
                launch_utc=design.LAUNCH_UTC,
                deadline_utc=design.DEADLINE_UTC,
                no_new_cell_cutoff_utc=design.NO_NEW_CELL_CUTOFF_UTC,
                user_grant_note=design.USER_GRANT_NOTE,
                exec_git_sha=_git_head(),
                git_clean=_git_is_clean(),
                blocks_sha256=design.BLOCKS_SHA256,
                utc=deadline.utc(time.time()),
                window_check=win,
                binary_sha=tail.BINARY_SHA,
                assets=assets_expected,
                n_cells=len(cells),
            ),
        )
        ok_all = True
        for c in cells:
            try:
                need_pair_s = 120.0 if c["position"] == 1 else 65.0
                design.check_window_and_stop(stage, needed_s=need_pair_s, base=base_dir)
            except ValueError as exc:
                stop_reason = f"window_or_stop_guard: {exc}"
                ok_all = False
                print(f"  !! R43 HALT BEFORE {stage} #{c['order']}: {stop_reason}", flush=True)
                break

            island.old.lock_fd(fd)
            print(
                f"[R43-{stage} {c['order']:03d}/{len(cells)}] {c['block_id']} {c['template']} "
                f"delay={c['delay_ms']}ms arm={c['arm']} ...",
                flush=True,
            )
            row, proceed, halt_reason = run_cell(fd, root, c, assets_expected, selector=selector)
            rows_out.append(row)
            print(
                f"  -> at42={row['at42']} exit42={row['delivered_exit42']} "
                f"full={row['full_acceptance']} J={row['J']} stop={row['safety_stop']} "
                f"noseA={row['min_nose_a_raw_mm']} noseB={row['min_nose_b_raw_mm']} "
                f"wrA={row['min_wrist_a_mm']} rt={row['r43_clean_retract_cmds']} "
                f"tv={row['r43_tv_skip_ret2']}/{row['r43_tv_fast_done']} "
                f"dl={row['r43_deadline_holds']} phase={row['final_phase']} ({row['cost_s']}s)",
                flush=True,
            )
            with (root / "ledger.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(rows_out)
            if not proceed:
                stop_reason = halt_reason
                ok_all = False
                save(
                    design.stop_marker(base=base_dir),
                    dict(
                        campaign=design.CAMPAIGN,
                        stage=stage,
                        order=c["order"],
                        block_id=c["block_id"],
                        arm=c["arm"],
                        run_id=c["run_id"],
                        reason=halt_reason,
                        safety_stop=row["safety_stop"],
                        integrity_fault=row["integrity_fault"],
                        wg_retract_unverified=row["wg_retract_unverified"],
                        errors=row["errors"],
                        started_in_stage=len(rows_out),
                        unstarted_in_stage=len(cells) - len(rows_out),
                        total_started_in_campaign=design.count_started_cells(base=base_dir),
                        utc=deadline.utc(time.time()),
                    ),
                )
                print(
                    f"  !! R43 GLOBAL HARD STOP on {stage} #{c['order']} "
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
                stop_reason=stop_reason,
                started=len(rows_out),
                planned=len(cells),
                total_started_in_campaign=design.count_started_cells(base=base_dir),
                utc=deadline.utc(time.time()),
                ledger_sha256=sha(root / "ledger.csv") if rows_out else None,
            ),
        )
    check(authority.assert_free(), "shared lock not released")
    return ok_all


if __name__ == "__main__":
    check(
        len(sys.argv) == 2 and sys.argv[1] in ("S", "S2", "M", "C", "X"),
        "usage: python -m research.r43.runner <S|S2|M|C|X>",
    )
    if not run_stage(sys.argv[1]):
        raise SystemExit(1)
