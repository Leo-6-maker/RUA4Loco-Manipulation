"""Read-only dual adjudication of 12 B4.3 originals and the G3 XR F2 original.

The sealed legacy collector recorded a synchronous API return. An offline
query in a fresh interpreter proves present recoverability only. Neither
manufactures the separate G1 caller, publication or restart receipts.
"""

import argparse
import csv
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from research.r35b import b13_evidence, judge
from research.r35b.async31 import judge as b4
from research.r35b.b2 import audit as g3
from research.r35b.b2.intake import GOAL, ORIGIN, digest, load, require, same

from .. import allocation, evidence
from ..history import B4, F2, G3
from ..replay import journal
from . import controls, grade
from .contact import contact_audit

CODES = {
    B4: "2c52ee9cc497a9d0621127186257e615303c8f1a",
    G3: "30a1d361a78316cd8d42584099dde242271fa202",
}
# Identical caller and read-back paths at both execution revisions.
LEGACY = {
    "driver13.py": "18185a64bc0178fb91cb2e9a12d5f2b5e42dbfccaa09dd6f76d5301b3264543d",
    "b13_terminal.py": "c39893d4e08c0aa29caad4378ec039c71e1f38bbc4529192972cebe9ddc3974b",
    "b13_evidence.py": "ace32efe1a35ac725cc5864458b25bd98a761f89aa21be3aabd25e740db5ea8d",
    "settle.py": "f64dc526587dc3bf6e0e16a7caec9d7df4197aadc3d2d663cc16a7c3bbcac72c",
    "judge.py": "3829bed5f124bdf5555a54621b3caff5a40d69e5a81c2045b1d4b478e1876758",
    "b2/audit.py": "8b3786e72e3cca7f9f008960a393c718e39cd39ee59fa2f15ca2b68179d80e4e",
    "async31/judge.py": "d4049a4e218f42214a66a7dc625853bfb77ebae135337c92f2f1820781bd328b",
}


def _restart(folder, session):
    # No runtime, owner state or loaded evidence in the child.
    code = """
import json,sys
from dataclasses import asdict
from pathlib import Path
from research.r35b.b13_terminal import read_terminal
folder=Path(sys.argv[1])
print(json.dumps(asdict(read_terminal(folder,folder.name,sys.argv[2]))))
"""
    out = subprocess.run(
        [sys.executable, "-B", "-c", code, str(folder), session],
        check=True,
        cwd=allocation.ROOT,
        capture_output=True,
        timeout=30,
    )
    return json.loads(out.stdout)


def _sealed(root, batch, name):
    manifest = root / "matrix_seal.json"
    ledger = root / "runs.json"
    require(
        digest(manifest) == batch and digest(ledger) == load(manifest)["runs.json"], "wrong batch"
    )
    [(i, row)] = [(i, r) for i, r in enumerate(load(ledger)) if r["run_id"] == name]
    path = root / f"checked-{i:02}.json"
    folder = root / name
    require(
        digest(path) == load(manifest)[path.name] and digest(folder / "hashes.json") == row["seal"],
        "unsealed archive",
    )
    b13_evidence.verify_seal(folder)
    return row, path


def _legacy(folder, batch, checked):
    """Recompute each legacy endpoint, including the distinct G3 recovery check."""
    cell = load(folder / "inputs.json")
    require(
        cell["sha"] == CODES[batch]
        and not cell["dirty"]
        and cell["transport"] == "xr"
        and cell["family"] == ("F1" if batch == B4 else "F2"),
        "wrong legacy inputs",
    )
    raw = judge.score(folder, GOAL)
    data = load(folder / "result.json")
    s, final = b13_evidence.verify_public(folder, data, raw, cell)
    journal(s, final["runtime"]["gates"])
    states = judge._rows(folder, "states.bin", judge.STATE)
    if batch == B4:
        events = judge._read_csv(folder, "events.csv", judge.EVENTS)
        apps, events, _ = b4._command_events(raw, events, data["extra"])
        gates, commands = b4._commands(
            s, data["ledger"], apps, events, final["runtime"]["policy"]["rollbacks"]
        )
        require(same(gates, final["runtime"]["gates"]), "legacy gate mismatch")
        result = b4._metrics(
            s, data, states, raw, gates, commands, validated=not b4._pending_or_fault(data, raw)
        )
        fields = ["physical_window_42", "credible_on_time_claim", "full_acceptance"]
    else:
        result = g3.classify("F2", states, raw, data["agent"])
        fields = ["at42", "claim_window", "accepted"]
    require(
        not checked["red_lines"]
        and checked["run_id"] == s.task_id
        and all(same(result[k], checked[k]) for k in [*fields, "claim_tick"]),
        "legacy score differs from sealed check",
    )
    return cell, s, data, final, [result[k] for k in fields]


