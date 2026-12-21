"""Verify historical ledgers without touching archived runs."""

import csv
import json
from pathlib import Path

from audit_e003_r2 import check

from rua.evaluation.r1 import ROOT
from rua.studio.native import digest


def verify():
    checks = check()
    for stage in ("R2", "S1"):
        base = ROOT / "outputs" / ("E003-" + stage)
        with (ROOT / f"reports/E003_{stage}.csv").open() as f:
            rows = list(csv.DictReader(f))
        assert {r["run"] for r in rows} == {p.name for p in (base / "runs").iterdir()}
        for r in rows:
            d = base / "runs" / r["run"]
            named = {d / k: v for k, v in json.loads((d / "hashes.json").read_text()).items()}
            named[d / "manifest.json"] = r["manifest"]
            named[d / "hashes.json"] = r["hashes"]
            if r["ui_log"]:
                named[base / "windows" / (d.name + ".json")] = r["ui_log"]
            for p, h in named.items():
                key = str(p.relative_to(ROOT))
                checks[key] = checks.get(key, True) and digest(p) == h
    return checks


if __name__ == "__main__":
    import sys

    checks = verify()
    bad = [k for k, v in checks.items() if not v]
    print(len(checks), len(bad), bad[:3])
    if bad:
        raise SystemExit(1)
    paths = [
        p
        for base in ("E003", "E003-R1", "E003-R2", "E003-S1")
        for p in (ROOT / "outputs" / base).rglob("*")
        if p.is_file()
    ]
    snap = {str(p.relative_to(ROOT)): digest(p) for p in paths}
    out = Path(sys.argv[1])
    if out.exists():
        if json.loads(out.read_text()) != snap:
            raise SystemExit("Historical files changed")
    else:
        with out.open("x") as f:
            json.dump(snap, f, sort_keys=True)
    print("frozen files", len(snap))
