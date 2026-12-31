"""Generate content-based G0 SHA-256 lock manifest for SYS0-R35-A (research/r35a/lock_manifest.json)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = Path(__file__).resolve().parent


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    locked_rel = [
        "research/r35a/PROTOCOL.md",
        "research/r35a/matrix.json",
        "research/r35a/scoring35a.py",
        "research/r35a/policies35a.py",
        "research/r35a/common35a.py",
        "research/r35a/testbed/plant35a.cpp",
        "research/r35a/testbed/solver35a.cpp",
        "research/r35a/testbed/build35a.py",
        "research/r34/PROTOCOL34.md",
        "research/r34/scenes/scene_two_station.xml",
        "research/r34/scenes/scene_l_station.xml",
        "reports/audit_r34/forks.csv",
    ]
    manifest = {
        "protocol_version": "R35-A-v1",
        "locked_files_sha256": {rel: sha256_file(REPO_ROOT / rel) for rel in locked_rel},
    }
    out_p = R35A_DIR / "lock_manifest.json"
    out_p.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote G0 lock manifest -> {out_p} ({len(locked_rel)} files locked)")


if __name__ == "__main__":
    main()
