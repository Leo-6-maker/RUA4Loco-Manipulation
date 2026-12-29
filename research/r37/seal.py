"""Host-side collection. Persist outcomes, including every partial attempt."""

import os
import time
from contextlib import suppress

from research.r36_joint.closeout import checked_refusal
from research.r36b import evidence

from . import grade, island, retreat
from .deadline import utc
from .design import bind_physics, matrix
from .records import check, data, digest, save, sha


def files(folder, *, sync=False):
    out = {}
    for p in sorted(folder.rglob("*")):
        check(not p.is_symlink(), "linked evidence")
        if p.is_dir():
            continue
        check(p.is_file() and p.stat().st_nlink == 1, "nonunique file")
        if sync:
            with p.open("rb") as f:
                os.fsync(f.fileno())
        out[p.relative_to(folder).as_posix()] = sha(p)
    if sync:
        for p in sorted(folder.rglob("*"), reverse=True):
            if p.is_dir():
                grade._sync(p)
        grade._sync(folder)
    return out


def cross_read(folder, cell, report):
    """Raw direct slices and withdrawal geometry before permitting a successor."""
    p = data(folder / "physical.json")
    bind_physics(cell, folder, p)
    check(
        report["physical"] == p and p["sources"] == grade._sources(folder),
        "wrong or altered verdict",
    )
    review = retreat.independent(
        folder, cell["template"], cell["origin_step"], report["exit_code"], p
    )
    if not report["execution_missing"]:
        record = data(folder / "record.json")
        tick = record["online"]["claim_tick"]
        ranges = review["windows"]
        end = review["facts"]["observed"]
        # Check every candidate claim including the exact 4200 boundary.
        if tick is None or tick * 5 > end:
            window = None
        else:
            violation = review["facts"]["violation_step"]
            window = any(a <= tick * 5 < b for a, b in ranges) and (
                violation is None or violation >= tick * 5
            )
        active = max(t for t, _ in retreat.measure.goals(cell["template"]) if t < end)
        credible = False if tick is None or tick * 5 < active else window
        out = report["outcome"]
        check(
            out["claim_window"] is window and out["credible_claim"] is credible,
            "contradictory declaration",
        )
        review["claim"] = dict(tick=tick, window=window, credible=credible)
    return review


def certify(folder, cell, report, review):
    """A real accepted result needs all layers. Busy and honest nonperformance are allowed."""
    p = report["physical"]
    check(
        review["facts"]["at42"] is p["at42"]
        and report["exit_code"] == 0
        and not report["errors"]
        and not report["execution_missing"]
        and not p.get("error")
        and p["clean_end"] is True
        and p["violation_step"] is None
        and not any(
            p.get(k) for k in ("safety_stop", "collision", "floor_drop", "other_violation")
        ),
        "unsafe or incomplete physical result",
    )
    record = data(folder / "record.json")
    o = report["outcome"]
    check(
        all(o[k] is True for k in ("committed", "published", "restart_verified", "caller_received"))
        and o["unauthorized"] is False
        and o["unresolved"] is False
        and record["online"]["effect_verified"] is None
        and record["terminal"]["kind"] == "eof",
        "unsettled or stopped",
    )
    final = grade.reconcile(folder, folder.name, record["binding"]["session_id"])
    check(
        final.task_id == cell["run_id"] and report["row"]["at42"] is p["at42"], "different terminal"
    )
    if report["stop_review"]:
        check(checked_refusal(folder, report) and not final.verified, "unreviewable termination")
        return "bounded_refusal"
    check(
        type(p["at42"]) is bool
        and p["full_window"] is True
        and p["safe"] is True
        and o["false_public"] is False
        and final.verified is o["full_acceptance"]
        and final.verified is o["eligible_for_acceptance"]
        and (
            not final.verified
            or p["at42"] is True
            and o["credible_claim"] is True
            and o["chain_clean"] is True
        ),
        "false success or missing safety",
    )
    return "normal"


def checked(root, cell):
    return root / f"checked-{cell['order']:03}.json"


