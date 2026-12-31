"""R36 v2: seal the independent endpoint before looking at execution.

Trusted caller: the locked coordinator, never the policy. No launch, simulation,
transport or controller ownership here. All writes are create-only and local.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from research.r35b import b13_terminal as terminal
from research.r35b.b2.intake import digest, load, require, same
from rua.harness.mobile import MobileTask, TaskResult

from .. import aggregate as g0
from .. import blind
from ..allocation import allocations, goal_history
from ..anonymous import anonymous_score


def _sync(directory):
    fd = os.open(directory, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(path, value):
    terminal._put(path, terminal.encode(value))
    _sync(path.parent)


def _hash(value):
    return terminal.sha(terminal.encode(value))


def _sources(folder):
    result = {}
    for name in blind.FILES:
        try:
            result[name] = digest(folder / name)
        except (OSError, ValueError):
            result[name] = None
    return result


def _project(folder, dest):
    # Do not send other state-machine markers to the anonymous process.
    keys = ("step", "cycle", "event")
    with (dest / "markers.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, keys)
        writer.writeheader()
        for row in blind._csv(folder / "markers.csv", keys):
            if (
                row["step"] == "END"
                or row["event"] == "origin"
                or row["event"].startswith("SAFETY_STOP")
            ):
                writer.writerow(row)
    for name in ("states.bin", "events.csv"):
        # This is a private staging directory. G0 passes a fresh copy and only
        # accepted jaw/arm/protection fields to its isolated Python child.
        shutil.copyfile(folder / name, dest / name)


def _incidents(folder, sources, origin):
    """Positive-only fallback for torn/missing streams. Never infer safety here."""
    found = dict(safety_stop=None, collision=None, floor_drop=None)
    for name, prefix in (("markers.csv", "SAFETY_STOP"), ("events.csv", "safety_stop:")):
        if sources[name]:
            try:
                for row in blind._csv(folder / name, ("event",)):
                    if row["event"].startswith(prefix):
                        found["safety_stop"] = True
                        if row["event"].partition(":")[2] in ("self_collision", "table_collision"):
                            found["collision"] = True
            except (ValueError, OSError, csv.Error):
                pass
    if sources["states.bin"]:
        path = folder / "states.bin"
        data = np.fromfile(path, dtype="<f8", count=path.stat().st_size // 512 * 64)
        s = data.reshape(-1, 64)[origin:]
        s = s[(s[:, 0] == origin + np.arange(len(s))) & (abs(s[:, 1] - s[:, 0] * blind.DT) < 1e-8)]
        if np.any((s[:, 5:7] >= 1) & np.isfinite(s[:, 5:7])):
            found["collision"] = True
        if np.isin(s[:, 61], [2, 3, 6, 7]).any():
            found["floor_drop"] = True
        flags = np.isin(s[:, 4], np.arange(16)) & np.isin(s[:, 7], np.arange(8))
        if (
            np.any(flags & (s[:, 4] != 15) & (s[:, 7] < 8))
            or np.any(np.isfinite(s[:, 10]) & ((s[:, 10] <= 0.16) | (s[:, 10] >= 0.50)))
            or np.any(np.isfinite(s[:, 62:64]) & (s[:, 62:64] > [28, 100]))
        ):
            found["other_violation"] = True
    return found


def _check_safety(folder):
    # G0 verifies timestamps, all frame counts, masks and finiteness.
    # Also reject malformed count or magnitude fields instead of treating
    # negative values as evidence of no collisions, tilt or solver delays.
    s = np.fromfile(folder / "states.bin", dtype="<f8").reshape(-1, 64)
    require(
        (s[:, 5:7] >= 0).all()
        and (s[:, 5:7] == np.floor(s[:, 5:7])).all()
        and (s[:, 62:64] >= 0).all(),
        "invalid safety fields",
    )


def freeze_physical(folder, dest, goals, origin, *, exit_code=None):
    """Blind endpoint for historical and new evidence. dest must not exist."""
    folder = Path(folder)
    sources = _sources(folder)
    try:
        require(all(sources.values()), "missing physical stream")
        _check_safety(folder)
        with tempfile.TemporaryDirectory(prefix="physical-") as stage:
            _project(folder, Path(stage))
            end = min((folder / "states.bin").stat().st_size // 512, origin + blind.LIMIT)
            effective = [(t, g) for t, g in goals if origin + 5 * t < end]
            p = anonymous_score(Path(stage), effective)
        require(p["origin_step"] == origin, "wrong physical origin")
        used = [[t, g] for t, g in goals if origin + 5 * t < p["end_step"]]
        require(
            used
            and same(used, p["goal_history"])
            and same(used[-1], [p["goal_tick"], p["goal_xy"]]),
            "wrong effective goal",
        )
        require(
            all(type(p[k]) is bool for k in ("safe", "safety_stop", "clean_end", "full_window")),
            "missing safety",
        )
        complete = p["clean_end"] and p["full_window"]
        p.update(
            collision=True if p["collision_step"] is not None else False if complete else None,
            floor_drop=True if p["floor_step"] is not None else False if complete else None,
        )
        if not complete and not p["safety_stop"]:
            p["safety_stop"] = None
        if p["violation_step"] is not None:
            p.update(at42=False, safe=False, reason="violation")
        elif not complete or not p["safe"]:
            p.update(at42=None, safe=None)
    except Exception as e:
        p = dict(
            at42=None, safe=None, reason="physical_unavailable", error=f"{type(e).__name__}: {e}"
        )
        p.update(_incidents(folder, sources, origin))
        if any(
            p.get(k) is True for k in ("safety_stop", "collision", "floor_drop", "other_violation")
        ):
            p.update(at42=False, safe=False, reason="violation")
    if exit_code == 2:  # plant34's independent protection exit
        p.update(at42=False, safe=False, safety_stop=True, reason="safety_exit")
    if _sources(folder) != sources:
        p.update(reason="changed_physical_sources", error="concurrent change")
        if p["safe"] is not False:
            p.update(at42=None, safe=None)
    p.update(primary_credit=int(p["at42"] is True), sources=sources)
    _write(Path(dest), p)
    return p


def claim(physical, tick, commands, *, unresolved=False):
    """Timed assertion and chain quality. No evidence of public acceptance."""
    require(tick is None or type(tick) is int and 0 <= tick <= 4200, "late claim")
    window = blind.at_tick(physical, tick) if tick is not None and "windows" in physical else None
    stale = tick is not None and tick < physical.get("goal_tick", 0)
    timely = False if tick is None or stale else window
    require(type(unresolved) is bool and type(commands) is list, "execution evidence")
    ids = set()
    clean = bool(commands) and not unresolved
    for r in commands:
        cid = r["cid"]
        require(type(cid) is int and cid > 0 and cid not in ids, "duplicate or invalid command")
        ids.add(cid)
        for key in ("late", "busy", "missing_effect"):
            require(type(r[key]) is bool, "command status")
            clean = clean and not r[key]
    eligible = (
        clean
        and timely is True
        and physical["at42"] is True
        and physical["safe"] is True
        and all(physical.get(k) is False for k in ("safety_stop", "collision", "floor_drop"))
    )
    return dict(
        claim_window=window,
        credible_claim=timely,
        false_claim=None if timely is None else tick is not None and not timely,
        missing_claim_window=tick is not None and window is None,
        chain_clean=clean,
        eligible_for_acceptance=eligible,
    )


def assign(root, cells):
    """Precommit the fixed 160 rows. This does not grant permission to run."""
    root = Path(root).resolve()
    require(same(allocations(), cells), "changed or partial matrix")
    root.mkdir(parents=True, exist_ok=True)
    _write(root / "assigned.json", cells)
    return digest(root / "assigned.json")


def _matrix(root, cell):
    design = allocations()
    require(
        type(cell["order"]) is int
        and 1 <= cell["order"] <= len(design)
        and same(cell, design[cell["order"] - 1]),
        "unassigned cell",
    )
    sha = digest(root / "assigned.json")
    require(_hash(design) == sha, "foreign assignment")
    return sha


def _ticket(folder):
    return folder.parent / f"started-{folder.name}.json"


def begin(root, cell):
    """Burn the attempt before directory creation. Never retry an interruption."""
    root = Path(root).resolve()
    sha = _matrix(root, cell)
    folder = root / cell["run_id"]
    _write(
        _ticket(folder),
        dict(matrix=sha, run_id=folder.name, cell=_hash(cell), start_ns=time.monotonic_ns()),
    )
    folder.mkdir(mode=0o700)
    return folder


def _check(folder, cell):
    sha = _matrix(folder.parent, cell)
    ticket = load(_ticket(folder))
    require(
        folder.resolve() == folder
        and folder.name == ticket["run_id"] == cell["run_id"]
        and ticket["matrix"] == sha
        and ticket["cell"] == _hash(cell),
        "unbound start",
    )
    return ticket


def freeze(folder, cell, *, exit_code, summary):
    """Call after streams close, including exceptional exits with no record."""
    ticket = _check(folder, cell)
    p = freeze_physical(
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
    _write(
        folder / "termination.json",
        dict(
            ticket=_hash(ticket),
            exit_code=exit_code,
            summary=summary,
            physical=digest(folder / "physical.json"),
            sealed_ns=time.monotonic_ns(),
        ),
    )
    return p


@dataclass(frozen=True)
class Verified:
    """Output of the locked coordinator's independent replay, never agent input."""

    run_id: str
    session_id: str
    claim_tick: int | None
    commands: list[dict]
    unresolved: bool
    unauthorized: bool


