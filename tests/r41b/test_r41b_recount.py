"""Regression tests verifying R41-B zero-dep recount, manifest SHA-256, and privacy."""

from __future__ import annotations

import json
from pathlib import Path

from research.r41b import recount

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r41b"


def test_r41b_recount_matches_committed_json():
    live = recount.recount()
    committed = json.loads((REPORT / "recount.json").read_text(encoding="utf-8"))
    assert live == committed
    assert live["total_allocated_cells"] == 218
    assert live["total_started_cells"] == 192
    assert live["total_unstarted_cells"] == 26
    assert live["total_integrity_faults"] == 0
    assert live["total_false_public"] == 0
    assert live["table_a_safety_stops"] == 0
    assert live["total_safety_stops"] == 1
    assert live["host_path_leaks"] == 0


def test_r41b_manifest_matches_all_report_files():
    manifest = json.loads((REPORT / "manifest.json").read_text(encoding="utf-8"))
    entries = {e["path"]: e for e in manifest["files"]}
    actual = sorted(
        p.relative_to(ROOT).as_posix()
        for p in REPORT.rglob("*")
        if p.is_file() and p.name != "manifest.json"
    )
    assert sorted(entries) == actual
    for rel, info in entries.items():
        fp = ROOT / rel
        assert fp.stat().st_size == info["bytes"]
        assert recount.sha256_file(fp) == info["sha256"]
