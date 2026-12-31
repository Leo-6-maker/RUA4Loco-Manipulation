"""Positive & Fixed Negative Tests for `research/r35a/verify_r35a.py` (A1.1).

Verifies:
  1. Clean repository checkout passes both callable `verify_r35a()` and CLI (`exit 0`).
  2. Fixed negative tests ALL raise AssertionError / exit non-zero even after recomputing hashes:
     - Deleted row in episodes.csv
     - Duplicate row / run_id in episodes.csv
     - Swapped seed in episodes.csv
     - Forged prefix_checks.csv anchor False WITH recomputed manifest_v2.json SHA-256
     - Missing hidden-state digest in hidden_state_audit.csv WITH recomputed SHA-256
     - Outcome column contradicting events.jsonl WITH recomputed SHA-256
     - CRLF re-encoded CSV rejected strictly (no arbitrary re-encoding fallback!)
     - G2 missing/pending row rejected (no silent fallback to G1!)
"""

from __future__ import annotations

import csv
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

from verify_r35a import main as verify_cli_main  # noqa: E402
from verify_r35a import verify_r35a  # noqa: E402


def _clone_reports(tmp_path: Path) -> Path:
    dst = tmp_path / "reports_r35a"
    shutil.copytree(REPORTS_DIR, dst)
    return dst


def _rehash_artifact(rep_dir: Path, rel_name: str) -> None:
    """Update manifest_v2.json hashes for rel_name to test semantic checks AFTER hash pass."""
    m2_p = rep_dir / "manifest_v2.json"
    m2 = json.loads(m2_p.read_text(encoding="utf-8"))
    raw = (rep_dir / rel_name).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    m2["artifacts"][rel_name]["runtime_export_sha256"] = sha
    m2["artifacts"][rel_name]["git_published_sha256"] = sha
    m2["artifacts"][rel_name]["byte_length"] = len(raw)
    m2_p.write_bytes((json.dumps(m2, indent=2) + "\n").encode("utf-8"))


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        return list(r.fieldnames or []), list(r)


def test_clean_checkout_passes_callable_and_cli() -> None:
    res = verify_r35a(repo_root=REPO_ROOT, quiet=True)
    assert res["mode"] == "G2"
    assert res["executed"] == 67
    assert res["events"] == 635
    assert res["prefixes"] == 82
    assert res["hist_30"] == 30
    assert res["cf_37"] == 37
    assert res["b1_h1_15"] == 15
    assert res["hold_15_subset"] == 15

    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(R35A_DIR / "verify_r35a.py")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "PASSED" in proc.stdout


def test_negative_deleted_row_fails_nonzero(tmp_path: Path) -> None:
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "episodes.csv")
    _write_csv(rep / "episodes.csv", fns, rows[:-1])
    _rehash_artifact(rep, "episodes.csv")
    with pytest.raises(AssertionError):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)
    assert verify_cli_main(["--reports-dir", str(rep)]) == 1


def test_negative_duplicate_row_fails_nonzero(tmp_path: Path) -> None:
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "episodes.csv")
    rows[-1] = dict(rows[0])  # keep 75 rows but create duplicate run_id
    _write_csv(rep / "episodes.csv", fns, rows)
    _rehash_artifact(rep, "episodes.csv")
    with pytest.raises(AssertionError, match="Duplicate run_id"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)


def test_negative_swapped_seed_fails_nonzero(tmp_path: Path) -> None:
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "episodes.csv")
    rows[0]["seed"] = "s7(p3,sh-22)"
    _write_csv(rep / "episodes.csv", fns, rows)
    _rehash_artifact(rep, "episodes.csv")
    with pytest.raises(AssertionError, match="Seed mismatch"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)


