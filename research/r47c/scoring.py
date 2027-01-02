"""R47 offline endpoints. No execution, policy inputs or receipt authority."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from research.r36b import blind
from research.r36b.allocation import goal_history
from research.r36b.g1 import grade
from research.r37 import retreat
from research.r37.records import check, digest, save
from research.r38 import tail
from rua.agents.mobile_tools import Assignment, Settlement
from rua.harness.mobile import TaskResult


def attempt_binding(assignment: Assignment) -> str:
    """Compute on the trusted host. Never expose the assignment to the blind readers."""
    return digest({"contract": "R47/attempt-v1", **asdict(assignment)})


def _tri(value):
    return value is None or type(value) is bool


def _both(a, b):
    if a is False or b is False:
        return False
    return True if a is True and b is True else None


def _seal(dest: Path, result: dict) -> str:
    save(dest, result)  # R37 create-exclusive, fsync file and directory.
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def seal_synthetic(
    dest: Path, assignment: Assignment, *, at42: bool | None, measured_exit42: bool | None
) -> str:
    """Mock endpoints only. No trajectory, physics grade, acceptance or ticket."""
    check(_tri(at42) and _tri(measured_exit42), "expected tri-state endpoints")
    return _seal(
        dest,
        dict(
            schema="R47/mock-v1",
            evidence_kind="synthetic",
            binding=attempt_binding(assignment),
            at42=at42,
            measured_exit42=measured_exit42,
            delivered_exit42=_both(at42, measured_exit42),
        ),
    )


def _read(dest, sha, binding, evidence_kind, schema):
    check(not dest.is_symlink() and dest.is_file(), "missing score")
    raw = dest.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == sha, "changed score")
    score = json.loads(raw)
    check(
        isinstance(score, dict)
        and score["schema"] == schema
        and score["evidence_kind"] == evidence_kind
        and score["binding"] == binding
        and _tri(score["at42"])
        and _tri(score["measured_exit42"])
        and _both(score["at42"], score["measured_exit42"]) is score["delivered_exit42"],
        "foreign or invalid score",
    )
    return score


@dataclass(frozen=True)
class AttemptReceipt:
    """Issued at the trusted source. A detached TaskResult has lost its attempt."""

    assignment: Assignment
    result: TaskResult


def settle_synthetic(
    dest: Path,
    sha: str,
    assignment: Assignment,
    bound: AttemptReceipt | None = None,
    *,
    full_acceptance: bool | None,
    integrity_fault: bool = False,
) -> Settlement:
    """Synthetic host only. Keep missing, stale or contradictory evidence incomplete."""
    request = assignment.request
    try:
        score = _read(dest, sha, attempt_binding(assignment), "synthetic", "R47/mock-v1")
        check(type(bound) is AttemptReceipt and bound.assignment is assignment, "foreign receipt")
        receipt = bound.result
        check(
            type(receipt) is TaskResult
            and receipt.task_id == request.task_id
            and integrity_fault is False
            and _tri(full_acceptance),
            "missing or foreign receipt",
        )
        if receipt.status == "verified":
            earliest = 1060 + 20 if request.goal_xy == (0.425, 1.18) else 20
            check(
                receipt.verified
                and receipt.reason == "delivery"
                and type(receipt.claim_tick) is int
                and earliest <= receipt.claim_tick <= 4200
                and score["at42"] is True
                and full_acceptance is True,
                "inconsistent claim",
            )
        else:
            check(
                receipt.status in {"failed", "cancelled", "unknown", "refused", "safety"}
                and receipt.effect_verified is not True
                and full_acceptance is not True,
                "inconsistent receipt",
            )
        return Settlement(
            assignment, receipt, score["at42"], score["measured_exit42"], full_acceptance, False
        )
    except (OSError, ValueError, KeyError, TypeError):
        missing = TaskResult(request.task_id, "unknown", "eof_pending_evidence")
        return Settlement(assignment, missing, None, None, None, True)


def _project(folder, isolated):
    """Only the physical columns needed for R37, no task IDs, labels or command IDs."""
    shutil.copyfile(folder / "states.bin", isolated / "states.bin")
    columns = {
        "markers.csv": ("event", "step", "cycle"),
        "events.csv": ("event", "step", "tick", "sim_time", "grip", "dz", "dur", "id"),
    }
    for name, keys in columns.items():
        with (isolated / name).open("x", newline="") as stream:
            out = csv.DictWriter(stream, keys)
            out.writeheader()
            ended = False
            for row in blind._csv(folder / name, keys):
                event = row["event"]
                if name == "markers.csv":
                    # Check EOF before dropping all non-physical markers.
                    check(not ended, "marker after END")
                    ended = row["step"] == "END"
                    if (
                        row["step"] != "END"
                        and event not in {"origin", "HOLD"}
                        and not event.startswith("SAFETY_STOP")
                    ):
                        continue
                elif not event.startswith("safety_stop:"):
                    if event not in {"grip", "walk", "submit", "release", "cancel"}:
                        continue
                    row["id"] = ""  # ID zero is only checked for a guard event.
                out.writerow(row)


def _end(isolated, origin):
    """Extended R38 tail. A recording ending on the budget edge alone is insufficient."""
    marks = list(blind._csv(isolated / "markers.csv", ("step", "cycle", "event")))
    holds = [int(m["step"]) for m in marks if m["event"] == "HOLD"]
    ev = list(blind._csv(isolated / "events.csv", ("step", "event")))
    releases = [int(e["step"]) for e in ev if e["event"] == "release"]
    check(len(holds) <= 1 and holds == releases, "hold_mismatch")
    final = tail.end(origin, holds[0] if holds else None)
    check(
        marks[-1]["step"] == "END"
        and int(marks[-1]["cycle"]) == (final * 2 + 4) // 5
        and (isolated / "states.bin").stat().st_size == final * 512,
        "invalid_eof",
    )
    if holds:
        x = retreat.measure.states(isolated)[holds[0] :]
        check(
            ev[-1]["event"] == "release"
            and len(x) > 0
            and (x[:, 2] == 3).all()
            and (x[:, 3] == x[0, 3]).all(),
            "hold_authority",
        )


def seal_raw(
    folder: Path,
    dest: Path,
    *,
    template: str,
    origin_step: int,
    exit_code: int | None,
    evidence_kind: str,
    binding: str,
    sources: dict,
) -> str:
    """Trusted collector supplies the pre-bound digest, actual exit and original hashes.

    Read only the three streams. Persist even unknown results, before identity,
    assignment labels, execution records or public receipts can be joined.
    """
    check(evidence_kind in {"synthetic", "historical", "R47-D", "R47-P"}, "evidence kind")
    check(
        isinstance(binding, str) and len(binding) == 64 and len(bytes.fromhex(binding)) == 32,
        "binding",
    )
    observed = grade._sources(folder)
    result = dict(
        schema="R47/raw-v1",
        evidence_kind=evidence_kind,
        binding=binding,
        sources=observed,
        origin_step=origin_step,
        exit_code=exit_code,
        integrity_fault=True,
        at42=None,
        measured_exit42=None,
        stable_delivery_ms=None,
        safety_stop=True if type(exit_code) is int and exit_code == 2 else None,
        collision=None,
        floor_drop=None,
    )
    phase = "input"
    try:
        check(
            type(origin_step) is int and 5650 <= origin_step <= 5850 and origin_step % 5 == 0,
            "origin",
        )
        goals = goal_history(template)
        result["goals"] = goals
        phase = "sources"
        check(set(observed) == set(blind.FILES) and observed == sources, "source hash")
        with TemporaryDirectory(prefix="r47-") as temp:
            outer = Path(temp)
            phase = "primary"
            p = grade.freeze_physical(
                folder, outer / "physical.json", goals, origin_step, exit_code=exit_code
            )
            # Do not propagate exception text with source paths across the blind boundary.
            result["primary"] = {k: v for k, v in p.items() if k != "error"}
            for key in ("safety_stop", "collision", "floor_drop"):
                if p.get(key) is True:
                    result[key] = True
            check(
                not p.get("error") and all(observed.values()) and observed == p["sources"],
                "primary",
            )
            phase = "termination"
            check(type(exit_code) is int and exit_code in (0, 2) and p["clean_end"], "exit")
            check((exit_code == 2) == bool(p["stops"]), "guard")
            isolated = outer / "anonymous"
            isolated.mkdir()
            phase = "projection"
            _project(folder, isolated)
            if exit_code == 0:
                phase = "terminal_coverage"
                _end(isolated, origin_step)
            # The second implementation receives only the physical goal family.
            target = {1.18: "F4", 1.12: "SL", 0.9: "F1"}[goals[0][1][1]]
            phase = "independent"
            review = retreat.independent(isolated, target, origin_step, exit_code, p)
            phase = "final_sources"
            check(grade._sources(folder) == observed, "concurrent change")
            facts = review["facts"]
            stable = None
            if facts["at42"] is True:
                lo, hi = review["windows"][-1]
                check(lo <= blind.LIMIT < hi, "final window")
                stable = 2 * lo
            result.update(
                **review,
                at42=facts["at42"],
                measured_exit42=review["exit"]["measured_exit42"],
                stable_delivery_ms=stable,
                safety_stop=facts["safety_stop"],
                collision=facts["collision"],
                floor_drop=facts["floor_drop"],
                integrity_fault=False,
                reason=p["reason"],
            )
    except Exception as exc:
        result.update(reason=phase, error=type(exc).__name__)
        if (
            result["safety_stop"] is True
            or result["collision"] is True
            or result["floor_drop"] is True
        ):
            result.update(at42=False, measured_exit42=False)
    result["delivered_exit42"] = _both(result["at42"], result["measured_exit42"])
    return _seal(dest, result)


def read_raw(dest: Path, sha: str, *, binding: str, sources: dict, evidence_kind: str) -> dict:
    """Join after sealing. Caller retains the trusted digest, assignment and source index."""
    score = _read(dest, sha, binding, evidence_kind, "R47/raw-v1")
    check(score["sources"] == sources, "foreign source index")
    return score
