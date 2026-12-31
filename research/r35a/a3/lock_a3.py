"""Lock Manifest Generator for R35-A3 Pre-Launch Execution Commit (Zero New Physics)."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
A3_DIR = R35A_DIR / "a3"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))

for _p in (R35A_DIR / "testbed", A3_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from build35a import verify_readonly_r34_assets  # noqa: E402
from run_a3 import (  # noqa: E402
    EXPECTED_APPROVAL_SHA256,
    EXPECTED_BASE_SHA,
    EXPECTED_GRANT_ID,
    EXPECTED_TESTBED_SHA256,
    PRIVATE_MARKERS,
    _sanitize_asset_key,
    validate_a3_approval,
)

LOCKED_REL_PATHS = (
    "research/r35a/common35a.py",
    "research/r35a/a2_candidates.json",
    "research/r35a/a2/plant35a_a2.cpp",
    "research/r35a/a2/policy_a2.py",
    "research/r35a/a2_cf/policy_a2_cf.py",
    "research/r35a/a2_cf/scoring_a2_cf.py",
    "research/r35a/a2_audit/scoring_a2_v5.py",
    "research/r35a/a3/PROTOCOL_A3.md",
    "research/r35a/a3/a3_approval.json",
    "research/r35a/a3/scoring_a3_v6.py",
    "research/r35a/a3/build_prelaunch_a3.py",
    "research/r35a/a3/run_a3.py",
    "research/r35a/a3/verify_a3.py",
    "research/r35a/a3/lock_a3.py",
    "tests/r35a/a3/test_a3_v6_and_runner.py",
    "reports/r35a/a3/prelaunch_a3_audit.json",
    "reports/r35a/a3/a2_cf_25_v6_recheck.csv",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def build_lock_manifest() -> Path:
    _, app_sha = validate_a3_approval(A3_DIR / "a3_approval.json")
    assert app_sha == EXPECTED_APPROVAL_SHA256

    exe = OUT_ROOT / "build_a2/testbed35a_a2"
    bin_sha = sha256_file(exe)
    assert bin_sha == EXPECTED_TESTBED_SHA256

    raw_assets = verify_readonly_r34_assets(REPO_ROOT)
    raw_assets["research/r34/scenes/scene_two_station.xml"] = sha256_file(
        REPO_ROOT / "research/r34/scenes/scene_two_station.xml"
    )
    raw_assets["research/r35a/a2_candidates.json"] = sha256_file(R35A_DIR / "a2_candidates.json")
    sanitized_assets = {_sanitize_asset_key(k): v for k, v in sorted(raw_assets.items())}

    locked_files = {rel: sha256_file(REPO_ROOT / rel) for rel in LOCKED_REL_PATHS}
    doc = {
        "schema_version": "r35a_a3_lock_manifest_v1",
        "grant_id": EXPECTED_GRANT_ID,
        "base_sha": EXPECTED_BASE_SHA,
        "approval_sha256": app_sha,
        "binary_sha256": bin_sha,
        "frozen_assets_sha256": sanitized_assets,
        "locked_files_sha256": locked_files,
        "allocated_cells": 8,
        "reruns": 0,
        "additional_screens": 0,
    }
    raw = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    assert b"\r" not in raw
    for m in PRIVATE_MARKERS:
        assert m.encode("utf-8") not in raw
    out_p = A3_DIR / "a3_lock_manifest.json"
    out_p.write_bytes(raw)
    print(
        f"Wrote {out_p.relative_to(REPO_ROOT)} ({len(locked_files)} locked files, {len(sanitized_assets)} assets)"
    )
    return out_p


if __name__ == "__main__":
    build_lock_manifest()
