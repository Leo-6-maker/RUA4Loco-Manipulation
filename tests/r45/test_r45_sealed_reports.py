"""Regression tests verifying R45 sealed public ledgers, stdlib recount, and archival integrity."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from research.r45 import design, recount

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports/r45"
LEDGERS = REPORTS / "ledgers"

FORBIDDEN_PATH_TOKENS = ("/home/leon", "C:\\Users", "C:/Users", "/mnt/c")


def test_r45_frozen_assets_unchanged():
    expected = {
        "research/r45/PROTOCOL.md": design.PROTOCOL_SHA256,
        "research/r45/policy.py": design.POLICY_SHA256,
        "research/r45/blocks_m.csv": design.BLOCKS_SHA256["M"],
        "research/r45/blocks_t.csv": design.BLOCKS_SHA256["T"],
        "research/r45/states_d.csv": design.BLOCKS_SHA256["D"],
    }
    for rel, sha in expected.items():
        actual = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
        assert actual == sha, f"Frozen asset drift in {rel}: {actual} != {sha}"


def test_r45_stdlib_recount_cli_and_headlines():
    proc = subprocess.run(
        [sys.executable, "-S", "-B", "-m", "research.r45.recount"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout)
    sealed = json.loads((REPORTS / "recount.json").read_text(encoding="utf-8"))
    assert out == sealed

    # All 412 cells started & decidable, zero faults/stops/false publics
    assert out["stages"]["M"]["n_rows"] == 288
    assert out["stages"]["T"]["n_rows"] == 60
    assert out["stages"]["D"]["n_rows"] == 64
    for st in ("M", "T", "D"):
        c = out["stages"][st]["counters"]
        assert c["unstarted_cells"] == 0
        assert c["started_undecided_at42"] == 0
        assert c["unattributable"] == 0
        assert c["safety_stops"] == 0
        assert c["collisions"] == 0
        assert c["integrity_faults"] == 0
        assert c["false_publics"] == 0
        assert c["internal_false_done"] == 0
        assert c["active_accept_at_or_after_4200"] == 0
        assert c["late_cmd_after_4191"] == 0
        assert c["wg_retract_unverified"] == 0

    # Primary endpoint M: V_DS vs V on at42 (honest NULL)
    prim = out["stages"]["M"]["contrasts"]["V_DS_vs_V_at42"]
    assert prim["n_pairs"] == 96
    assert prim["a_count"] == 63
    assert prim["b_count"] == 60
    assert prim["wins"] == 15
    assert prim["losses"] == 18
    assert prim["delta_pp"] == -3.12
    assert prim["mcnemar_p"] > 0.05

    # Stage T nominal transfer
    t_ds = out["stages"]["T"]["contrasts"]["V_DS_vs_V_at42"]
    t_c2 = out["stages"]["T"]["contrasts"]["V_Cap2_vs_V_at42"]
    assert (t_ds["a_count"], t_ds["b_count"]) == (20, 19)
    assert (t_c2["a_count"], t_c2["b_count"]) == (20, 18)

    # Stage D exact same-prefix counterfactual (3W/0L for V_DS & V_DS_Ratio, 4W/1L for V_Cap2)
    d_ds = out["stages"]["D"]["contrasts"]["V_DS_vs_V_at42"]
    d_rat = out["stages"]["D"]["contrasts"]["V_DS_Ratio_vs_V_at42"]
    d_c2 = out["stages"]["D"]["contrasts"]["V_Cap2_vs_V_at42"]
    assert (d_ds["a_count"], d_ds["b_count"], d_ds["wins"], d_ds["losses"]) == (10, 13, 3, 0)
    assert (d_rat["a_count"], d_rat["b_count"], d_rat["wins"], d_rat["losses"]) == (10, 13, 3, 0)
    assert (d_c2["a_count"], d_c2["b_count"], d_c2["wins"], d_c2["losses"]) == (10, 13, 4, 1)


def test_r45_public_artifacts_no_private_paths_and_report_present():
    assert (REPORTS / "REPORT.md").is_file()
    assert (REPORTS / "LAUNCH_RECEIPT.json").is_file()
    assert (REPORTS / "archive_index.json").is_file()
    assert (REPORTS / "causal_and_mechanism_audit.json").is_file()
    assert (REPORTS / "figures/fig2_r45_primary_and_stage_d.png").is_file()
    assert (REPORTS / "figures/fig3_r45_mechanisms_and_r46.png").is_file()

    # Check recount helper directly too
    assert recount.recount_all(LEDGERS)["campaign"] == "r45-agy-v1"

    for p in REPORTS.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".md", ".json", ".csv"):
            txt = p.read_text(encoding="utf-8")
            for tok in FORBIDDEN_PATH_TOKENS:
                assert tok not in txt, f"Private path token {tok!r} leaked in {p}"
