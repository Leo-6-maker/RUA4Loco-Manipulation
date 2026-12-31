"""Isolated cold-start MuJoCo batch runner for R40.

Enforces:
  - Frozen tail.PLANT binary SHA-256 and all 11 original controller assets.
  - Exclusive shared physics lock ($HOME/.cache/rua/r35-physics.lock).
  - Blind physical scoring (ENDPOINTS.md 42 s window) prior to policy audit.
  - Episode-level safety stop scoring (safety_stop=1, at42=0) without hiding or retrying,
    while halting the batch immediately on any integrity fault (unauthorized write,
    false_public, replay mismatch, archive error, or technical crash).
"""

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

from research.r35b import b13_terminal as terminal
from research.r35b.b2.intake import digest, load, require, same
from research.r36_joint.launch import _exchange
from research.r36b import evidence
from research.r36b.allocation import goal_history
from research.r36b.g1 import grade as g1_grade
from research.r37 import authority, deadline, island
from research.r37.records import check, save, sha
from research.r38 import tail
from rua.harness.mobile import MobileTask

from . import design, runtime
from .design import request_for


def _r40_freeze(folder: Path, cell: dict, *, exit_code, summary):
    p = g1_grade.freeze_physical(
        folder,
        folder / "physical.json",
        goal_history(cell["template"]),
        cell["origin_step"],
        exit_code=exit_code,
    )
    try:
        terminal.encode(summary)
    except (ValueError, TypeError):
        summary = {"error": "unserializable summary", "repr": repr(summary)}
    g1_grade._write(
        folder / "termination.json",
        dict(
            exit_code=exit_code,
            summary=summary,
            physical=digest(folder / "physical.json"),
            sealed_ns=time.monotonic_ns(),
        ),
    )
    return p


