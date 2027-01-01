"""Recount the published SL cohorts separately. Only read pinned Git blobs or files."""

import argparse
import csv
import hashlib
import io
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

R43 = "dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0"
SOURCES = {
    "r42bC": (
        "1cf4e8577f15adf132212be45ece0cf4a323d055",
        "reports/r42b/ledgers/C.csv",
        "d4bd87224d6e87969db624754cbfaa8641c72187352dc4a55c2a76ebb4551d36",
        64,
        {"B", "V"},
    ),
    "r43C": (
        R43,
        "reports/r43/ledgers/C.csv",
        "d76f816b3e84afb20d3ad2c9b4ede717fdc999d76bbbec71e17c031e974597f1",
        64,
        {"B", "R2"},
    ),
    "r43M": (
        R43,
        "reports/r43/ledgers/M.csv",
        "0fc0ff56d3b25d8ae0334057e7d4d0aed3401dfede1101fad59b7ac4b9cf8e20",
        32,
        {"V", "R2"},
    ),
    "r44G2": (
        "3dfd2ff71423ec03203de43df089755569ca2c13",
        "reports/r44/ledgers/G2.csv",
        "88227bc952be2d4c12c6afcefb5d412c1270a50698f489e60d95a135c5997515",
        144,
        {"B", "V", "R2"},
    ),
}
OUTCOMES = ("midgap", "other_no_settle", "settled_then_failed", "delivered_no_J", "J", "NA")


def read_rows(name, folder=None):
    revision, path, sha, _, _ = SOURCES[name]
    if folder is None:
        data = subprocess.check_output(["git", "show", f"{revision}:{path}"])
    else:
        data = (folder / f"{name}.csv").read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"wrong input bytes for {name}")
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


def outcome(row):
    """Keep unknowns and distinguish the midgap abort label from other floor drops."""
    if row["integrity_fault"] == "1" or row["at42"] == "NA":
        return "NA"
    for field in ("at42", "measured_exit42", "full_acceptance", "J", "floor_drop"):
        if row[field] not in ("0", "1"):
            raise ValueError(field)
    joint = all(row[k] == "1" for k in ("at42", "measured_exit42", "full_acceptance"))
    if joint != (row["J"] == "1"):
        raise ValueError("inconsistent J")
    if row["at42"] == "1":
        return "J" if joint else "delivered_no_J"
    if row["abort_reason"] == "unrecoverable_midgap_floor_drop":
        if row["floor_drop"] != "1" or row["first_settled_ms"] != "NA":
            raise ValueError("conflicting midgap label")
        return "midgap"
    if row["first_settled_ms"] == "NA":
        return "other_no_settle"
    if not 0 <= int(row["first_settled_ms"]) <= 42000:
        raise ValueError("settle time")
    return "settled_then_failed"


def summarize(rows, blocks, arms):
    groups = defaultdict(dict)
    ids = set()
    for row in rows:
        group = groups[row["block_id"]]
        run_id = row["run_id"]
        if not run_id or run_id in ids or row["arm"] in group or row["template"] != "SL":
            raise ValueError("duplicate or wrong allocation")
        ids.add(run_id)
        group[row["arm"]] = row
    if len(groups) != blocks:
        raise ValueError("missing block")
    totals = defaultdict(Counter)
    by_arm = defaultdict(Counter)
    strata = defaultdict(Counter)
    for group in groups.values():
        if group.keys() != arms:
            raise ValueError("wrong arm set")
        shared = ("delay_ms", "phase", "shift", "relative_rl_phase", "vision_seed", "origin_step")
        if len({tuple(r[k] for k in shared) for r in group.values()}) != 1:
            raise ValueError("unmatched block")
        delay, phase, shift, rel, _, origin = (int(next(iter(group.values()))[k]) for k in shared)
        if delay not in (0, 40) or phase not in range(4) or shift % 2:
            raise ValueError("schedule domain")
        if (phase - 2300 - shift) % 4 != rel or origin != (2300 + shift) * 5 // 2:
            raise ValueError("clock mismatch")
        parity = "odd" if rel % 2 else "even"
        labels = {arm: outcome(row) for arm, row in group.items()}
        for arm, label in labels.items():
            by_arm[f"{arm}_{parity}"][label] += 1
            strata[f"{arm}_{delay}ms_phase{rel}"][label] += 1
        counts = totals[parity]
        counts["assigned"] += 1
        counts["unresolved"] += "NA" in labels.values()
        if "NA" not in labels.values():
            counts["complete"] += 1
            counts["any_midgap"] += "midgap" in labels.values()
    return {
        "cells": len(ids),
        "blocks": dict(totals),
        "outcomes": {k: [v[x] for x in OUTCOMES] for k, v in by_arm.items()},
        "by_delay_phase": {k: [v[x] for x in OUTCOMES] for k, v in strata.items()},
    }


def recount(folder=None):
    cohorts = {}
    for name, (_, _, _, n, arms) in SOURCES.items():
        cohorts[name] = summarize(read_rows(name, folder), n, arms)
    return {"outcome_order": OUTCOMES, "cohorts": cohorts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, help="optional exact copies named r42bC.csv etc.")
    print(json.dumps(recount(parser.parse_args().inputs), indent=2, sort_keys=True))
