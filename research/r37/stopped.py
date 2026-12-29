"""Read-only extension to export the *stopped* V prefix, including its alarm.

The launch and primary graders are unchanged. Bind every input to the V
receipt, STOP and final incomplete seal before reading the short prefix.
"""

import argparse
from pathlib import Path

from . import island, seal, transitions
from .design import STATE
from .records import REPORT, check, csvfile, data, rows, sha

FINAL = "a9bfdf603d2a677f06d9f2c1daea7e0b52bc41907a94346feb9c4537dad9278a"
HALT = "6eddd15fa7536783f66349e84b2c0fb523294225756f1a531a2bb1c7ee6e3a0b"


def prefix(report):
    stage = "V"
    root = island.target(stage)
    meta = data(report / "stage.json")
    check(
        not meta["complete"]
        and meta["stop"] == sha(STATE / "STOP") == HALT
        and meta["batch"] == sha(root / "batch-seal.json") == FINAL,
        "not the original V halt",
    )
    verified = seal.verify_batch(stage, require_full=False)
    check(
        len(verified) == meta["started"] == meta["halt"]["order"] == 17
        and all(r["proceed"] for r in verified[:-1])
        and not verified[-1]["proceed"]
        and not verified[-1]["errors"]
        and meta["closed"] == 16,
        "unexpected stop",
    )
    cells = data(root / "assigned.json")
    check(
        {c["run_id"] for c in cells[: len(verified)]}
        == {d.name for d in root.iterdir() if d.is_dir()},
        "unindexed folder",
    )
    return root, cells[: len(verified)]


def export(report, out):
    root, cells = prefix(report)
    samples = []
    for c in cells:
        folder = root / c["run_id"]
        samples.extend(transitions.records(folder, c))
        # In this specific sealed prefix there was never an actual override.
        # There can be alternative choices on single-policy read-only prefixes.
        rec = data(folder / "record.json")
        check(
            all(x["action"] == "KEEP" for x in rec["choices"]),
            "actual intervention needs a fork comparison",
        )
        check(
            sum(1 for x in rows(report / "choices.csv") if int(x["order"]) == c["order"])
            == len(rec["choices"]),
            "missing proposal",
        )
    pairs = rows(report / "first_differences.csv")
    check(
        len(pairs) == 72
        and sum(row["measured_pair"] == "1" for row in pairs) == 12
        and all(row["first_rule_ms"] == "NA" for row in pairs),
        "earlier unobserved choice",
    )
    csvfile(out / "forks.csv", [], columns=["block_id", "comparison", "tick"])
    csvfile(out / "transitions.csv", samples)
    print("Closed prefix", len(cells), "observed transitions", len(samples), "active forks", 0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--report", type=Path, default=REPORT / "V")
    opts = ap.parse_args()
    export(opts.report, opts.out)