class _R40Supervisor:
    def __init__(self, folder: Path, cell: dict, task, session_id: str, start_ns: int):
        req = task.request
        require(
            type(task) is MobileTask
            and req == request_for(cell)
            and req.task_id == cell["run_id"]
            and req.max_retries == 3
            and req.goal_xy == goal_history(cell["template"])[0][1],
            "foreign R40 runtime",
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


def _r40_finish(folder: Path, cell: dict, supervisor: _R40Supervisor | None):
    termination = load(folder / "termination.json")
    p = load(folder / "physical.json")
    require(termination["physical"] == g1_grade._hash(p), "unbound physical result")
    out = g1_grade._empty()
    protected = p["safety_stop"] is True
    errors: list[str] = []
    code = termination["exit_code"]
    # exit_code == 2 is the native MuJoCo safety protection exit!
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
        v = runtime.verify_run(folder, deepcopy(cell), deepcopy(p))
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


def _min_wrist_table_a_mm(folder: Path, origin_step: int) -> float | None:
    """Compute exact minimum x5_link6 capsule clearance to Table A (mm) from states.bin."""
    import numpy as np

    states_path = folder / "states.bin"
    if not states_path.exists():
        return None
    states = np.fromfile(states_path, dtype="<f8").reshape(-1, 64)
    if len(states) <= origin_step:
        return None
    post = states[origin_step:]
    mask = post[:, 16] <= 0.30  # over Table A region before crossing to Table B
    x = post[mask]
    if len(x) == 0:
        return None
    mat = x[:, 18:27].reshape(-1, 3, 3)
    a = x[:, 15:18] * 1000.0 - mat[:, :, 0] * 142.4 - mat[:, :, 2] * 0.1057
    v = mat[:, :, 0] * 90.0
    lo, hi = np.zeros((len(x), 1)), np.ones((len(x), 1))
    for _ in range(37):
        t = (lo + hi) * 0.5
        pt = a + t * v
        r = pt - np.clip(pt, [390.0, -360.0, 0.0], [750.0, 220.0, 500.0])
        neg = np.sum(r * v, axis=1, keepdims=True) < 0.0
        lo, hi = np.where(neg, t, lo), np.where(neg, hi, t)
    gaps = np.linalg.norm(r, axis=1) - 30.0 - 90.0 / (2**37)
    return round(float(np.min(gaps)), 3)


def _summarize_cell(folder: Path, cell: dict, report: dict, cost_s: float) -> dict:
    p = report["physical"]
    out = report["outcome"]
    rec = load(folder / "record.json") if (folder / "record.json").exists() else {}
    pol = rec.get("policy", {})
    shadow = rec.get("shadow", [])
    wg_triggers = sum(
        1 for x in shadow if x.get("kind") == "windup" and x.get("decision") != "KEEP"
    )
    cd_triggers = sum(1 for x in shadow if x.get("kind") == "coupled_dock")
    mv_holds = sum(1 for x in shadow if x.get("kind") == "verify_guard" and x.get("hold"))
    eo_handoffs = sum(
        1 for x in shadow if x.get("kind") == "overlap_v2" and x.get("result") == "HANDOFF"
    )
    eo_waits = sum(1 for x in shadow if x.get("kind") == "overlap_v2" and x.get("result") == "WAIT")
    eo_skip_open = sum(1 for x in shadow if x.get("kind") == "skip_open")
    pd_overrides = sum(1 for x in shadow if x.get("kind") == "grasp_verify" and x.get("held"))
    wh_handoffs = sum(1 for x in shadow if x.get("kind") == "waypoint_handoff")
    stance_triggers = sum(1 for x in shadow if x.get("kind") == "stance")

    # Run 2nd independent physical scorer & measured_exit42 check (frozen R37 retreat.independent)
    measured_exit42 = False
    delivered_exit42 = False
    ind_facts: dict = {}
    if not report["integrity_fault"] and p.get("at42") is not None:
        from research.r37 import retreat

        ind = retreat.independent(
            folder, cell["template"], cell["origin_step"], report["exit_code"], p
        )
        g1_grade._write(folder / "independent.json", ind)
        ind_facts = ind.get("facts", {})
        measured_exit42 = bool(ind["exit"].get("measured_exit42"))
        delivered_exit42 = bool(ind["exit"].get("delivered_exit42"))

    min_wrist_a = _min_wrist_table_a_mm(folder, cell["origin_step"])
    max_xy = ind_facts.get("max_xy_mm", p.get("max_xy_mm"))
    final_xy = ind_facts.get("final_xy_mm")
    path_m = ind_facts.get("path_m", p.get("task_path_m"))
    tcp_path_m = ind_facts.get("tcp_path_m")
    stance_holds = sum(1 for x in shadow if x.get("kind") == "stance_hold")
    return dict(
        order=cell["order"],
        stage=cell["stage"],
        block_id=cell["block_id"],
        position=cell["position"],
        stratum=cell["stratum"],
        arm=cell["arm"],
        template=cell["template"],
        delay_ms=cell["delay_ms"],
        phase=cell["phase"],
        shift=cell["shift"],
        vision_seed=cell["vision_seed"],
        origin_step=cell["origin_step"],
        run_id=cell["run_id"],
        exit_code=report["exit_code"],
        integrity_fault=int(report["integrity_fault"]),
        safety_stop=int(bool(report["protected"])),
        collision=int(bool(p.get("collision"))),
        floor_drop=int(bool(p.get("floor_drop"))),
        at42=int(p["at42"]) if isinstance(p.get("at42"), bool) else "NA",
        measured_exit42=int(measured_exit42),
        delivered_exit42=int(delivered_exit42),
        credible_claim=int(out["credible_claim"])
        if isinstance(out.get("credible_claim"), bool)
        else "NA",
        full_acceptance=int(out["full_acceptance"])
        if isinstance(out.get("full_acceptance"), bool)
        else "NA",
        false_public=int(out["false_public"])
        if isinstance(out.get("false_public"), bool)
        else "NA",
        grasp=int(bool(ind_facts.get("grasp")))
        if ind_facts
        else int(p.get("dual_lift_step") is not None),
        lift=int(bool(ind_facts.get("lift")))
        if ind_facts
        else int(p.get("dual_lift_step") is not None),
        carry=int(bool(ind_facts.get("carry"))) if ind_facts else 0,
        b_regrasp=int(ind_facts.get("b_regrasp", p.get("b_regrasp_closes", 0))),
        b_relift=int(ind_facts.get("b_relift", 0)),
        base_repositions=int(pol.get("base_reposition_count", 0)),
        recoveries=int(pol.get("recovery_attempts", 0)),
        final_phase=str(pol.get("final_phase", "")),
        abort_reason=str(pol.get("abort_reason", "")),
        done_tick=int(pol.get("done_tick", -1)),
        max_xy_mm=round(float(max_xy), 3) if max_xy is not None else "NA",
        final_xy_mm=round(float(final_xy), 3) if final_xy is not None else "NA",
        min_wrist_a_mm=min_wrist_a if min_wrist_a is not None else "NA",
        path_m=round(float(path_m), 4) if path_m is not None else "NA",
        tcp_path_m=round(float(tcp_path_m), 4) if tcp_path_m is not None else "NA",
        wg_triggers=wg_triggers,
        cd_triggers=cd_triggers,
        mv_holds=mv_holds,
        eo_handoffs=eo_handoffs,
        eo_waits=eo_waits,
        eo_skip_open=eo_skip_open,
        pd_overrides=pd_overrides,
        wh_handoffs=wh_handoffs,
        stance_triggers=stance_triggers,
        stance_holds=stance_holds,
        cost_s=round(cost_s, 3),
        errors="; ".join(report["errors"]),
    )


def run_cell(fd: int, root: Path, cell: dict, assets_expected: dict) -> tuple[dict, bool]:
    """Execute one cold-started Linux-namespace-isolated MuJoCo episode."""
    folder = root / cell["run_id"]
    g1_grade._write(
        g1_grade._ticket(folder),
        dict(
            matrix=digest(root / "assigned.json"),
            run_id=folder.name,
            cell=g1_grade._hash(cell),
            start_ns=time.monotonic_ns(),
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
            dict(cell=cell, assets=assets, actual_testbed=tail.BINARY_SHA),
        )

        run = supervisor = None
        state: dict[str, object] = dict(exit_code=None)
        try:
            key = secrets.randbelow(2**27) + 1
            channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with channel, child:
                run = runtime.R40Execution(cell, channel, key, folder)
                supervisor = _R40Supervisor(folder, cell, run.task, run.s.session_id, start_ns)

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
            _r40_freeze(folder, cell, exit_code=state["exit_code"], summary=dict(state))
            if run is not None:
                try:
                    evidence.archive(run)
                except Exception as exc:
                    state["archive_error"] = type(exc).__name__
                    state["archive_detail"] = str(exc)[:240]
                    g1_grade._write(folder / "archive-error.json", state)
            report = _r40_finish(folder, cell, supervisor)
            return not report["integrity_fault"] and not any(k.endswith("error") for k in state)
        finally:
            if run is not None:
                run.s.close()

    ok = island._enter(folder, fd, work)
    cost_s = time.monotonic() - t0
    if not (folder / "grade.json").exists():
        raise RuntimeError(f"isolated worker crashed before sealing grade.json in {folder}")
    report = load(folder / "grade.json")
    row = _summarize_cell(folder, cell, report, cost_s)
    proceed = bool(ok) and not report["integrity_fault"]
    return row, proceed


def run_stage(stage: str) -> bool:
    check(stage in design.STAGES, "unknown R40 stage")
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.matrix(stage)
    root = design.target(stage)
    check(not root.exists(), f"R40 stage output already exists (never overwrite): {root}")

    rows_out: list[dict] = []
    with authority.exclusive() as fd:
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        save(root / "assigned.json", cells)
        save(
            root / "preflight.json",
            dict(
                stage=stage,
                campaign=design.CAMPAIGN,
                utc=deadline.utc(time.time()),
                binary_sha=tail.BINARY_SHA,
                assets=assets_expected,
                n_cells=len(cells),
            ),
        )
        ok_all = True
        for c in cells:
            island.old.lock_fd(fd)
            print(
                f"[{stage} {c['order']:02d}/{len(cells)}] {c['block_id']} {c['template']} "
                f"delay={c['delay_ms']}ms arm={c['arm']} ...",
                flush=True,
            )
            row, proceed = run_cell(fd, root, c, assets_expected)
            rows_out.append(row)
            print(
                f"  -> at42={row['at42']} exit42={row['delivered_exit42']} "
                f"safe_stop={row['safety_stop']} min_wrA={row['min_wrist_a_mm']} "
                f"base_rep={row['base_repositions']} rec={row['recoveries']} "
                f"wg={row['wg_triggers']} cd={row['cd_triggers']} mv={row['mv_holds']} "
                f"eo={row['eo_handoffs']}/{row['eo_skip_open']} "
                f"pd={row['pd_overrides']} wh={row['wh_handoffs']} "
                f"phase={row['final_phase']} abort={row['abort_reason']} ({row['cost_s']}s)",
                flush=True,
            )
            # Persist incremental ledger after every cell
            with (root / "ledger.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
                w.writeheader()
                w.writerows(rows_out)
            if not proceed:
                print(f"  !! INTEGRITY FAULT on order {c['order']}: {row['errors']}", flush=True)
                ok_all = False
                break

        save(
            root / "batch-summary.json",
            dict(
                stage=stage,
                complete=ok_all and len(rows_out) == len(cells),
                started=len(rows_out),
                planned=len(cells),
                utc=deadline.utc(time.time()),
                ledger_sha256=sha(root / "ledger.csv") if rows_out else None,
            ),
        )
    check(authority.assert_free(), "shared lock not released")
    return ok_all


if __name__ == "__main__":
    check(len(sys.argv) == 2, "usage: python -m research.r40.runner <40M1|40H1|40A1>")
    if not run_stage(sys.argv[1]):
        raise SystemExit(1)
