"""Unit tests for frozen SYS0-R35-A2 pre-registration proposal."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from verify_a2_proposal import verify_a2_proposal  # noqa: E402


def test_a2_proposal_clean_and_cli() -> None:
    res = verify_a2_proposal(repo_root=REPO_ROOT, quiet=True)
    assert res["candidates"] == 36
    assert res["max_branches"] == 42
    assert res["locked_files"] == 7

    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(R35A_DIR / "verify_a2_proposal.py")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "A2 pre-registration proposal verified" in proc.stdout