class Supervisor:
    """Single-task capability enrolled before the first feedback or command."""

    def __init__(self, folder, cell, task, session_id):
        ticket = _check(folder, cell)
        req = task.request
        require(
            type(task) is MobileTask
            and req.task_id == cell["run_id"]
            and req.max_retries == 3
            and req.goal_xy == goal_history(cell["template"])[0][1],
            "foreign runtime",
        )
        require(
            type(session_id) is str and session_id and not (folder / "physical.json").exists(),
            "late binding",
        )
        self.task = task
        self.folder = folder
        self.binding = dict(
            task_id=req.task_id,
            run_id=req.task_id,
            session_id=session_id,
            assignment_sha256=_hash(cell),
            ticket=_hash(ticket),
        )
        task._enrol(self)
        _write(folder / "binding.json", self.binding)


def _verified(folder, cell, p, supervisor, verify):
    require(type(supervisor) is Supervisor and supervisor.folder == folder, "missing supervisor")
    bind = supervisor.binding
    require(
        same(bind, load(folder / "binding.json")) and bind["ticket"] == digest(_ticket(folder)),
        "runtime binding",
    )
    record = load(folder / "record.json")
    for key in ("task_id", "session_id", "assignment_sha256"):
        require(same(record["binding"][key], bind[key]), "cross-task execution record")
    task = supervisor.task
    online = task.query()
    require(
        task.running
        and task._bound
        and task._supervisor is supervisor
        and same(asdict(online), record["online"])
        and online.task_id == folder.name,
        "API mismatch",
    )
    v = verify(folder, deepcopy(cell), deepcopy(p))
    require(
        type(v) is Verified
        and v.run_id == folder.name
        and v.session_id == bind["session_id"]
        and type(v.unauthorized) is bool
        and type(v.unresolved) is bool,
        "unverified receipt identity",
    )
    require(same(online.claim_tick, v.claim_tick), "wrong claim")
    require(
        same(load(folder / "record.json"), record)
        and same(p, load(folder / "physical.json"))
        and _sources(folder) == p["sources"],
        "evidence changed during review",
    )
    return v, online


