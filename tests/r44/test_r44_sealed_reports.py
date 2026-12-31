"""Offline integrity & recount regression tests for sealed R44 deliverables."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

from research.r44 import design

ROOT = Path(__file__).resolve().parents[2]
REP = ROOT / "reports/r44"
BAD_STRINGS = ("/home/" + "leon", "C:\\" + "Users", "C:/" + "Users")


def test_r44_sealed_ledgers_pass_stdlib_recount_cli():
    out = subprocess.check_output(
        [sys.executable, "-S", "-B", "-m", "research.r44.recount"],
        cwd=ROOT,
        text=True,
    )
    data = json.loads(out)
    assert data["blocks_sha256"] == design.BLOCKS_SHA256

    g2 = data["stage_g2"]
    assert g2["planned_cells"] == 432 and g2["started_cells"] == 432
    assert g2["integrity_counters"]["safety_stops"] == 0
    assert g2["integrity_counters"]["collisions"] == 0
    assert g2["integrity_counters"]["false_publics"] == 0
    assert g2["integrity_counters"]["active_accept_at_or_after_4200"] == 0
    assert g2["integrity_counters"]["late_cmd_after_4191"] == 0
    assert g2["adoption_decision"]["adopted"] is False
    assert g2["adoption_decision"]["status"] == "incomplete"

    r2_v = g2["comparisons"]["R2_vs_V_primary"]
    assert r2_v["J"]["known_pairs"] == 143
    assert r2_v["J"]["control"] == 51 and r2_v["J"]["candidate"] == 75
    assert r2_v["at42"]["control"] == 87 and r2_v["at42"]["candidate"] == 87

    v_b = g2["comparisons"]["V_vs_B_secondary"]
    assert v_b["at42"]["known_pairs"] == 144
    assert v_b["at42"]["control"] == 51 and v_b["at42"]["candidate"] == 88
    assert v_b["J"]["control"] == 30 and v_b["J"]["candidate"] == 51

    g1 = data["stage_g1_diagnostic_only"]
    assert g1["planned_cells"] == 64 and g1["started_cells"] == 1


def test_r44_sealed_deliverables_counts_manifest_and_zero_path_leaks():
    # Verify row counts of all sealed CSVs
    with (REP / "allocation_status.csv").open(encoding="utf-8", newline="") as fh:
        alloc = list(csv.DictReader(fh))
    assert len(alloc) == 556
    assert sum(int(r["ticket_burned"]) for r in alloc) == 433
    assert sum(1 for r in alloc if r["status"] == "completed_clean") == 431
    assert sum(1 for r in alloc if "unknown" in r["status"]) == 2
    assert sum(1 for r in alloc if r["status"] == "unstarted_after_g1_stop") == 123

    with (REP / "raw_archive_index.csv").open(encoding="utf-8", newline="") as fh:
        assert len(list(csv.DictReader(fh))) == 433
    with (REP / "paired_g2.csv").open(encoding="utf-8", newline="") as fh:
        assert len(list(csv.DictReader(fh))) == 144
    with (REP / "first_diff_g2.csv").open(encoding="utf-8", newline="") as fh:
        assert len(list(csv.DictReader(fh))) == 287

    # Verify recount_summary matches live stdlib recount
    saved = json.loads((REP / "recount_summary.json").read_text(encoding="utf-8"))
    assert saved["stdlib_recount"]["stage_g2"]["comparisons"]["R2_vs_V_primary"]["J"]["wins"] == 41

    # Verify ZERO private host path leaks across all text files in reports/r44/
    for p in REP.rglob("*"):
        if p.is_file() and p.suffix in (".md", ".csv", ".json", ".py"):
            txt = p.read_text(encoding="utf-8")
            for bad in BAD_STRINGS:
                assert bad not in txt, f"Private path leak ({bad}) in {p.name}"
