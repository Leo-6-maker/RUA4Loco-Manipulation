"""Generate research/r35a/a2_cf/a2_cf_lock_manifest.json binding A2-CF code, matrix, prelaunch audit, binary, and live assets."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
A2_CF_DIR = R35A_DIR / "a2_cf"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))

for _p in (R35A_DIR / "testbed", A2_CF_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from build35a import verify_readonly_r34_assets  # noqa: E402
from build_a2_homologous_evidence import (  # noqa: E402
    EXPECTED_MATRIX_SHA256,
    reconstruct_and_validate_matrix,
)

LOCKED_A2_CF_FILES = [
    "research/r35a/a2_cf/PROTOCOL_A2_CF.md",
    "research/r35a/a2_cf/a2_cf_matrix.json",
    "research/r35a/a2_cf/build_a2_homologous_evidence.py",
    "research/r35a/a2_cf/scoring_a2_cf.py",
    "research/r35a/a2_cf/policy_a2_cf.py",
    "research/r35a/a2_cf/run_a2_cf.py",
    "research/r35a/a2_cf/verify_a2_cf.py",
    "reports/r35a/a2_cf/prelaunch_7state_table.csv",
    "reports/r35a/a2_cf/prelaunch_homologous_audit.json",
    "research/r35a/a2/plant35a_a2.cpp",
    "research/r35a/a2/policy_a2.py",
    "research/r35a/a2/a2_screen_lock_manifest.json",
    "research/r35a/a2_candidates.json",
    "research/r35a/a2_lock_manifest.json",
    "reports/r35a/a2_screen/a2_prefix_screen.csv",
    "reports/r35a/a2_screen/a2_disturbance_telemetry.csv",
    "reports/r35a/a2_screen/a2_admitted_states.json",
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sanitize_key(k: str) -> str:
    if k.startswith("research/"):
        return k
    p = Path(k)
    if p.name == "policy.pt":
        return f"frozen:{p.parent.name}/{p.name}"
    return f"frozen:{p.name}"


def main() -> None:
    reconstruct_and_validate_matrix(REPO_ROOT)

    bin_p = OUT_ROOT / "build_a2/testbed35a_a2"
    if not bin_p.is_file():
        raise FileNotFoundError(f"Missing dedicated A2 binary: {bin_p}")
    actual_bin_sha = sha256_file(bin_p)
    screen_lm = json.loads(
        (R35A_DIR / "a2/a2_screen_lock_manifest.json").read_text(encoding="utf-8")
    )
    assert actual_bin_sha == screen_lm["binary_sha256"], (
        f"Binary SHA {actual_bin_sha} != locked screen binary {screen_lm['binary_sha256']}"
    )

    # Live on-disk hash of all 10 frozen assets!
    wbc_ws = Path(os.environ.get("RUA_WBC_WS", str(Path.home() / "projects/wbc_mujoco_minimal")))
    live_assets = {
        _sanitize_key(k): v for k, v in sorted(verify_readonly_r34_assets(wbc_ws).items())
    }
    assert live_assets == screen_lm["frozen_assets_sha256"], "Live frozen asset SHA mismatch!"

    locked_shas: dict[str, str] = {}
    for rel in LOCKED_A2_CF_FILES:
        fp = REPO_ROOT / rel
        if not fp.is_file():
            raise FileNotFoundError(f"Missing A2-CF file to lock: {rel}")
        raw = fp.read_bytes()
        assert b"\r" not in raw, f"CRLF detected in {rel}"
        locked_shas[rel] = sha256_file(fp)

    assert locked_shas["research/r35a/a2_cf/a2_cf_matrix.json"] == EXPECTED_MATRIX_SHA256

    doc = {
        "schema_version": "r35a_a2_cf_lock_manifest_v1",
        "matrix_sha256": EXPECTED_MATRIX_SHA256,
        "binary_name": "testbed35a_a2",
        "binary_sha256": actual_bin_sha,
        "frozen_assets_sha256": live_assets,
        "locked_files_sha256": locked_shas,
    }
    out_p = A2_CF_DIR / "a2_cf_lock_manifest.json"
    out_p.write_bytes((json.dumps(doc, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(
        f"Wrote {out_p} ({len(locked_shas)} locked files + live binary={actual_bin_sha[:16]}... "
        f"+ 10 live frozen assets)"
    )


if __name__ == "__main__":
    main()
