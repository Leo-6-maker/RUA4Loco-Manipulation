"""CI-safe regression tests for sealed R46-A A0-A3 artifacts, stdlib recount, and hygiene."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

from research.r46a.recount import exact_mcnemar_power, recount_all

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports/r46a"

FORBIDDEN_SHADOW_COLS = {
    "at42",
    "J",
    "gt_support",
    "gt_obj_z",
    "gt_obj_z_mm",
    "gt_speed",
    "gt_speed_mm_s",
    "gt_tilt",
    "gt_tilt_deg",
    "gt_contact_class",
    "final_phase",
    "abort_reason",
    "delivered_safe_42s",
}

PRIVATE_PATH_TOKENS = (
    "/home/leon",
    "C:\\Users",
    "C:/Users",
    "/mnt/c",
)


def test_stdlib_recount_cli_matches_sealed_json():
    proc = subprocess.run(
        [sys.executable, "-S", "-B", "-m", "research.r46a.recount"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    cli_data = json.loads(proc.stdout)
    sealed_data = json.loads((REPORTS / "recount.json").read_text(encoding="utf-8"))
    assert cli_data == sealed_data
    assert cli_data == recount_all(REPORTS)


def test_a0_host_checks_invariants():
    data = recount_all(REPORTS)
    a0 = data["a0_host_checks"]
    assert a0["n_rows"] == 412
    assert a0["by_stage"] == {"M": 288, "T": 60, "D": 64}
    assert a0["missing_tickets"] == 0
    assert a0["overlaps"] == 0
    assert a0["cross_boot_resets"] == 0
    assert a0["wg_shadow_missing_unknown"] == 0
    assert a0["wg_unverified_halts"] == 0
    assert a0["wg_retract_runs"] == 6
    assert a0["sync_d_verdicts"] == {"clean_attributable": 64}


def test_a2_shadow_votes_strictly_pre_decision_and_a3_screening_verdicts():
    with (REPORTS / "shadow_votes.csv").open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = set(reader.fieldnames or [])
        assert cols.isdisjoint(FORBIDDEN_SHADOW_COLS)
        rows = list(reader)
    assert len(rows) == 1115

    data = recount_all(REPORTS)
    assert data["a3_fork_candidates_verified_exact"] is True
    assert data["a3_fork_candidates_count"] == 16
    assert data["a3_fork_candidates_by_stratum"] == {
        "first_place__P_also_releases": 3,
        "first_place__P_continues": 6,
        "re_place__P_also_releases": 1,
        "re_place__P_continues": 6,
    }

    all_b = data["a3_bounds"]["all_260_v"]
    assert all_b["n"] == 260
    assert all_b["v_exact_parity"] == 260
    assert all_b["unknown"] == 0
    assert all_b["H"]["divergences"] == 52
    assert all_b["H"]["potential_rescue_at42"] == 12
    assert all_b["H"]["exposed_success_at42"] == 40
    assert all_b["H"]["gt_unsupported"] == 3
    assert all_b["P"]["divergences"] == 11
    assert all_b["P"]["potential_rescue_at42"] == 6
    assert all_b["P"]["exposed_success_at42"] == 5
    assert all_b["P"]["gt_unsupported"] == 0

    verdicts = data["a3_screening_verdicts"]
    assert verdicts["H_quarantined_midair_unsupported"] is True
    assert verdicts["H_gt_unsupported_count"] == 3
    assert verdicts["P_gt_unsupported_count"] == 0
    assert verdicts["recommend_a5_async_trial"] is False
    assert verdicts["recommend_a4_3arm_with_H"] is False

    # Cross-check exact McNemar planning power against R45 audit summary (~81.2% at N=800, +6pp)
    pwr_800_6pp = exact_mcnemar_power(800, 33.0 / 96.0, 0.06)
    assert 0.810 <= pwr_800_6pp <= 0.815
    pwr_800_2p5pp = exact_mcnemar_power(800, 33.0 / 96.0, 0.025)
    assert 0.205 <= pwr_800_2p5pp <= 0.212


def test_r46a_privacy_hygiene_no_private_host_paths():
    for rel in ("research/r46a", "tests/r46a", "reports/r46a"):
        for path in sorted((ROOT / rel).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix in (".png", ".pyc"):
                continue
            if path.name == "test_r46a_recount_and_sealed.py":
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for tok in PRIVATE_PATH_TOKENS:
                assert tok not in text, (
                    f"Private path token {tok!r} leaked in {path.relative_to(ROOT)}"
                )
