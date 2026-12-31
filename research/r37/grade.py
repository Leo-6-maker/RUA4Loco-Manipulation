"""R37 only. Stage ticket, blind freeze, and public settlement.

The ticket and assignment use the R37 design. Supervision and settlement
are the H g1.grade implementation, with the same typed cold-read protocol.
Provisional H1 claims are not successful public task results.
"""

import time
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from research.r35b import b13_terminal as terminal
from research.r35b.b2.intake import digest, load, require, same
from research.r36b.allocation import goal_history
from research.r36b.g1.grade import (
    Verified,
    _decision,
    _empty,
    _hash,
    _row,
    _settle,
    _sources,
    _ticket,
    _validate,
    _write,
    claim,
    freeze_physical,
    reconcile,
)
from research.r36b.g1.grade import _sync as _sync
from rua.harness.mobile import MobileTask

from .design import matrix, request_for


def assign(root, stage):
    """Exactly one fixed table in an exclusive R37 root."""
    root = Path(root)
    require(root.resolve() == root, "aliased batch root")
    cells = matrix(stage)
    root.mkdir(mode=0o700, exist_ok=False)
    _write(root / "assigned.json", cells)
    return digest(root / "assigned.json")


def _matrix(root, cell):
    design = matrix(cell["stage"])
    require(
        type(cell["order"]) is int
        and 1 <= cell["order"] <= len(design)
        and same(cell, design[cell["order"] - 1]),
        "unassigned cell",
    )
    sha = digest(root / "assigned.json")
    require(_hash(design) == sha, "foreign assignment")
    return sha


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


class Supervisor:
    """Single-task capability enrolled before the first feedback or command."""

    def __init__(self, folder, cell, task, session_id):
        ticket = _check(folder, cell)
        req = task.request
        require(
            type(task) is MobileTask
            and req == request_for(cell)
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
