"""Zero-physics offline regression tests for R42-B closeout deliverables, recount, and hashes."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from research.r42b import export_manifest, recount_all

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42b"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_all_9_locked_execution_files_unchanged():
    for rel, expected in export_manifest.FROZEN_SCX_SHA256.items():
        actual = _sha256(ROOT / rel)
        assert actual == expected, f"Frozen S/C/X file drifted after launch: {rel}"
    for rel, expected in export_manifest.LOCKED_DLY_SHA256.items():
        actual = _sha256(ROOT / rel)
        assert actual == expected, f"Locked D/L/Y file drifted after lock: {rel}"


def test_recount_all_matches_committed_json_exactly():
    committed = json.loads((REPORT / "recount.json").read_text(encoding="utf-8"))
    fresh = recount_all.recount_all()
    assert fresh == committed

    # Stage S (16/16)
    ss = fresh["stage_s"]
    assert ss["n_cells"] == 16
    assert ss["gate"]["passed"] is True
    assert ss["safety_stops"] == 0
    assert ss["integrity_faults"] == 0
    assert ss["false_public"] == 0

    # Stage C full 64/64 confirmatory SL PASS
    sc = fresh["stage_c"]
    assert sc["n_cells"] == 128
    assert sc["complete_pairs"] == 64
    assert sc["safety_stops"] == 0
    assert sc["integrity_faults"] == 0
    assert sc["false_public"] == 0
    assert sc["at42"]["control"] == 25
    assert sc["at42"]["candidate"] == 39
    assert sc["at42"]["wins"] == 17
    assert sc["at42"]["losses"] == 3
    assert sc["at42"]["mcnemar_two_sided_p"] < 0.003
    assert sc["delivered_exit42"]["control"] == 17
    assert sc["delivered_exit42"]["candidate"] == 29
    assert sc["J"]["control"] == 14
    assert sc["J"]["candidate"] == 21
    assert sc["at42_bounds"]["bounds_pairs"] == [14, 14]
    assert sc["J_bounds"]["bounds_pairs"] == [7, 7]

    # Stage X full 40/40 transfer-cost matrix
    sx = fresh["stage_x"]
    assert sx["n_cells"] == 80
    assert sx["complete_pairs"] == 40
    assert sx["safety_stops"] == 0
    assert sx["integrity_faults"] == 0
    assert sx["false_public"] == 0
    assert sx["at42"]["control"] == 33
    assert sx["at42"]["candidate"] == 37
    assert sx["J"]["control"] == 32
    assert sx["J"]["candidate"] == 35
    assert sx["time_cost"]["faster"] == 26
    assert sx["time_cost"]["slower"] == 9

    # Stage D (16/16 screening gate PASSED)
    sd = fresh["stage_d"]
    assert sd["n_cells"] == 16
    assert sd["gate"]["passed"] is True
    assert sd["at42"]["control"] == 2
    assert sd["at42"]["candidate"] == 5
    assert sd["J"]["control"] == 1
    assert sd["J"]["candidate"] == 3

    # Stage L (11 started / 37 unstarted; 5 complete pairs; NOT retained)
    sl = fresh["stage_l"]
    assert sl["n_cells_started"] == 11
    assert sl["n_cells_unstarted"] == 37
    assert sl["complete_pairs"] == 5
    assert sl["safety_stops"] == 0
    assert sl["integrity_faults"] == 1
    assert sl["unknown_acceptance_cells"] == 1
    assert sl["at42"]["control"] == 4
    assert sl["at42"]["candidate"] == 1
    assert sl["J"]["control"] == 1
    assert sl["J"]["candidate"] == 1
    assert sl["at42_bounds"]["bounds_pairs"] == [-22, 15]
    assert sl["J_bounds"]["bounds_pairs"] == [-19, 19]
    assert sl["retention_criterion_met"] is False


def test_allocation_status_covers_all_304_cells_with_lf():
    p = REPORT / "allocation_status.csv"
    raw = p.read_bytes()
    assert b"\r\n" not in raw, "allocation_status.csv must use LF line endings"
    with p.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 304
    completed = [r for r in rows if r["status"] == "completed"]
    stopped = [r for r in rows if r["status"] == "integrity_fault_stop"]
    unstarted = [r for r in rows if r["status"] == "unstarted_after_global_stop"]
    assert len(completed) == 250
    assert len(stopped) == 1
    assert len(unstarted) == 53
    assert stopped[0]["stage"] == "L"
    assert stopped[0]["block_id"] == "R42B_L06"
    assert stopped[0]["arm"] == "V"
    assert int(stopped[0]["order"]) == 11


def test_safety_zero_stops_across_all_251_cells():
    safety = json.loads((REPORT / "safety_ab_all251.json").read_text(encoding="utf-8"))
    assert safety["total_cells_executed"] == 251
    assert safety["total_safety_stops"] == 0
    assert safety["total_integrity_faults"] == 1
    assert safety["total_wg_retract_unverified"] == 0
    assert safety["table_a_summary"]["n"] == 251
    assert safety["table_a_summary"]["min_raw_mm"] > 15.0
    assert safety["table_b_summary"]["n"] == 222
    assert safety["table_b_summary"]["min_raw_mm"] > 20.0


def test_manifest_digests_and_zero_host_path_leaks():
    manifest = json.loads((REPORT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["host_path_leaks"] == 0
    assert manifest["accounting"]["started_cells"] == 251
    assert manifest["accounting"]["completed_clean_cells"] == 250
    assert manifest["accounting"]["safety_stops"] == 0
    assert manifest["accounting"]["integrity_fault_cells"] == 1
    assert manifest["accounting"]["unknown_acceptance_cells"] == 1
    assert manifest["accounting"]["unstarted_cells"] == 53
    for rel, meta in manifest["deliverables"].items():
        p = ROOT / rel
        assert p.is_file(), f"Missing deliverable: {rel}"
        raw = p.read_bytes()
        assert len(raw) == meta["bytes"], f"Byte mismatch: {rel}"
        assert _sha256(p) == meta["sha256"], f"SHA-256 mismatch: {rel}"
        if p.suffix in (".md", ".json", ".csv"):
            txt = raw.decode("utf-8")
            if p.suffix == ".csv":
                assert "\r\n" not in txt, f"CRLF in {rel}"
            for bad in ("/home/leon", "C:\\Users", "C:/Users"):
                assert bad not in txt, f"Host path leak ({bad}) in {rel}"