def _decision(online, p, out):
    if p["safety_stop"] is True or online.status == "safety":
        status, reason, effect = "safety", "protection", False
    elif out["unauthorized"] or p["at42"] is False:
        status, reason, effect = (
            "failed",
            "unauthorized" if out["unauthorized"] else p["reason"],
            False,
        )
    elif out["unresolved"] or p["at42"] is None or out["eligible_for_acceptance"] is None:
        status, reason, effect = "unknown", "incomplete_evidence", None
    elif out["eligible_for_acceptance"]:
        status, reason, effect = "verified", "delivery", True
    else:
        status, reason, effect = "failed", "inadmissible_claim_or_chain", False
    return terminal.resolve(
        online, TaskResult(online.task_id, status, reason, online.claim_tick, effect)
    )


def _receive(task):
    """Local public API call site, separated from the publisher."""
    return task.reconcile()


def _sidecars(folder):
    # Replay checks their meaning before commit. Detect later replacement.
    keys = (
        "receipts.sqlite",
        "gate_evidence.json",
        "decisions.csv",
        "feed.bin",
        "policy.bin",
        "ticks.bin",
        "disturbances.txt",
    )
    return {k: digest(folder / k) for k in keys if (folder / k).exists()}


def restart(folder, run_id, session_id):
    """Read only. No Runtime, owner credentials or previous in-memory report."""
    try:
        decision = terminal.read_terminal(folder, run_id, session_id)
        saved = load(folder / "settlement.json")
        header = load(folder / "terminal.intent")
        require(
            same(header["task"], asdict(decision))
            and saved["physical"] == digest(folder / "physical.json")
            and saved["execution"] == digest(folder / "record.json")
            and same(saved["sidecars"], _sidecars(folder))
            and load(_ticket(folder))["matrix"] == digest(folder.parent / "assigned.json")
            and saved["termination"] == digest(folder / "termination.json")
            and saved["binding"]["ticket"] == digest(_ticket(folder))
            and same(saved["binding"], load(folder / "binding.json"))
            and saved["assessment"] == digest(folder / "assessment.json")
            and same(load(folder / "physical.json")["sources"], _sources(folder)),
            "inconsistent settlement",
        )
        require(
            same(asdict(decision), {k: saved[k] for k in asdict(decision)}),
            "terminal not committed",
        )
        return decision
    except (ValueError, TypeError, KeyError, OSError):
        return TaskResult(run_id, "unknown", "archive_failure")


