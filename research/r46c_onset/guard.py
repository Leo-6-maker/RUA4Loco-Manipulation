"""Independent read of the first Station A branch and nose margin in all completed archives."""

import argparse
import csv
import math
from pathlib import Path

from research.r46c.archives import digest, load, pause_if_busy, require, save
from research.r46c.onset import read_at

from .history import FEED, selection

# Frozen formula, research/r42b/docking_guard.py:36-76.
LIMIT = 1000 * (0.390 - math.hypot(0.293, 0.060) - 0.047 - 0.001)
THRESHOLD = 20.0


def branch(d, r):
    with (d / "decisions.csv").open() as f:
        transition = next(v for v in csv.DictReader(f) if v["phase"] in ("WALK_EXEC", "PRE_GRASP"))
    t = int(transition["tick"])
    with (d / "feed.bin").open("rb") as f:
        first = read_at(f, FEED, 0)
        row = read_at(f, FEED, t)
        require(
            row[0] == t
            and row[5] == 1
            and first[0] == 0
            and not row[29]
            and row[-1] <= int(transition["decision_ns"]),
            "branch",
        )
    with (d / "events.csv").open() as f:
        before = []
        for e in csv.DictReader(f):
            if e["event"] == "submit":
                break
            before.append(e)
    turns = [e for e in before if e["event"] == "walk"]
    cancels = [e for e in before if e["event"] == "cancel"]
    margin = LIMIT - 1000 * row[15]
    reason = None
    if r["arm"] == "V" and r["cohort"] in ("r44G2", "r45M"):
        # Other arms are checked by observable phase and event records alone.
        rec = load(d / "record.json")
        saved = next(q for q in rec["proposals"] if q["tick"] == t)
        require(saved["phase"] == transition["phase"], "phase")
        reason = saved["proposal"]["reason"]
        require(reason in ("R42B_NOSE_BACKOFF_OPEN_A", "OPEN_GRIP->PRE_GRASP"), "reason")
        require(rec["vision"][t]["visible_ns"] <= int(transition["decision_ns"]), "visibility")
    return dict(
        tick=t,
        feed0_x_mm=first[15] * 1000,
        feed0_margin=LIMIT - first[15] * 1000,
        x_mm=row[15] * 1000,
        nose_lower_mm=margin,
        below=int(margin < THRESHOLD),
        first_phase=transition["phase"],
        reason=reason,
        early_walks=len(turns),
        cancels=len(cancels),
        first_walk_ms=10 * int(turns[0]["tick"]) if turns else None,
        cancel_ms=10 * int(cancels[0]["tick"]) if cancels else None,
    )


def scan(root):
    for k, d, _ in selection(root):
        if not k["seal"]:
            continue
        pause_if_busy()
        require(digest(d / "hashes.json") == k["seal"], "seal")
        yield {
            field: k[field]
            for field in ("cohort", "order", "block", "arm", "run_id", "phase", "relative", "shift")
        } | branch(d, k)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    save(args.out, list(scan(args.root)))
