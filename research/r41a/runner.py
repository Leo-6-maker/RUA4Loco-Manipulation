"""Isolated cold-start MuJoCo batch runner for R41-A with strict hard-stop semantics.

Enforces:
  - Frozen tail.PLANT SHA-256 and all 11 original controller assets.
  - Exclusive shared physics lock ($HOME/.cache/rua/r35-physics.lock).
  - Verbatim locked research/r41a/blocks.csv allocation (row-by-row interleaved).
  - STRICT HARD-STOP: any native safety protection (`safety_stop=1`) OR any
    integrity fault immediately terminates that episode, writes STOP.json, and
    halts all new physical starts for the remainder of R41-A (never clearing STOP).
  - Full physical milestone & per-mechanism wire/actuation accounting.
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
from research.r37.records import ROOT, check, save, sha
from research.r38 import tail
from research.r40.runner import _min_wrist_table_a_mm
from rua.harness.mobile import MobileTask

from . import design, policy, runtime
from .design import request_for


def _git_head() -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        return out
    except Exception:
        return "unknown"


def _freeze(folder: Path, cell: dict, *, exit_code, summary):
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


class _R41ASupervisor:
    def __init__(self, folder: Path, cell: dict, task, session_id: str, start_ns: int):
        req = task.request
        require(
            type(task) is MobileTask
            and req == request_for(cell)
            and req.task_id == cell["run_id"]
            and req.max_retries == 3
            and req.goal_xy == goal_history(cell["template"])[0][1],
            "foreign R41-A runtime",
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


def _finish(folder: Path, cell: dict, supervisor: _R41ASupervisor | None, *, selector):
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


def should_hard_stop(row: dict, ok: bool) -> tuple[bool, str]:
    """R41-A strict hard-stop gate: halt all new physical starts on protection OR fault."""
    if int(row.get("safety_stop", 0)) == 1 or int(row.get("collision", 0)) == 1:
        return True, "native_safety_protection"
    if int(row.get("integrity_fault", 0)) == 1:
        return True, "integrity_fault:" + str(row.get("errors", ""))
    if int(row.get("false_public", 0)) == 1:
        return True, "false_public_success"
    if not ok:
        return True, "isolated_worker_failed"
    return False, ""


def _last_settled_ms(ind: dict) -> int | str:
    windows = ind.get("windows") or []
    if not windows:
        return "NA"
    last_detach = ind.get("facts", {}).get("last_detach_ms")
    if last_detach is not None:
        after = [int(a) * 2 for a, _ in windows if int(a) * 2 >= int(last_detach)]
        if after:
            return after[-1]
    return int(windows[-1][0]) * 2


def summarize_cell(folder: Path, cell: dict, report: dict, cost_s: float) -> dict:
    p = report["physical"]
    out = report["outcome"]
    rec = load(folder / "record.json") if (folder / "record.json").exists() else {}
    causal = load(folder / "causal.json") if (folder / "causal.json").exists() else {}
    pol = rec.get("policy", {})
    shadow = rec.get("shadow", [])
    proposals = rec.get("proposals", [])

    # Wire & actuation counts
    cmds_proposed = sum(1 for x in proposals if x.get("packet") and int(x["packet"][0]) != 0)
    cmds_sent = sum(1 for x in proposals if x.get("state") == "sent")
    cmds_withdrawn = sum(1 for x in proposals if x.get("state") == "withdrawn")
    cmds_actuated = sum(
        1
        for c in causal.get("commands", [])
        if c.get("accepted") and c.get("first_drive_step") is not None
    )

    # Separated mechanism counts (fixing all R40 conflation errata)
    wg_triggers = sum(
        1 for x in shadow if x.get("kind") == "windup" and x.get("decision") != "KEEP"
    )
    cd_serial_upgrade = sum(
        1 for x in shadow if x.get("kind") == "coupled_dock" and x.get("mode") == "upgrade_h1"
    )
    cd_serial_admit = sum(
        1
        for x in shadow
        if x.get("kind") == "coupled_dock" and x.get("mode") == "admit_single_walk"
    )
    cd_eo_handoff = sum(
        1
        for x in shadow
        if x.get("kind") == "overlap_v2"
        and x.get("coupled") is True
        and x.get("result") == "HANDOFF"
    )
    mv_holds = sum(1 for x in shadow if x.get("kind") == "verify_guard" and x.get("hold"))
    eo_handoffs = sum(
        1 for x in shadow if x.get("kind") == "overlap_v2" and x.get("result") == "HANDOFF"
    )
    eo_waits = sum(1 for x in shadow if x.get("kind") == "overlap_v2" and x.get("result") == "WAIT")
    skip_open = sum(1 for x in shadow if x.get("kind") == "skip_open")
    pd_overrides = sum(1 for x in shadow if x.get("kind") == "grasp_verify" and x.get("held"))
    w_handoffs = sum(1 for x in shadow if x.get("kind") == "waypoint_handoff")
    t_wh_arm_admit = sum(1 for x in shadow if x.get("kind") == "wh_arm_admit")
    t_divergences = sum(1 for x in shadow if x.get("kind") == "t_divergence")
    t_divergences_gated = sum(
        1 for x in shadow if x.get("kind") == "t_divergence" and x.get("gates_ok") is True
    )
    s30_events = sum(1 for x in shadow if x.get("kind") == "stance")
    stance_fix_events = sum(1 for x in shadow if x.get("kind") == "r41a_stance")
    stance_fix_waits = sum(
        1 for x in shadow if x.get("kind") == "r41a_stance" and x.get("reason") == "wait"
    )
    stance_fix_recomputes = sum(
        1 for x in shadow if x.get("kind") == "r41a_stance" and x.get("reason") == "recompute"
    )
    stance_fix_rejects = sum(
        1
        for x in shadow
        if x.get("kind") == "r41a_stance" and x.get("reason") in ("reject", "repeat_blocked")
    )

    measured_exit42 = False
    delivered_exit42 = False
    ind_facts: dict = {}
    ind_exit: dict = {}
    ind: dict = {}
    if not report["integrity_fault"] and p.get("at42") is not None:
        from research.r37 import retreat

        ind = retreat.independent(
            folder, cell["template"], cell["origin_step"], report["exit_code"], p
        )
        g1_grade._write(folder / "independent.json", ind)
        ind_facts = ind.get("facts", {})
        ind_exit = ind.get("exit", {})
        measured_exit42 = bool(ind_exit.get("measured_exit42"))
        delivered_exit42 = bool(ind_exit.get("delivered_exit42"))

    min_wrist_a = _min_wrist_table_a_mm(folder, cell["origin_step"])
    max_xy = ind_facts.get("max_xy_mm", p.get("max_xy_mm"))
    final_xy = ind_facts.get("final_xy_mm")
    path_m = ind_facts.get("path_m", p.get("task_path_m"))
    tcp_path_m = ind_facts.get("tcp_path_m")
    at42_val = int(p["at42"]) if isinstance(p.get("at42"), bool) else "NA"
    cred_val = int(out["credible_claim"]) if isinstance(out.get("credible_claim"), bool) else "NA"
    final_phase = str(pol.get("final_phase", ""))
    done_tick = int(pol.get("done_tick", -1))
    internal_false_done = (
        int(final_phase == "DONE" and at42_val == 0) if isinstance(at42_val, int) else "NA"
    )
    first_settled_ms = (
        ind_facts.get("first_window_ms") if ind_facts.get("first_window_ms") is not None else "NA"
    )
    last_detach_ms = (
        ind_facts.get("last_detach_ms") if ind_facts.get("last_detach_ms") is not None else "NA"
    )
    last_settled_ms = _last_settled_ms(ind) if ind else "NA"
    measured_exit_ms = (
        ind_exit.get("exit_confirmed_ms") if ind_exit.get("exit_confirmed_ms") is not None else "NA"
    )
    credible_claim_ms = done_tick * 10 if (cred_val == 1 and done_tick >= 0) else "NA"
    caller_ack_ms = (
        round(float(out["elapsed_ms"]), 1) if out.get("elapsed_ms") is not None else "NA"
    )

    return dict(
        order=cell["order"],
        stage=cell["stage"],
        block_id=cell["block_id"],
        position=cell["position"],
        arm=cell["arm"],
        template=cell["template"],
        delay_ms=cell["delay_ms"],
        phase=cell["phase"],
        shift=cell["shift"],
        relative_rl_phase=cell["relative_rl_phase"],
        vision_seed=cell["vision_seed"],
        origin_step=cell["origin_step"],
        run_id=cell["run_id"],
        exit_code=report["exit_code"],
        integrity_fault=int(report["integrity_fault"]),
        safety_stop=int(bool(report["protected"])),
        collision=int(bool(p.get("collision"))),
        floor_drop=int(bool(p.get("floor_drop"))),
        at42=at42_val,
        measured_exit42=int(measured_exit42),
        delivered_exit42=int(delivered_exit42),
        credible_claim=cred_val,
        full_acceptance=int(out["full_acceptance"])
        if isinstance(out.get("full_acceptance"), bool)
        else "NA",
        internal_false_done=internal_false_done,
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
        final_phase=final_phase,
        abort_reason=str(pol.get("abort_reason", "")),
        done_tick=done_tick,
        first_settled_ms=first_settled_ms,
        last_detach_ms=last_detach_ms,
        last_settled_ms=last_settled_ms,
        measured_exit_ms=measured_exit_ms,
        credible_claim_ms=credible_claim_ms,
        caller_ack_ms=caller_ack_ms,
        max_xy_mm=round(float(max_xy), 3) if max_xy is not None else "NA",
        final_xy_mm=round(float(final_xy), 3) if final_xy is not None else "NA",
        min_wrist_a_mm=min_wrist_a if min_wrist_a is not None else "NA",
        path_m=round(float(path_m), 4) if path_m is not None else "NA",
        tcp_path_m=round(float(tcp_path_m), 4) if tcp_path_m is not None else "NA",
        wg_triggers=wg_triggers,
        cd_serial_upgrade=cd_serial_upgrade,
        cd_serial_admit=cd_serial_admit,
        cd_eo_handoff=cd_eo_handoff,
        mv_holds=mv_holds,
        eo_handoffs=eo_handoffs,
        eo_waits=eo_waits,
        skip_open=skip_open,
        pd_overrides=pd_overrides,
        w_handoffs=w_handoffs,
        t_wh_arm_admit=t_wh_arm_admit,
        t_divergences=t_divergences,
        t_divergences_gated=t_divergences_gated,
        s30_events=s30_events,
        stance_fix_events=stance_fix_events,
        stance_fix_waits=stance_fix_waits,
        stance_fix_recomputes=stance_fix_recomputes,
        stance_fix_rejects=stance_fix_rejects,
        cmds_proposed=cmds_proposed,
        cmds_sent=cmds_sent,
        cmds_withdrawn=cmds_withdrawn,
        cmds_actuated=cmds_actuated,
        cost_s=round(cost_s, 3),
        errors="; ".join(report["errors"]),
    )


def run_cell(
    fd: int, root: Path, cell: dict, assets_expected: dict, *, selector=policy.select
) -> tuple[dict, bool, str]:
    """Execute one cold-started Linux-namespace-isolated MuJoCo episode."""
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
                run = runtime.R41AExecution(cell, channel, key, folder, selector=selector)
                supervisor = _R41ASupervisor(folder, cell, run.task, run.s.session_id, start_ns)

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
    halt, halt_reason = should_hard_stop(row, bool(ok))
    return row, (not halt), halt_reason


def run_stage(stage: str, *, selector=policy.select) -> bool:
    check(stage in design.STAGES, f"unknown R41-A stage: {stage}")
    check(
        not design.stop_marker().exists(),
        f"R41-A global STOP active ({design.stop_marker()}); never clear STOP or start new cells",
    )
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage(stage)
    root = design.target(stage)
    check(not root.exists(), f"R41-A stage output already exists (never overwrite): {root}")

    rows_out: list[dict] = []
    stop_reason = ""
    with authority.exclusive() as fd:
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        save(root / "assigned.json", cells)
        save(
            root / "preflight.json",
            dict(
                stage=stage,
                campaign=design.CAMPAIGN,
                main_snapshot=design.MAIN_SNAPSHOT,
                parent_h=design.PARENT_H,
                launch_utc=design.LAUNCH_UTC,
                exec_git_sha=_git_head(),
                blocks_sha256=design.BLOCKS_SHA256,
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
                f"[R41A-{stage} {c['order']:03d}/{len(cells)}] {c['block_id']} {c['template']} "
                f"delay={c['delay_ms']}ms arm={c['arm']} ...",
                flush=True,
            )
            row, proceed, halt_reason = run_cell(fd, root, c, assets_expected, selector=selector)
            rows_out.append(row)
            print(
                f"  -> at42={row['at42']} exit42={row['delivered_exit42']} "
                f"full={row['full_acceptance']} stop={row['safety_stop']} "
                f"wrA={row['min_wrist_a_mm']} wg={row['wg_triggers']} "
                f"w={row['w_handoffs']} tdiv={row['t_divergences_gated']} "
                f"eo={row['eo_handoffs']}/{row['skip_open']} "
                f"cd={row['cd_serial_upgrade']}/{row['cd_serial_admit']}/{row['cd_eo_handoff']} "
                f"phase={row['final_phase']} ({row['cost_s']}s)",
                flush=True,
            )
            with (root / "ledger.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
                w.writeheader()
                w.writerows(rows_out)
            if not proceed:
                stop_reason = halt_reason
                ok_all = False
                save(
                    design.stop_marker(),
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
                        errors=row["errors"],
                        started_in_stage=len(rows_out),
                        unstarted_in_stage=len(cells) - len(rows_out),
                        utc=deadline.utc(time.time()),
                    ),
                )
                print(
                    f"  !! GLOBAL HARD STOP triggered on {stage} #{c['order']} "
                    f"({c['block_id']} {c['arm']}): {halt_reason}",
                    flush=True,
                )
                break

        save(
            root / "batch-summary.json",
            dict(
                stage=stage,
                complete=ok_all and len(rows_out) == len(cells),
                stopped=not ok_all,
                stop_reason=stop_reason,
                started=len(rows_out),
                planned=len(cells),
                utc=deadline.utc(time.time()),
                ledger_sha256=sha(root / "ledger.csv") if rows_out else None,
            ),
        )
    check(authority.assert_free(), "shared lock not released")
    return ok_all


if __name__ == "__main__":
    check(len(sys.argv) == 2, "usage: python -m research.r41a.runner <A|F|C>")
    if not run_stage(sys.argv[1]):
        raise SystemExit(1)