def _cold_query(folder, session_id):
    # The new interpreter receives no parent object, callback or journal handle.
    code = """
import json, os, sys
from pathlib import Path
from dataclasses import asdict
root, folder, session_id = map(str,sys.argv[1:])
sys.path[:0]=[root,str(Path(root)/"src")]
from research.r36b.g1.grade import restart
result=restart(Path(folder),Path(folder).name,session_id)
print(json.dumps(dict(result=asdict(result),pid=os.getpid()), allow_nan=False))
"""
    child = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            code,
            str(Path(__file__).resolve().parents[3]),
            str(folder),
            session_id,
        ],
        check=True,
        close_fds=True,
        timeout=90,
        stdout=subprocess.PIPE,
        env={"LANG": "C.UTF-8", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"},
    )
    record = json.loads(child.stdout)
    require(record["pid"] != os.getpid(), "recovery reused runtime")
    return record


def _settle(folder, supervisor, decision, out):
    task = supervisor.task
    bind = supervisor.binding
    value = asdict(decision)
    disk = dict(
        binding=bind,
        physical=digest(folder / "physical.json"),
        termination=digest(folder / "termination.json"),
        execution=digest(folder / "record.json"),
        sidecars=_sidecars(folder),
        assessment=digest(folder / "assessment.json"),
        **value,
    )
    terminal.archive(folder, disk, decision)
    _sync(folder)
    durable = restart(folder, folder.name, bind["session_id"])
    require(same(asdict(durable), value), "commit mismatch")
    out["committed"] = True
    public = task._publish(supervisor, decision)
    require(same(asdict(public), value) and same(asdict(task.query()), value), "publish mismatch")
    _write(
        folder / "published.json",
        dict(
            result=asdict(public), ns=time.monotonic_ns(), commit=digest(folder / "settlement.json")
        ),
    )
    out["published"] = True
    # Capture a fresh read independently, even if the caller later loses its response.
    recovered = _cold_query(folder, bind["session_id"])
    _write(folder / "recovered.json", dict(**recovered, ns=time.monotonic_ns()))
    require(same(recovered["result"], value), "recovery mismatch")
    out["restart_verified"] = True
    receipt = _receive(task)
    _write(
        folder / "caller.json",
        dict(
            result=asdict(receipt),
            ns=time.monotonic_ns(),
            publication=digest(folder / "published.json"),
        ),
    )
    require(same(asdict(receipt), value), "caller mismatch")
    out["caller_received"] = True
    return receipt


def reconcile(folder, run_id, session_id):
    """Verify the persisted caller receipt; recovered state alone is insufficient."""
    final = restart(folder, run_id, session_id)
    pub = load(folder / "published.json")
    ack = load(folder / "caller.json")
    recovered = load(folder / "recovered.json")
    require(
        pub["commit"] == digest(folder / "settlement.json")
        and ack["publication"] == digest(folder / "published.json")
        and pub["ns"] <= recovered["ns"] <= ack["ns"]
        and all(same(r["result"], asdict(final)) for r in (pub, ack, recovered)),
        "lost or mismatched receipt",
    )
    return final


def _empty():
    return dict.fromkeys(
        (
            "claim_window",
            "credible_claim",
            "false_claim",
            "chain_clean",
            "unresolved",
            "unauthorized",
            "eligible_for_acceptance",
            "committed",
            "published",
            "caller_received",
            "restart_verified",
            "full_acceptance",
            "false_public",
            "elapsed_ms",
        )
    )


