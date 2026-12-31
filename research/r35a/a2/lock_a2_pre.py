"""Generate research/r35a/a2/a2_screen_lock_manifest.json binding A-PRE code, binary, and frozen assets."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
A2_DIR = REPO_ROOT / "research/r35a/a2"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))

LOCKED_A_PRE_FILES = [
    "research/r35a/a2/PROTOCOL_A2_SCREEN.md",
    "research/r35a/a2/plant35a_a2.cpp",
    "research/r35a/a2/build_a2.py",
    "research/r35a/a2/policy_a2.py",
    "research/r35a/a2/screen_a2.py",
    "research/r35a/a2/verify_a2_screen.py",
    "research/r35a/testbed/solver35a.cpp",
    "research/r35a/a2_candidates.json",
    "research/r35a/a2_lock_manifest.json",
    "research/r35a/PROTOCOL_A2.md",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    build_sha_p = OUT_ROOT / "build_a2/build_a2_sha.json"
    if not build_sha_p.is_file():
        raise FileNotFoundError(f"Missing {build_sha_p}. Run research/r35a/a2/build_a2.py first.")
    build_meta = json.loads(build_sha_p.read_text(encoding="utf-8"))

    # Verify plant35a_a2.cpp & solver35a.cpp match what testbed35a_a2 was actually built from!
    actual_plant_sha = sha256_file(A2_DIR / "plant35a_a2.cpp")
    actual_solver_sha = sha256_file(REPO_ROOT / "research/r35a/testbed/solver35a.cpp")
    assert actual_plant_sha == build_meta["plant35a_a2_cpp_sha256"], (
        "plant35a_a2.cpp changed since testbed35a_a2 build — rebuild testbed35a_a2!"
    )
    assert actual_solver_sha == build_meta["solver35a_cpp_sha256"], (
        "solver35a.cpp changed since testbed35a_a2 build!"
    )

    bin_p = OUT_ROOT / "build_a2/testbed35a_a2"
    actual_bin_sha = sha256_file(bin_p)
    assert actual_bin_sha == build_meta["binary_sha256"], "Binary SHA mismatch vs build_a2_sha.json"

    locked_shas = {}
    for rel in LOCKED_A_PRE_FILES:
        fp = REPO_ROOT / rel
        if not fp.is_file():
            raise FileNotFoundError(f"Missing A-PRE file to lock: {rel}")
        raw = fp.read_bytes()
        assert b"\r" not in raw, f"CRLF detected in {rel}; must be strict LF"
        locked_shas[rel] = sha256_file(fp)

    doc = {
        "schema_version": "r35a_a2_screen_lock_manifest_v1",
        "binary_name": "testbed35a_a2",
        "binary_sha256": actual_bin_sha,
        "plant35a_a2_cpp_sha256": actual_plant_sha,
        "solver35a_cpp_sha256": actual_solver_sha,
        "frozen_assets_sha256": build_meta["frozen_assets_sha256"],
        "locked_files_sha256": locked_shas,
    }
    out_p = A2_DIR / "a2_screen_lock_manifest.json"
    out_p.write_bytes((json.dumps(doc, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(
        f"Wrote {out_p} ({len(locked_shas)} locked files + binary_sha256={actual_bin_sha[:16]}...)"
    )


if __name__ == "__main__":
    main()
