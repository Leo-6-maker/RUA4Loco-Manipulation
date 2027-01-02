"""Read pinned public ledgers, reconcile with existing named archives; never write them."""

import csv
import hashlib
import io
import json
import subprocess
from collections import defaultdict
from pathlib import Path

from research.r46c.archives import (
    SCRIPT,
    digest,
    load,
    locate,
    pause_if_busy,
    require,
    table,
    verify,
)
from research.r46c.ledger import SOURCES, read_rows
from research.r46c.onset import step

BASE = "02989465608165540c2300e20eb7170c50039717"
REVIEW = "72af1b1998f362dbd5773bbc3473e468e387e318"
AGY = "4ca7c0fbf575f4e0c00643e37f5055ffa360e939"
M = "cf4ca675ecf7035bc3299b9c124c92d208061a54"
V = SOURCES["r44G2"][0]
PUB = Path(__file__).resolve().parents[2] / "reports" / "r46c"


def blob(rev, path):
    return subprocess.check_output(["git", "show", f"{rev}:{path}"])


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_base():
    for line in blob(BASE, "reports/r46c/SHA256SUMS").decode().splitlines():
        checksum, name = line.split("  ", 1)
        require(digest(PUB.parents[1] / name) == checksum, "frozen input " + name)


def choose(votes):
    buckets = defaultdict(list)
    for r in votes:
        if r["cohort"] != "r44G2" or r["s1"] == "outside":
            continue
        require(r["s1"] in ("soft_start", "unchanged"), "unknown")
        buckets[int(r["delay"]), int(r["relative"]), r["s1"]].append(
            (sha(("R46C6-v1|" + r["block"]).encode()), r["block"])
        )
    out = []
    for delay in (0, 40):
        for phase in range(4):
            for vote, n in [("soft_start", 2 if phase % 2 == 0 else 0), ("unchanged", 1)]:
                for _, block in sorted(buckets[delay, phase, vote])[:n]:
                    out.append(dict(source=block, xr_ms=delay, relative=phase, s1=vote))
    require(len(out) == len({r["source"] for r in out}) == 16, "missing source")
    return out


def panel():
    check_base()
    with (PUB / "votes.csv").open() as f:
        ids = choose(csv.DictReader(f))
    review = json.loads(blob(REVIEW, "reports/audit_r46/summary.json"))
    require(ids == review["draft_only_no_launch"], "draft mismatch")
    return ids


def identify(row, rev):
    return dict(
        source_sha=rev,
        stage=row["stage"],
        block=row["block_id"],
        arm=row["arm"],
        run_id=row["run_id"],
        attempt=1,
        order=int(row["order"]),
    )


def g2_rows(root, *, full=False):
    rows = {r["block_id"]: r for r in read_rows("r44G2") if r["arm"] == "V"}
    require(len(rows) == 144, "G2 V")
    index = table("r44G2")
    ids = list(rows) if full else [r["source"] for r in panel()]
    for key in ids:
        r = rows[key]
        d = locate(root, "r44G2", r)
        pause_if_busy()
        c, h = verify(d, "r44G2", r, index)
        yield identify(r, V), d, c, h, r


def m_rows(root):
    idx = json.loads(blob(M, "reports/r45/archive_index.json"))
    stage = idx["stages"]["M"]
    data = blob(M, "reports/r45/ledgers/M.csv")
    require(sha(data) == stage["ledger_sha256"] and stage["ok_all"], "wrong stage")
    ledger = list(csv.DictReader(io.StringIO(data.decode())))
    by_id = {x["run_id"]: x for x in stage["runs"]}
    require(len(ledger) == len(by_id) == len({r["run_id"] for r in ledger}) == 288, "M allocation")
    rows = [r for r in ledger if r["arm"] == "V"]
    require(len({r["block_id"] for r in rows}) == len(rows) == 96, "M V")
    for r in rows:
        rid = r["run_id"]
        rec = by_id[rid]
        require(len(rid) == 24 and all(ch in "0123456789abcdef" for ch in rid), "source id")
        d = root / "r45-agy-v1-M" / rid
        pause_if_busy()
        hashes = load(d / "hashes.json")
        for file in (
            "inputs.json",
            "binding.json",
            "states.bin",
            "events.csv",
            "markers.csv",
            "feed.bin",
            "record.json",
            "ticks.bin",
            "disturbances.txt",
            "gate_evidence.json",
            "policy.bin",
            "physical.json",
            "decisions.csv",
            "targets.csv",
            "termination.json",
        ):
            require(hashes[file] == digest(d / file), "local:" + file)
        for file in ("physical", "grade"):
            require(digest(d / (file + ".json")) == rec[file + "_json_sha256"], "public:" + file)
        b = load(d / "binding.json")
        inp = load(d / "inputs.json")
        c = inp["cell"]
        for k in (
            "order",
            "arm",
            "block_id",
            "run_id",
            "template",
            "delay_ms",
            "relative_rl_phase",
            "vision_seed",
        ):
            require(str(rec[k]) == r[k], "M index:" + k)
        for k in (
            "order",
            "stage",
            "arm",
            "block_id",
            "run_id",
            "position",
            "template",
            "delay_ms",
            "relative_rl_phase",
            "vision_seed",
            "origin_step",
            "phase",
            "shift",
            "xr_added_ms",
        ):
            require(str(c[k]) == r[k], "M allocation:" + k)
        version = idx["version_chain"]
        require(
            b["task_id"] == b["run_id"] == rid and b["ticket"] == rec["ticket_sha256"], "M binding"
        )
        require(
            inp["execution_sha"] == r["exec_git_sha"] == version["execution_sha"]
            and inp["head_sha"] == r["head_sha"] == version["receipt_commit_sha"]
            and inp["receipt_sha256"] == r["receipt_sha256"] == version["receipt_sha256"],
            "M execution",
        )
        require(
            inp["actual_testbed"] == idx["frozen_assets_sha256"]["plant"]
            and c["script_sha256"] == hashes["disturbances.txt"] == SCRIPT,
            "M plant/SL",
        )
        require(
            c["origin_step"] == step(2300 + c["shift"])
            and (c["phase"] - 2300 - c["shift"]) % 4 == c["relative_rl_phase"],
            "M clock",
        )
        yield identify(r, M), d, c, digest(d / "hashes.json"), r
