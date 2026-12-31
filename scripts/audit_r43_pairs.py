"""Read-only R43 ledger cross-check. Run from any checkout with a path to R43."""

import csv
import json
import sys
from hashlib import sha256
from math import comb
from pathlib import Path

LOCK = "494ac548af8f7b77d915ff972bfd9fcd086047e59fe883b5e8f65a45f65a507a"
CONTROL = {"S": "V", "M": "V", "C": "B", "X": "B"}


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def outcomes(row):
    bits = {"0": 0, "1": 1, "NA": None, "": None, "None": None}
    a, e, f = (bits[row[k]] for k in ("at42", "measured_exit42", "full_acceptance"))
    joint = None if None in (a, e, f) else a * e * f
    if bits[row["J"]] != joint:
        raise ValueError(f"Invalid J in {row['block_id']} {row['arm']}")
    return {"at42": a, "exit": e, "accepted": f, "J": joint}


def stats(pairs):
    """Each pair contains (control, R). Missing sides range independently over 0 and 1."""
    known = [(b, r) for b, r in pairs if b is not None and r is not None]
    wins = known.count((0, 1))
    losses = known.count((1, 0))
    n = wins + losses
    tail = sum(comb(n, k) for k in range(min(wins, losses) + 1))
    lo = sum((r or 0) - (1 if b is None else b) for b, r in pairs)
    hi = sum((1 if r is None else r) - (b or 0) for b, r in pairs)
    return {
        "planned": len(pairs),
        "known_pairs": len(known),
        "control": sum(b for b, _ in known),
        "R": sum(r for _, r in known),
        "wins": wins,
        "ties": len(known) - n,
        "losses": losses,
        "p_exact_known": min(1.0, 2 * tail / 2**n) if known else None,
        "net_bounds_all": [lo, hi],
    }


def audit(stage, blocks, rows):
    expected = {}
    for idx, block in enumerate(blocks):
        for pos in (1, 2):
            arm = block[f"arm_{pos}"]
            expected[block["block_id"], arm] = (block, pos, 2 * idx + pos)
    observed = {}
    ids = set()
    for row in rows:
        key = row["block_id"], row["arm"]
        block, pos, order = expected[key]
        fields = ("template", "phase", "shift", "relative_rl_phase", "vision_seed")
        if (
            key in observed
            or not row["run_id"]
            or row["run_id"] in ids
            or row["stage"] != stage
            or int(row["position"]) != pos
            or int(row["order"]) != order
            or row["delay_ms"] != block["xr_added_ms"]
            or any(row[f] != block[f] for f in fields)
        ):
            raise ValueError(f"Duplicate or misallocated row {key}")
        ids.add(row["run_id"])
        observed[key] = outcomes(row)

    def group(subset):
        return {
            metric: stats(
                [
                    (
                        observed.get((b["block_id"], CONTROL[stage]), {}).get(metric),
                        observed.get((b["block_id"], "R"), {}).get(metric),
                    )
                    for b in subset
                ]
            )
            for metric in ("at42", "exit", "accepted", "J")
        }

    result = {"control": CONTROL[stage], "rows": len(rows), "all": group(blocks)}
    for field in ("xr_added_ms", "template"):
        for value in sorted({b[field] for b in blocks}):
            result[f"{field}={value}"] = group([b for b in blocks if b[field] == value])
    return result


def recount(root):
    allocation = root / "research/r43/blocks.csv"
    if sha256(allocation.read_bytes()).hexdigest() != LOCK:
        raise ValueError("R43 allocation differs from the approved snapshot")
    blocks = read_rows(allocation)
    summary = {}
    for stage in CONTROL:
        path = root / f"reports/r43/ledgers/{stage}.csv"
        rows = read_rows(path) if path.is_file() else []
        summary[stage] = audit(stage, [b for b in blocks if b["stage"] == stage], rows)
    return summary


if __name__ == "__main__":
    print(json.dumps(recount(Path(sys.argv[1])), indent=2, sort_keys=True))
