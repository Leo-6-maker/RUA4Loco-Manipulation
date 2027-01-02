"""Pinned archive joins. Read only completed, named historical campaigns."""

import csv
import hashlib
import io
import json
import os
import subprocess
import time
from pathlib import Path

from .ledger import SOURCES, outcome, read_rows
from .onset import step

COHORTS = {"r42bX": "r42b", "r42bC": "r42b", "r43C": "r43", "r43M": "r43", "r44G2": "r44"}
SCRIPT = "d48e12d416d1bf9cb46648e3255879fa1ed9673532f06ba34b6cc2c8ab1577cb"
R42_EXEC = "69b5f212ca07e0c7535fe132fcd1531cf53a8ef8"


def require(ok, what):
    if not ok:
        raise ValueError(what)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def save(path, rows):
    with path.open("x", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(
            f, list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n"
        )
        out.writeheader()
        out.writerows(rows)


def table(name):
    if name == "r42bC":
        return {}
    path = f"reports/{COHORTS[name]}/raw_archive_index.csv"
    data = subprocess.check_output(["git", "show", f"{SOURCES[name][0]}:{path}"])
    rows = [
        r
        for r in csv.DictReader(io.StringIO(data.decode()))
        if r["stage"] == name[len(COHORTS[name]) :]
    ]
    idx = {r["run_id"]: r for r in rows}
    require(
        len(idx) == len(rows) and set(idx) == {r["run_id"] for r in read_rows(name)},
        "index cardinality",
    )
    return idx


def strata_first(rows):
    selected = {}
    for r in sorted(rows, key=lambda r: int(r["order"])):
        selected.setdefault((r["delay_ms"], r["relative_rl_phase"]), r)
    require(set(selected) == {(d, str(p)) for d in ("0", "40") for p in range(4)}, "strata")
    return list(selected.values())


def locate(root, name, row):
    campaign = COHORTS[name]
    stage = name[len(campaign) :]
    rid = row["run_id"]
    require(
        row["stage"] == stage and len(rid) == 24 and all(c in "0123456789abcdef" for c in rid), "id"
    )
    return root / f"{campaign}-agy-v1-{stage}" / rid


def verify(folder, name, r, index):
    """Fail closed on identity, clock, script or digest errors. Return only a digest for publication."""
    require(outcome(r) != "NA", "preplant")
    idx = index[r["run_id"]] if index else {}
    hashes = load(folder / "hashes.json")
    files = (
        "binding.json",
        "inputs.json",
        "disturbances.txt",
        "events.csv",
        "feed.bin",
        "record.json",
        "states.bin",
        "ticks.bin",
        "decisions.csv",
        "gate_evidence.json",
        "physical.json",
        "policy.bin",
    )
    for f in files:
        require(digest(folder / f) == hashes[f], "seal:" + f)
        key = f.replace(".", "_") + "_sha256"
        if key in idx:
            require(idx[key] == hashes[f], "index:" + f)
    local = load(folder / "inputs.json")
    cell = local["cell"]
    b = load(folder / "binding.json")
    require(b["task_id"] == b["run_id"] == r["run_id"] == folder.name, "task")
    if idx:
        require(
            all(r[k] == idx[k] for k in ("stage", "order", "block_id", "arm", "run_id")),
            "allocation",
        )
    if name == "r44G2":
        require(
            local["execution_sha"] == r["exec_git_sha"] == idx["exec_git_sha"]
            and b["ticket"] == idx["ticket_sha256"]
            and local["receipt_sha256"] == r["receipt_sha256"],
            "execution",
        )
    else:
        require(
            local["git_sha"]
            == idx.get(
                "exec_git_sha",
                "961986879ffddca1eedb8da20e021292f8410989" if name == "r42bX" else R42_EXEC,
            ),
            "execution",
        )
    for k in (
        "stage",
        "order",
        "arm",
        "run_id",
        "block_id",
        "template",
        "phase",
        "shift",
        "vision_seed",
        "relative_rl_phase",
        "delay_ms",
        "origin_step",
        "position",
    ):
        require(str(cell[k]) == r[k], "cell:" + k)
    require(
        step(2300 + cell["shift"]) == cell["origin_step"]
        and (cell["phase"] - 2300 - cell["shift"]) % 4 == cell["relative_rl_phase"],
        "clock",
    )
    require(
        hashes["disturbances.txt"] == cell["script_sha256"]
        and (name == "r42bX" or cell["script_sha256"] == SCRIPT)
        and (folder / "disturbances.txt").read_text().splitlines() == cell["disturbances"],
        "SL script",
    )
    return cell, digest(folder / "hashes.json")


def pause_if_busy():
    # Allow for this one serial reader. Do not modify process or machine settings.
    while os.getloadavg()[0] > max(1.50, 0.8 * (os.cpu_count() or 1)):
        time.sleep(20)


def cases(root: Path, selection):
    for name in SOURCES if selection == "all" else ["r44G2"]:
        rows = read_rows(name)
        idx = table(name)
        if selection != "all":
            rows = [r for r in rows if r["arm"] == "V"]
        if selection == "eight":
            rows = strata_first(rows)
        for r in rows:
            key = dict(
                cohort=name,
                order=r["order"],
                block=r["block_id"],
                arm=r["arm"],
                delay=r["delay_ms"],
                relative=r["relative_rl_phase"],
                phase=r["phase"],
                shift=r["shift"],
                outcome=outcome(r),
            )
            yield key, locate(root, name, r), r, idx
