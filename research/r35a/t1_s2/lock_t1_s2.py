"""Lock Manifest Generator for R35-A2 T1-S2 Pre-Launch Gate (Zero New Physics)."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
T1_DIR = R35A_DIR / "t1_s2"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))

for _p in (R35A_DIR / "testbed", T1_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from build35a import verify_readonly_r34_assets  # noqa: E402
from run_t1_s2 import (  # noqa: E402
    EXPECTED_A2_CANDIDATES_SHA256,
    EXPECTED_T1_S2_MATRIX_SHA256,
    EXPECTED_TESTBED_SHA256,
    PRIVATE_MARKERS,
    _sanitize_asset_key,
    validate_t1_s2_matrix,
)

LOCKED_REL_PATHS = (
    "research/r35a/common35a.py",
    "research/r35a/a2_candidates.json",
    "research/r35a/a2/plant35a_a2.cpp",
    "research/r35a/a2/policy_a2.py",
    "research/r35a/t1_s2/PROTOCOL_T1_S2.md",
    "research/r35a/t1_s2/t1_s2_matrix.json",
    "research/r35a/t1_s2/run_t1_s2.py",
    "research/r35a/t1_s2/verify_t1_s2.py",
    "research/r35a/t1_s2/lock_t1_s2.py",
    "tests/r35a/test_t1_s2.py",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def build_lock_manifest() -> Path:
    validate_t1_s2_matrix(T1_DIR / "t1_s2_matrix.json")
    exe = OUT_ROOT / "build_a2/testbed35a_a2"
    bin_sha = sha256_file(exe)
    assert bin_sha == EXPECTED_TESTBED_SHA256, f"Binary SHA drift: {bin_sha}"

    raw_assets = verify_readonly_r34_assets(REPO_ROOT)
    raw_assets["research/r34/scenes/scene_two_station.xml"] = sha256_file(
        REPO_ROOT / "research/r34/scenes/scene_two_station.xml"
    )
    raw_assets["research/r35a/a2_candidates.json"] = sha256_file(R35A_DIR / "a2_candidates.json")
    assert raw_assets["research/r35a/a2_candidates.json"] == EXPECTED_A2_CANDIDATES_SHA256
    sanitized_assets = {_sanitize_asset_key(k): v for k, v in sorted(raw_assets.items())}

    locked_files = {rel: sha256_file(REPO_ROOT / rel) for rel in LOCKED_REL_PATHS}
    doc = {
        "schema_version": "r35a_t1_s2_lock_manifest_v1",
        "matrix_sha256": EXPECTED_T1_S2_MATRIX_SHA256,
        "binary_sha256": bin_sha,
        "frozen_assets_sha256": sanitized_assets,
        "locked_files_sha256": locked_files,
        "max_prefix_starts": 16,
        "reruns": 0,
        "counterfactual_starts": 0,
    }
    raw = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    assert b"\r" not in raw
    for m in PRIVATE_MARKERS:
        assert m.encode("utf-8") not in raw, f"Private marker leaked: {m}"
    out_p = T1_DIR / "t1_s2_lock_manifest.json"
    out_p.write_bytes(raw)
    print(
        f"Wrote {out_p.relative_to(REPO_ROOT)} ({len(locked_files)} locked files, {len(sanitized_assets)} assets)"
    )
    return out_p


if __name__ == "__main__":
    build_lock_manifest()
