"""Compare the supplied pilot with a separate run of the three reviewed scripts."""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from rua.evaluation.record import run_dir, write_json

SOURCE = Path("outputs/E002B/source/pilot")
BASE = "abd684d94997dad15f330d47db4d2ee83645e955"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(d):
    source = json.loads((SOURCE / "versions.json").read_text())
    actual = json.loads((d / "versions.json").read_text())
    for line in (SOURCE / "SHA256SUMS").read_text().splitlines():
        h, f = line.split()
        if sha(SOURCE / f) != h:
            raise ValueError(f)
    hashes = {
        name: dict(
            archive=h,
            local=sha(Path(name)),
            base=hashlib.sha256(
                subprocess.check_output(["git", "show", BASE + ":" + name])
            ).hexdigest(),
        )
        for name, h in source["sources"].items()
    }
    files = [
        "run_pilot.py",
        "wait_control.py",
        "audit.py",
        "episodes.csv",
        "all_episodes.csv",
        "events.jsonl",
        "observe_retry.jsonl",
        "audit.txt",
    ]
    equal = {name: sha(SOURCE / name) == sha(d / name) for name in files}
    rows = list(csv.DictReader((d / "all_episodes.csv").read_text().splitlines()))
    if len({(r["seed"], r["arm"], r["fault"]) for r in rows}) != len(rows) or len(rows) != 250:
        raise ValueError("pairing")
    out = run_dir(Path("outputs/E002B"), "audit")
    write_json(
        out / "result.json",
        dict(
            archive=source,
            local=actual,
            files=equal,
            hashes=hashes,
            run=d.name,
            base=BASE,
            commit=(d / "head").read_text().strip(),
            dirty=(d / "dirty").read_text().strip(),
        ),
    )
    print(out, equal)
    if not all(equal.values()) or any(len(set(row.values())) != 1 for row in hashes.values()):
        raise ValueError("pilot mismatch")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
