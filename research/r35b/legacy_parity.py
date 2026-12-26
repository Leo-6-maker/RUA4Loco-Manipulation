"""Use old raw cells to test the new comparator. Never grants G3 credit."""

import json
import sys
from itertools import combinations
from pathlib import Path

from . import judge
from .b1_timing import BASE, pins, require
from .b2 import audit, parity
from .b2.intake import GOAL, digest, load, preflight, same


def legacy(root):
    preflight()
    pinned = pins()
    rows = []
    pairs = []
    for case in ("F1", "F2", "F8"):
        dirs = []
        for route in ("reference", "direct", "xr"):
            name = f"sync_{case}_{route}"
            folder = root / name
            dirs.append(folder)
            pin = pinned[name]
            require(digest(folder / "hashes.json") == pin["seal_sha256"], "foreign seal")
            for file in (*parity.BINARY, *parity.HEADER, "result.json"):
                require(digest(folder / file) == pin[file], "foreign input")
            states = judge._rows(folder, "states.bin", judge.STATE)
            physical = judge.score(folder, GOAL)
            data = load(folder / "result.json")
            require(data["run_id"] == name and same(data["score"], physical), "physical drift")
            # G2 has no pre-enrolled B1 random session. Check internal
            # consistency only. Do not synthesize binding or gate receipts.
            session = data["ledger"][0].get("session")
            clocks = audit.command_evidence(folder, data, physical, route, session, states)
            outcome = audit.classify(case, states, physical, data["agent"])
            rows.append(dict(run_id=name, commands=len(clocks), outcome=outcome))
        for a, b in combinations(dirs, 2):
            result = parity.compare(a, b)
            pairs.append(dict(left=a.name, right=b.name, **result))
    return dict(source=BASE, scope="G2 diagnostic only", g3_cells=0, runs=rows, pairs=pairs)


if __name__ == "__main__":
    report = legacy(Path(sys.argv[1]))
    print(json.dumps(report, indent=2, allow_nan=False))
    if not all(p["equal"] for p in report["pairs"]):
        raise SystemExit(1)