def validate_row(root, cell, record, *, full=True):
    folder = root / cell["run_id"]
    check(
        folder.name == record["run_id"]
        and cell["order"] == record["order"]
        and record["cell"] == digest(cell)
        and grade._check(folder, cell)["start_ns"] == record["start_ns"],
        "changed attempt",
    )
    if full:
        check(record["files"] == files(folder), "changed archive")
    check(record == data(checked(root, cell)), "changed row")
    if record["proceed"]:
        check(
            record["status"] in ("normal", "bounded_refusal")
            and record["worker_ok"]
            and record["errors"] == []
            and record["cost_s"] > 0,
            "invalid successor",
        )
        review = data(folder / "independent.json")
        report = data(folder / "grade.json")
        check(record["status"] == certify(folder, cell, report, review), "settlement conflict")
        evidence.sealed(folder, record["files"]["hashes.json"])
        check(
            data(folder / "inputs.json")["cell"] == cell
            and data(folder / "dispatch.json")["inputs"] == sha(folder / "inputs.json")
            and data(folder / "start.json")["run_id"] == folder.name,
            "different episode",
        )
    return record


def collect(root, cell, ok):
    folder = root / cell["run_id"]
    ticket = grade._check(folder, cell)
    errors = []
    status = "stopped"
    try:
        if not (folder / "physical.json").exists():
            grade.freeze(folder, cell, exit_code=None, summary=dict(error="interruption"))
            ok = False
        if not (folder / "joining.json").exists() and (folder / "termination.json").exists():
            grade.finish(folder, cell)
            ok = False
        report = data(folder / "grade.json")
        grade._validate(report["row"])
        read = cross_read(folder, cell, report)
        save(folder / "independent.json", read)
        if ok:
            status = certify(folder, cell, report, read)
        else:
            errors.extend(report["errors"])
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}"[:240])
    if errors:
        status = "stopped"
    values = files(folder, sync=True)
    end = time.monotonic_ns()
    record = dict(
        run_id=folder.name,
        cell=digest(cell),
        order=cell["order"],
        worker_ok=ok,
        start_ns=ticket["start_ns"],
        end_ns=end,
        cost_s=(end - ticket["start_ns"]) / 1e9,
        utc=utc(time.time()),
        errors=errors,
        files=values,
        status=status,
        proceed=status != "stopped",
    )
    save(checked(root, cell), record)
    return validate_row(root, cell, record)


def _archive(stage):
    if stage.startswith("39"):
        from research.r39 import design as r39

        return r39
    if stage.startswith("38"):
        from research.r38 import design

        return design
    return island


def verify_batch(stage, *, require_full=True):
    root = _archive(stage).target(stage)
    manifest = data(root / "batch-seal.json")
    check(sha(_archive(stage).spent(stage)) == manifest["spent"], "foreign batch")
    content = files(root)
    content.pop("batch-seal.json")
    check(manifest["files"] == content, "batch digest mismatch")
    cells = matrix(stage)
    check(
        data(root / "assigned.json") == cells and manifest["assigned"] == len(cells),
        "batch assignment",
    )
    entries = data(root / "rows.json")
    check(len(entries) == manifest["collected"] <= len(cells), "row count")
    for c, r in zip(cells, entries, strict=False):
        validate_row(root, c, r, full=False)
    if require_full:
        check(
            len(entries) == len(cells)
            and all(x["proceed"] for x in entries)
            and manifest["complete"]
            and {p.name for p in root.iterdir() if p.is_dir()} == {c["run_id"] for c in cells}
            and len(list(root.glob("started-*.json"))) == len(cells)
            and len(list(root.glob("checked-*.json"))) == len(cells),
            "incomplete experiment",
        )
    return entries


def close(stage, entries, *, complete):
    root = _archive(stage).target(stage)
    save(root / "rows.json", entries)
    save(
        root / "batch-seal.json",
        dict(
            stage=stage,
            spent=sha(_archive(stage).spent(stage)),
            assigned=len(matrix(stage)),
            collected=len(entries),
            complete=complete,
            utc=utc(time.time()),
            files=files(root, sync=True),
        ),
    )
    verify_batch(stage, require_full=complete)


def interrupted(stage):
    """Best-effort preservation only, after a watchdog loss. Never dispatch."""
    root = _archive(stage).target(stage)
    if not (root / "batch-seal.json").exists():
        rows = []
        for c in matrix(stage):
            d = root / c["run_id"]
            if not d.is_dir():
                break
            if checked(root, c).is_file():
                rows.append(data(checked(root, c)))
            else:
                with suppress(Exception):
                    rows.append(collect(root, c, False))
                break
        if not (root / "rows.json").exists():
            close(stage, rows, complete=False)
        else:
            save(root / "interrupted-seal.json", dict(files=files(root, sync=True)))
