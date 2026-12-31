"""Positive & Negative Tests for G3 v2.1 Four-File Compatible Bundle (`reports/r35a/g3_v2_1/`)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
REPORTS_DIR = REPO_ROOT / "reports/r35a"
if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from verify_g3_v2_1 import verify_g3_v2_1  # noqa: E402


def _clone_bundle(tmp_path: Path) -> tuple[Path, Path]:
    bdir = tmp_path / "g3_v2_1"
    shutil.copytree(REPORTS_DIR / "g3_v2_1", bdir)
    mpath = tmp_path / "g3_v2_1_manifest.json"
    shutil.copy2(REPORTS_DIR / "g3_v2_1_manifest.json", mpath)
    return bdir, mpath


def _rehash(bdir: Path, mpath: Path, name: str) -> None:
    m = json.loads(mpath.read_text(encoding="utf-8"))
    m["files_sha256"][name] = hashlib.sha256((bdir / name).read_bytes()).hexdigest()
    mpath.write_bytes((json.dumps(m, indent=2) + "\n").encode("utf-8"))


def test_g3_v2_1_clean_and_cli() -> None:
    res = verify_g3_v2_1(repo_root=REPO_ROOT, quiet=True)
    assert len(res["files_sha256"]) == 4
    assert len(res["slices"]) == 3

    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(R35A_DIR / "verify_g3_v2_1.py")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "G3 v2.1 four-file bundle verified" in proc.stdout


def test_g3_v2_1_rejects_extra_file_and_string_version_and_alias_conflict(tmp_path: Path) -> None:
    # 1. Extra file inside g3_v2_1/
    bdir, mpath = _clone_bundle(tmp_path / "extra")
    (bdir / "README.md").write_bytes(b"extra\n")
    with pytest.raises(AssertionError, match="ONLY the 4 pinned files"):
        verify_g3_v2_1(repo_root=REPO_ROOT, bundle_dir=bdir, manifest_path=mpath, quiet=True)

    # 2. String version "2" instead of int 2
    bdir2, mpath2 = _clone_bundle(tmp_path / "strver")
    c = json.loads((bdir2 / "contract.json").read_text(encoding="utf-8"))
    c["version"] = "2"
    (bdir2 / "contract.json").write_bytes((json.dumps(c, indent=2) + "\n").encode("utf-8"))
    _rehash(bdir2, mpath2, "contract.json")
    with pytest.raises(AssertionError):
        verify_g3_v2_1(repo_root=REPO_ROOT, bundle_dir=bdir2, manifest_path=mpath2, quiet=True)

    # 3. Alias conflict (arm="B1" while required_policy_for_g3="frozen_H1")
    bdir3, mpath3 = _clone_bundle(tmp_path / "alias")
    inp = json.loads((bdir3 / "inputs.json").read_text(encoding="utf-8"))
    inp["g3_online_tasks"][0]["simulator_only"]["arm"] = "B1"
    (bdir3 / "inputs.json").write_bytes((json.dumps(inp, indent=2) + "\n").encode("utf-8"))
    _rehash(bdir3, mpath3, "inputs.json")
    with pytest.raises(AssertionError):
        verify_g3_v2_1(repo_root=REPO_ROOT, bundle_dir=bdir3, manifest_path=mpath3, quiet=True)

    # 4. Non-opaque ID leaking condition token
    bdir4, mpath4 = _clone_bundle(tmp_path / "nonopaque")
    inp4 = json.loads((bdir4 / "inputs.json").read_text(encoding="utf-8"))
    inp4["g3_online_tasks"][0]["task_slot_id"] = "g3_f7_refusal"
    (bdir4 / "inputs.json").write_bytes((json.dumps(inp4, indent=2) + "\n").encode("utf-8"))
    _rehash(bdir4, mpath4, "inputs.json")
    with pytest.raises(AssertionError, match="Non-opaque"):
        verify_g3_v2_1(repo_root=REPO_ROOT, bundle_dir=bdir4, manifest_path=mpath4, quiet=True)