def _row(folder, p, out, protected):
    at42 = p["at42"]
    if protected or out["unauthorized"] is True:
        at42 = False
    complete = p.get("full_window") is True and p.get("clean_end") is True
    return dict(
        run_id=folder.name,
        at42=at42,
        status="missing"
        if at42 is None
        else "failure"
        if not at42
        else "physical_only"
        if out["full_acceptance"] is None
        else "scored",
        safety_stop=True if protected else p["safety_stop"],
        collision=p["collision"],
        floor_drop=p["floor_drop"],
        task_path_m=p.get("task_path_m") if complete else None,
        recoveries=p.get("recoveries") if complete else None,
        elapsed_ms=out["elapsed_ms"],
        false_public=out["false_public"],
        unauthorized=out["unauthorized"],
    )


def finish(folder, cell, *, supervisor=None, verify=None):
    """Join once after freeze. Retain score even for failed record/ACK paths."""
    ticket = _check(folder, cell)
    _write(folder / "joining.json", dict(ticket=_hash(ticket), ns=time.monotonic_ns()))
    termination = load(folder / "termination.json")
    p = load(folder / "physical.json")
    require(
        termination["physical"] == _hash(p) and termination["ticket"] == _hash(ticket),
        "unbound physical result",
    )
    out = _empty()
    protected = p["safety_stop"] is True
    errors = []
    execution_missing = True
    code = termination["exit_code"]
    technical = type(code) is not int or code != 0
    if type(supervisor) is Supervisor and supervisor.folder == folder:
        protected |= supervisor.task.query().status == "safety"
    try:
        require(_sources(folder) == p["sources"], "changed streams")
        v, online = _verified(folder, cell, p, supervisor, verify)
        out.update(unresolved=v.unresolved, unauthorized=v.unauthorized)
        quality = claim(p, v.claim_tick, v.commands, unresolved=v.unresolved)
        out.update(quality)
        eof = online.status == "unknown" and online.reason == "eof_pending_evidence"
        technical |= not eof or any(r["late"] or r["missing_effect"] for r in v.commands)
        if protected or v.unauthorized or p["at42"] is False:
            out["eligible_for_acceptance"] = False
        elif technical or v.unresolved or p["at42"] is None or quality["credible_claim"] is None:
            out["eligible_for_acceptance"] = None
        execution_missing = False
        decision = _decision(online, p, out)
        _write(
            folder / "assessment.json",
            dict(replay=asdict(v), online=asdict(online), criteria=out, decision=asdict(decision)),
        )
        received = _settle(folder, supervisor, decision, out)
        final = reconcile(folder, folder.name, v.session_id)
        require(same(asdict(final), asdict(received)), "reloaded caller mismatch")
        if final.status != "unknown":
            out["full_acceptance"] = bool(final.verified and out["eligible_for_acceptance"] is True)
            if not final.verified:
                out["false_public"] = False
            elif out["eligible_for_acceptance"] is not None:
                out["false_public"] = not out["eligible_for_acceptance"]
        elapsed = load(folder / "caller.json")["ns"] - ticket["start_ns"]
        require(elapsed >= 0, "monotonic clock")
        out["elapsed_ms"] = elapsed / 1_000_000
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
    row = _row(folder, p, out, protected)
    changed = _sources(folder) != p["sources"]
    if changed:
        errors.append("physical streams changed after sealing")
        if row["at42"] is True:
            row.update(at42=None, status="missing")
        out.update(full_acceptance=None, false_public=None)
        row.update(false_public=None)
    _validate(row)
    result = dict(
        row=row,
        physical=p,
        outcome=out,
        execution_missing=execution_missing,
        physical_missing=p["at42"] is None or changed,
        settlement_missing=out["full_acceptance"] is None,
        exit_code=code,
        errors=errors,
        stop_review=bool(
            errors
            or technical
            or protected
            or p.get("error")
            or p["at42"] is None
            or p["safe"] is False
            or out["unauthorized"]
            or out["unresolved"]
            or out["false_public"] is not False
        ),
    )
    _write(folder / "grade.json", result)
    return result


def _validate(row):
    g0._validate(row)
    if row["at42"] is True:
        require(
            row["status"] in ("scored", "physical_only")
            and all(row[k] is False for k in ("collision", "safety_stop", "floor_drop"))
            and row["unauthorized"] is not True
            and (
                row["status"] == "physical_only"
                or (row["unauthorized"] is False and row["false_public"] is not None)
            ),
            "success without affirmative safety evidence",
        )
    if any(row[k] is True for k in ("collision", "safety_stop", "floor_drop", "unauthorized")):
        require(row["at42"] is False, "known violation must count as a failure")


def aggregate(rows):
    """Strict G1 ingress, followed by G0's paired fixed-ITT arithmetic."""
    for row in rows:
        _validate(row)
    return g0.aggregate(rows)
