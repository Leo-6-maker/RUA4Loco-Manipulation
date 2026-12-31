"""Read-only inspection. This revision cannot authorize or initiate a plant run."""

import argparse
import json
import struct
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "research.r35b.b2"

from .audit import audit
from .intake import (
    MATRIX,
    ROUTES,
    allocation,
    digest,
    inspect_bundle,
    load,
    preflight,
    require,
)
from .parity import compare

INVALID = (ValueError, KeyError, TypeError, IndexError, OverflowError, OSError, struct.error)


def grouped(cells, results):
    scopes = {"all": cells, "public": [r for r in cells if r["transport"] != "reference"]}
    for route in ROUTES:
        scopes[route] = [r for r in cells if r["transport"] == route]
    for category in ("delivery", "floor_refusal", "time_refusal"):
        scopes[category] = [r for r in cells if r["condition"] == category]
    return {
        scope: dict(
            allocated=len(rows),
            passed=sum(results.get(c["run_id"], {}).get("accepted") is True for c in rows),
        )
        for scope, rows in scopes.items()
    }


def chronology(index):
    require(
        isinstance(index, list)
        and [r["run_id"] for r in index] == [c["run_id"] for c in allocation()["cells"]],
        "wrong, missing or reordered run",
    )
    prior = -1
    for r in index:
        require(
            type(r["start_ns"]) is int
            and type(r["end_ns"]) is int
            and prior < r["start_ns"] < r["end_ns"]
            and r["cold_start"] is True,
            "invalid serial order",
        )
        prior = r["end_ns"]


def inspect_runs(root, review, reference):
    plan = allocation()
    ordered = load(root / "runs.json")
    chronology(ordered)
    cells, pairs = plan["cells"], plan["pairs"]
    results = {}
    comparisons = []
    sessions = set()
    for cell, record in zip(cells, ordered, strict=True):
        run = cell["run_id"]
        try:
            require(record["seal"] == digest(root / run / "hashes.json"), "unbound run")
            result = audit(root / run, cell, review, reference)
            require(result["session"] not in sessions, "reused session")
            sessions.add(result["session"])
            results[run] = result
        except INVALID as exc:
            results[run] = {
                "accepted": False,
                "failure": str(exc) if type(exc) is ValueError else type(exc).__name__,
            }
    # Raw parity and assignment outcome are independent, even if one failed.
    for left, right in pairs:
        try:
            result = compare(root / left, root / right)
        except INVALID as exc:
            result = {"equal": False, "failure": type(exc).__name__}
        comparisons.append(dict(left=left, right=right, **result))
    failures = [k for k, v in results.items() if not v["accepted"]]
    unequal = [[r["left"], r["right"]] for r in comparisons if not r["equal"]]
    return dict(
        counts=grouped(cells, results),
        runs=results,
        comparisons=comparisons,
        failed_runs=failures,
        failed_pairs=unequal,
        diagnostic_checks_passed=not failures and not unequal,
    )


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--runs", type=Path)
    parser.add_argument(
        "--launch", action="store_true", help="Always denied in the preparation tree"
    )
    args = parser.parse_args()
    status = dict(
        stage="B2",
        launch_allowed=False,
        approved=False,
        physics_started=0,
        blocked_by=[
            "A1/B1 review",
            "approved v2 map and file pins",
            "joint integration SHA",
            "explicit G3 decision",
        ],
    )
    try:
        require(not args.launch, "no launch path in B2")
        preflight()
        plan = allocation()
        status.update(
            matrix_sha256=digest(MATRIX),
            pairs=len(plan["pairs"]),
            counts=grouped(plan["cells"], {}),
            preflight="CPU_OK",
        )
        if args.bundle or args.review or args.runs:
            require(args.bundle and args.review, "need both v2 directory and B map")
            review = load(args.review)
            reference = inspect_bundle(args.bundle, review)
            status.update(bundle="diagnostic_only", map_sha256=digest(args.review))
            if args.runs:
                status.update(inspect_runs(args.runs, review, reference))
    except INVALID as exc:
        status.update(error=str(exc) if type(exc) is ValueError else type(exc).__name__)
    print(json.dumps(status, allow_nan=False, ensure_ascii=False, indent=2))
    return 1 if "error" in status or not status.get("diagnostic_checks_passed", True) else 0


if __name__ == "__main__":
    raise SystemExit(cli())
