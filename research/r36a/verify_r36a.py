"""Pure-Stdlib Independent Verifier for R36-A G0 Deliverables (Zero Physics, Zero Native Deps)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

EXPECTED_PILOT32_SHA256 = "41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a"
PRIVATE_MARKERS = ("/" + "home/", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _check_lf_and_clean(path: Path, label: str) -> None:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssertionError(f"CRLF detected in {label}")
    for m in PRIVATE_MARKERS:
        if m.encode("utf-8") in raw:
            raise AssertionError(f"Private path {m!r} leaked in {label}")


def verify_r36a(repo_root: Path) -> dict[str, Any]:
    rdir = repo_root / "reports/r36a"
    man_p = rdir / "r36a_manifest.json"
    if not man_p.is_file():
        raise AssertionError("Missing reports/r36a/r36a_manifest.json")
    _check_lf_and_clean(man_p, "reports/r36a/r36a_manifest.json")
    man = json.loads(man_p.read_text(encoding="utf-8"))

    if man["physical_authorized"] != 0 or man["r36_physics_runs_executed"] != 0:
        raise AssertionError("R36-A G0 must have zero physics runs!")
    if sha256_file(repo_root / "reports/audit_r36/PILOT32.csv") != EXPECTED_PILOT32_SHA256:
        raise AssertionError("PILOT32.csv SHA mismatch")

    for rel, exp in man["code_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise AssertionError(f"Missing R36-A code file: {rel}")
        _check_lf_and_clean(fp, rel)
        if sha256_file(fp) != exp:
            raise AssertionError(f"Code SHA mismatch on {rel}")

    for fn, exp in man["files_sha256"].items():
        fp = rdir / fn
        if not fp.is_file():
            raise AssertionError(f"Missing R36-A report file: reports/r36a/{fn}")
        _check_lf_and_clean(fp, f"reports/r36a/{fn}")
        if sha256_file(fp) != exp:
            raise AssertionError(f"Report SHA mismatch on {fn}")

    with (rdir / "t1_s2_8pair_contact_analysis.csv").open(encoding="utf-8", newline="") as f:
        crows = list(csv.DictReader(f))
    with (rdir / "r34_counterexamples_first_divergence.csv").open(
        encoding="utf-8", newline=""
    ) as f:
        drows = list(csv.DictReader(f))
    with (rdir / "pilot32_expansion_audit.csv").open(encoding="utf-8", newline="") as f:
        prows = list(csv.DictReader(f))
    fx = json.loads(
        (rdir / "fixtures/r36a_cross_interface_fixtures.json").read_text(encoding="utf-8")
    )

    if len(crows) != 16:
        raise AssertionError(f"Expected 16 rows (8 pairs) in contact table, got {len(crows)}")
    reversals = [r for r in crows if r["is_block2_reversal_pair"] == "True"]
    if len(reversals) != 4:  # 2 pairs * 2 rows each!
        raise AssertionError(f"Expected 2 Block-2 reversal pairs (4 rows), got {len(reversals)}")
    if len(drows) != 16:  # 4 counterexamples * 4 policies
        raise AssertionError(f"Expected 16 counterexample divergence rows, got {len(drows)}")
    if len(prows) != 32 or any(int(r["physical_authorized"]) != 0 for r in prows):
        raise AssertionError("PILOT32 expansion audit invalid or unauthorized flag set!")
    if fx["label_free"] is not True or fx["physical_authorized"] != 0 or len(fx["fixtures"]) != 5:
        raise AssertionError("Cross-interface fixtures metadata invalid")

    return {
        "contact_rows": len(crows),
        "divergence_rows": len(drows),
        "pilot_blocks": len(prows),
        "fixtures": len(fx["fixtures"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify R36-A G0 Offline Method & Fixtures")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    res = verify_r36a(args.repo_root)
    print(
        f"R36-A G0 VERIFIED (0 physics runs): contact_rows={res['contact_rows']} (8 pairs), "
        f"counterexample_divs={res['divergence_rows']}, pilot32_blocks={res['pilot_blocks']} (auth=0), "
        f"cross_fixtures={res['fixtures']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