def test_negative_forged_prefix_false_even_with_rehashed_manifest(tmp_path: Path) -> None:
    """Directly reproduces GPT-Chat's G2 audit counterexample: mutating 1 anchor to False + rehashing MUST fail."""
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "prefix_checks.csv")
    for r in rows:
        if r["comparison"].endswith("_vs_hist_R34"):
            r["prefix_exact_to_k_minus_1"] = "False"
            break
    _write_csv(rep / "prefix_checks.csv", fns, rows)
    _rehash_artifact(rep, "prefix_checks.csv")
    with pytest.raises(AssertionError, match="Anchor prefix check failed"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)
    assert verify_cli_main(["--reports-dir", str(rep)]) == 1


def test_negative_missing_hidden_digest_fails_nonzero(tmp_path: Path) -> None:
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "hidden_state_audit.csv")
    rows[0]["lhs_sha256"] = ""
    _write_csv(rep / "hidden_state_audit.csv", fns, rows)
    _rehash_artifact(rep, "hidden_state_audit.csv")
    with pytest.raises(AssertionError, match="Missing hidden digest"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)


def test_negative_outcome_contradicts_events_fails_nonzero(tmp_path: Path) -> None:
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "episodes.csv")
    for r in rows:
        if r["branch"] == "ARM" and r["terminal_reason"] == "timeout_42":
            r["at42"] = "True"
            r["verified_claim42"] = "True"
            r["terminal_reason"] = "verified_delivery_42"
            break
    _write_csv(rep / "episodes.csv", fns, rows)
    _rehash_artifact(rep, "episodes.csv")
    with pytest.raises(AssertionError, match="contradicts absence of verify event"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)


def test_negative_crlf_reencoding_rejected(tmp_path: Path) -> None:
    """Verifier MUST NOT silently accept CRLF re-encoded CSV bytes."""
    rep = _clone_reports(tmp_path)
    ep = rep / "episodes.csv"
    ep.write_bytes(ep.read_bytes().replace(b"\n", b"\r\n"))
    with pytest.raises(AssertionError, match="Strict raw-byte SHA-256 mismatch"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)


def test_negative_missing_g2_row_refuses_fallback_to_g1(tmp_path: Path) -> None:
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "episodes.csv")
    for r in rows:
        if r["gate"] == "G2" and not r["terminal_reason"].startswith("ineligible:"):
            r["terminal_reason"] = "pending_not_executed"
            break
    _write_csv(rep / "episodes.csv", fns, rows)
    _rehash_artifact(rep, "episodes.csv")
    with pytest.raises(AssertionError, match="no fallback to G1"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, quiet=True)


def test_g1_partial_mode_prints_partial_and_does_not_claim_g2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rep = _clone_reports(tmp_path)
    fns, rows = _read_csv(rep / "episodes.csv")
    g1_ids = set()
    for r in rows:
        if r["gate"] == "G2" and not r["terminal_reason"].startswith("ineligible:"):
            r["terminal_reason"] = "pending_not_executed"
        elif r["gate"] == "G1":
            g1_ids.add(r["run_id"])
    _write_csv(rep / "episodes.csv", fns, rows)

    ev_lines = [
        ln
        for ln in (rep / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if json.loads(ln)["run_id"] in g1_ids
    ]
    (rep / "events.jsonl").write_bytes(("\n".join(ev_lines) + "\n").encode("utf-8"))

    m2_p = rep / "manifest_v2.json"
    m2 = json.loads(m2_p.read_text(encoding="utf-8"))
    m2["gates_completed"] = ["G1"]
    m2["actual_counts"]["executed_cells"] = 35
    m2_p.write_bytes((json.dumps(m2, indent=2) + "\n").encode("utf-8"))
    _rehash_artifact(rep, "episodes.csv")
    _rehash_artifact(rep, "events.jsonl")

    res = verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, mode="auto", quiet=False)
    out = capsys.readouterr().out
    assert res["mode"] == "G1" and res["executed"] == 35
    assert "PARTIAL (G1 only" in out

    # Requesting strict G2 on a G1-only manifest MUST fail!
    with pytest.raises(AssertionError, match="does not declare G2"):
        verify_r35a(repo_root=REPO_ROOT, reports_dir=rep, mode="G2", quiet=True)