def _join(physical, quality, task, recovered):
    """The old denominator can be tested. New chain-only fields stay unknown."""
    require(same(task, recovered), "restart disagreement")
    published = task["status"] == "verified"
    eligible = quality["eligible_for_acceptance"]
    return dict(
        physical=physical["at42"],
        credible=quality["credible_claim"],
        false_claim=quality["false_claim"],
        eligible=eligible,
        legacy_committed=True,
        legacy_api_return=task["status"],
        legacy_api_false_verified=published and not eligible,
        fresh_readback=recovered["status"],
        compatible_full=bool(eligible and published),
        # No separately sealed R36 API timestamp or receipt in these originals.
        g1_published=None,
        g1_caller_received=None,
        g1_restart_verified=None,
        g1_false_public=None,
        g1_full_acceptance=None,
        g1_receipt_time_ns=None,
    )


def _one(root, batch, name, dest):
    folder = root / name
    row, checked_path = _sealed(root, batch, name)
    require(row["cold_start"] is True and row["returncode"] == 0, "legacy exit")
    # The join starts only once the answer has been saved and read back.
    p = grade.freeze_physical(folder, dest, [(0, GOAL)], ORIGIN, exit_code=row["returncode"])
    require(same(p, load(dest)) and p["at42"] is not None, "blind verdict absent")
    checked = load(checked_path)
    require(checked["seal_sha256" if batch == B4 else "seal"] == row["seal"], "cross-task check")
    cell, s, data, final, old = _legacy(folder, batch, checked)
    require(
        not set(load(folder / "hashes.json")) & {"published.json", "caller.json", "recovered.json"},
        "unexpected independent receipt: review separately",
    )
    command = evidence.command_chain(folder, s, ORIGIN, phase=0)
    control = controls.audit(folder, phase=0, origin=ORIGIN)
    require(
        control["status"] == "verified" and control["fields_verified"] is True,
        "control not verified",
    )
    for cmd, drive in zip(command, control["first_drive"], strict=True):
        require(
            (cmd["cid"], cmd["event"], cmd["level"], cmd["apply_step"])
            == (
                drive["id"],
                drive["event"],
                drive["level"],
                drive["first_drive_step"] or drive["proxy_step"],
            ),
            "drive disagreement",
        )
    task = data["task"]
    require(
        same(task, {k: final[k] for k in task}) and not data["errors"] and task["task_id"] == name,
        "caller mismatch",
    )
    quality = grade.claim(p, task["claim_tick"], command, unresolved=bool(s.revocation))
    recovered = _restart(folder, s.session_id)
    new = _join(p, quality, task, recovered)
    fields = ["physical", "credible", "compatible_full"]
    diff = next(
        (
            dict(field=k, old=x, new=new[k])
            for k, x in zip(fields, old, strict=True)
            if x is not new[k]
        ),
        None,
    )
    contact = contact_audit(
        folder,
        p,
        dict(
            template=cell["family"],
            origin_step=ORIGIN,
            disturbances=allocation._templates()[cell["family"]],
            script_sha256=cell["dist"],
        ),
    )
    ids = [x["cid"] for x in command if x["busy"]]
    levels = Counter(x["level"] for x in command)
    summary = dict(
        run_id=name,
        scheduler=cell["scheduler"],
        claim_tick=task["claim_tick"],
        old_physical=old[0],
        old_credible=old[1],
        old_full=old[2],
        **new,
        busy_ids="|".join(map(str, ids)),
        command_count=len(command),
        drive=levels["drive"],
        inferred=levels["inferred"],
        rejected=levels["rejected"],
        withdrawn=len(s.withdrawn),
        feed=len(s.rows),
        selected=len(s.decisions),
        passive_repad=sum(r["pad"]["return_step"] is not None for r in contact["releases"]),
    )
    require(_sealed(root, batch, name) == (row, checked_path), "archive changed")
    return dict(
        summary=summary,
        first_difference=diff,
        execution=cell["sha"],
        seal=row["seal"],
        old_check_sha256=digest(checked_path),
        physical_sha256=digest(dest),
        terminal=task,
        query=recovered,
        physical=p,
        contact=contact,
        quality=quality,
    )


def recount(b4_root, g3_root):
    for path, expected in LEGACY.items():
        require(
            digest(allocation.ROOT / "research/r35b" / path) == expected,
            "legacy source differs: " + path,
        )
    names = [(b4_root, B4, f"b4_{i:02}") for i in range(1, 13)] + [(g3_root, G3, F2)]
    with TemporaryDirectory(prefix="r36-history-") as tmp:
        trials = [
            _one(root, batch, name, Path(tmp) / f"{i}.json")
            for i, (root, batch, name) in enumerate(names)
        ]
    return dict(
        historical_only=True,
        r36_starts=0,
        matrices=dict(b43=B4, g3=G3),
        legacy_sources=LEGACY,
        trials=trials,
    )


def write_table(audit, output):
    rows = [r["summary"] for r in audit["trials"]]
    w = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    for row in rows:
        w.writerow({k: "NA" if v is None else v for k, v in row.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("b4", type=Path)
    parser.add_argument("g3", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    audit = recount(args.b4.resolve(), args.g3.resolve())
    if args.csv:
        with args.csv.open("x", newline="") as out:
            write_table(audit, out)
    print(json.dumps(audit, sort_keys=True, allow_nan=False, indent=2))
