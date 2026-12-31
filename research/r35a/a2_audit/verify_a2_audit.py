"""Pure-Stdlib Rebuilding Independent Verifier for R35-A2-CF Audit (A0 + A1).

Strictly pure Python stdlib (`python3 -I -B research/r35a/a2_audit/verify_a2_audit.py`).
Fixes the `summary only` tampering gap found in `reports/audit_r35/A2CF_RECOUNT.md`:
  - Rebuilds EVERY row and EVERY paired count of `reports/r35a/a2_cf/paired_7state_summary.csv`
    directly from `reports/r35a/a2_cf/episodes_a2_cf.csv`, rejecting any summary-only tamper
    even when `a2_cf_manifest.json` hashes were recomputed!
  - Independently validates every SHA-256, LF line ending, private-path absence, and cross-table
    consistency across `reports/r35a/a2_audit/` (`A0` errata, 80 reconstructed decisions,
    raw prefix & parity audit, 6-run anatomy, and 1320-cutoff A1 sensitivity tables).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

PRIVATE_MARKERS = (
    "/" + "home/" + "leon",
    "C:\\" + "Users\\",
    "/mnt/c/" + "Users/",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _check_lf_and_clean(path: Path, label: str) -> None:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssertionError(f"CRLF line ending detected in {label}")
    for m in PRIVATE_MARKERS:
        if m.encode("utf-8") in raw:
            raise AssertionError(f"Private host path {m!r} leaked in {label}")


def verify_rebuilt_paired_summary(repo_root: Path) -> dict[str, Any]:
    """Rebuild paired_7state_summary.csv from episodes_a2_cf.csv and reject any mismatch!"""
    cf_dir = repo_root / "reports/r35a/a2_cf"
    ep_p = cf_dir / "episodes_a2_cf.csv"
    pair_p = cf_dir / "paired_7state_summary.csv"
    man_p = cf_dir / "a2_cf_manifest.json"
    if not (ep_p.is_file() and pair_p.is_file() and man_p.is_file()):
        raise AssertionError("Missing required reports/r35a/a2_cf/ ledgers")

    man = json.loads(man_p.read_text(encoding="utf-8"))
    for fname in ("episodes_a2_cf.csv", "paired_7state_summary.csv"):
        actual = sha256_file(cf_dir / fname)
        expected = man["files_sha256"][fname]
        if actual != expected:
            raise AssertionError(f"SHA mismatch on {fname}: {actual} != {expected}")

    with ep_p.open(encoding="utf-8", newline="") as f:
        ep_rows = list(csv.DictReader(f))
    with pair_p.open(encoding="utf-8", newline="") as f:
        pair_rows = list(csv.DictReader(f))

    if len(ep_rows) != 25 or len(pair_rows) != 7:
        raise AssertionError(
            f"Expected 25 episode rows and 7 paired rows, got {len(ep_rows)}/{len(pair_rows)}"
        )

    by_key = {(e["case_key"], e["branch"]): e for e in ep_rows}
    if len(by_key) != 25:
        raise AssertionError("Duplicate (case_key, branch) keys in episodes_a2_cf.csv")

    q1_at42 = q1_cred = 0
    q2_arm_at42 = q2_arm_cred = q2_base_at42 = q2_base_cred = 0

    for pr in pair_rows:
        cid = pr["candidate_id"]
        is_in = pr["stratum"].endswith("_in")
        expected_branches = (
            ("orig_H1", "HOLD", "ARM", "BASE") if is_in else ("orig_H1", "HOLD", "BASE")
        )
        for b in ("orig_H1", "ARM", "BASE"):
            e = by_key.get((cid, b))
            exp_at42 = e["at42"] if e is not None else ""
            exp_cred = e["final_credible_delivery_42"] if e is not None else ""
            if pr[f"{b}_at42"] != exp_at42:
                raise AssertionError(
                    f"Summary tampering/mismatch on {cid} {b}_at42: "
                    f"summary={pr[f'{b}_at42']!r} != rebuilt_from_episodes={exp_at42!r}"
                )
            if pr[f"{b}_credible42"] != exp_cred:
                raise AssertionError(
                    f"Summary tampering/mismatch on {cid} {b}_credible42: "
                    f"summary={pr[f'{b}_credible42']!r} != rebuilt_from_episodes={exp_cred!r}"
                )
            # Re-verify final_credible_delivery_42 consistency inside episode row itself
            if e is not None:
                allow = e["initial_action"] in ("ARM", "BASE")
                ctk = int(e["claim_tick"]) if e["claim_tick"] not in ("", "-1") else -1
                rebuilt_cred = (
                    allow
                    and e["integrity_ok"] == "True"
                    and e["event_clock_consistent"] == "True"
                    and e["deadline_compliance_ok"] == "True"
                    and e["safety_stop_by_42"] == "False"
                    and e["at42"] == "True"
                    and e["active_recovery_chain_complete_42"] == "True"
                    and e["claim_time_credible"] == "True"
                    and 0 <= ctk <= 4200
                )
                if str(rebuilt_cred) != e["final_credible_delivery_42"]:
                    raise AssertionError(
                        f"Episode row internal contradiction on {e['run_id']}: "
                        f"rebuilt_cred={rebuilt_cred} != {e['final_credible_delivery_42']}"
                    )

        for b in expected_branches:
            if (cid, b) not in by_key:
                raise AssertionError(f"Missing expected branch ({cid}, {b}) in episodes_a2_cf.csv")
        if not is_in and (cid, "ARM") in by_key:
            raise AssertionError(f"Forbidden out_of_domain ARM found for {cid}")

        if is_in:
            q2_arm_at42 += int(by_key[(cid, "ARM")]["at42"] == "True")
            q2_arm_cred += int(by_key[(cid, "ARM")]["final_credible_delivery_42"] == "True")
            q2_base_at42 += int(by_key[(cid, "BASE")]["at42"] == "True")
            q2_base_cred += int(by_key[(cid, "BASE")]["final_credible_delivery_42"] == "True")
        else:
            q1_at42 += int(by_key[(cid, "BASE")]["at42"] == "True")
            q1_cred += int(by_key[(cid, "BASE")]["final_credible_delivery_42"] == "True")

    return {
        "rebuilt_from_episodes": True,
        "q1_base_at42": q1_at42,
        "q1_base_credible42": q1_cred,
        "q2_arm_at42": q2_arm_at42,
        "q2_arm_credible42": q2_arm_cred,
        "q2_base_at42": q2_base_at42,
        "q2_base_credible42": q2_base_cred,
    }


def verify_a0_a1_outputs(repo_root: Path) -> dict[str, Any]:
    """Verify reports/r35a/a2_audit/ manifest, SHAs, and every A0 + A1 cross-table invariant."""
    rebuilt = verify_rebuilt_paired_summary(repo_root)
    adir = repo_root / "reports/r35a/a2_audit"
    man_p = adir / "a0_a1_manifest.json"
    if not man_p.is_file():
        raise AssertionError("Missing reports/r35a/a2_audit/a0_a1_manifest.json")
    _check_lf_and_clean(man_p, "reports/r35a/a2_audit/a0_a1_manifest.json")
    man = json.loads(man_p.read_text(encoding="utf-8"))

    if man.get("new_physics_runs") != 0:
        raise AssertionError(f"Expected new_physics_runs == 0, got {man.get('new_physics_runs')}")

    expected_files = (
        "a0_episodes_errata.csv",
        "a0_events_reconstructed.jsonl",
        "a0_events_summary.csv",
        "a0_prefix_raw_audit.csv",
        "a0_prefix_raw_audit.json",
        "a0_anatomy_6runs.csv",
        "a1_budget_cutoffs_1320.csv",
        "a1_anchor_cutoffs.csv",
        "a1_state_intervals.csv",
        "A0_A1_REPORT.md",
    )
    for fn in expected_files:
        fp = adir / fn
        if not fp.is_file():
            raise AssertionError(f"Missing A0/A1 output file: reports/r35a/a2_audit/{fn}")
        _check_lf_and_clean(fp, f"reports/r35a/a2_audit/{fn}")
        actual = sha256_file(fp)
        exp = man["files_sha256"].get(fn)
        if actual != exp:
            raise AssertionError(f"SHA mismatch on {fn}: {actual} != {exp}")

    # Verify source a2_cf files still untouched
    cf_dir = repo_root / "reports/r35a/a2_cf"
    for fn, exp in man["source_a2_cf_files_sha256"].items():
        actual = sha256_file(cf_dir / fn)
        if actual != exp:
            raise AssertionError(f"Source A2-CF file altered: {fn}")

    # 1. A0.1 episodes errata
    with (adir / "a0_episodes_errata.csv").open(encoding="utf-8", newline="") as f:
        err_rows = list(csv.DictReader(f))
    if len(err_rows) != 25:
        raise AssertionError(f"Expected 25 rows in a0_episodes_errata.csv, got {len(err_rows)}")
    wall_vals = {r["true_wall_s"] for r in err_rows}
    if len(wall_vals) < 20:
        raise AssertionError(f"true_wall_s appears duplicated across runs: unique={len(wall_vals)}")
    v5_flips = sum(1 for r in err_rows if r["v5_vs_v4_diff"] != "none")
    if v5_flips != int(man["a0_v5_vs_v4_flip_count"]):
        raise AssertionError("Manifest a0_v5_vs_v4_flip_count mismatch vs CSV")
    short_hold_at42_diffs = [
        r["run_id"]
        for r in err_rows
        if r["v5_at42"] == "NA" and "at42:v5=NA/v3=False" in r["v5_vs_v3_diff"]
    ]
    if len(short_hold_at42_diffs) != 3:
        raise AssertionError(
            f"Expected 3 short-HOLD NA vs v3=False at42 diffs, got {short_hold_at42_diffs}"
        )

    # 2. A0.1 80 reconstructed events
    ev80 = [
        json.loads(ln)
        for ln in (adir / "a0_events_reconstructed.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    if len(ev80) != 80:
        raise AssertionError(f"Expected 80 reconstructed events, got {len(ev80)}")
    for e in ev80:
        if not e.get("decision_tick_phase") or e.get("phase_enter_tick") is None:
            raise AssertionError(f"Missing reconstructed phase/enter_tick on {e}")
        if e["request_provenance"] == "none_pure_fsm_decision_noop_at_tick":
            if e["request_id"] is not None or e["epoch"] is not None:
                raise AssertionError(f"Pure FSM decision must leave request_id/epoch null: {e}")

    # 3. A0.2 raw prefix & parity audit
    with (adir / "a0_prefix_raw_audit.csv").open(encoding="utf-8", newline="") as f:
        pref_rows = list(csv.DictReader(f))
    if len(pref_rows) != 25:
        raise AssertionError(f"Expected 25 rows in a0_prefix_raw_audit.csv, got {len(pref_rows)}")
    for pr in pref_rows:
        for col in (
            "states_pre_exact",
            "ticks_pre_exact",
            "events_pre_exact",
            "used_ids_pre_set_exact",
            "disturbance_log_exact",
            "intra_plant_11blocks_raw_exact",
            "agent_immutable_snapshot_exact",
        ):
            if pr[col] != "True":
                raise AssertionError(f"Raw prefix check {col} failed on {pr['run_id']}")

    # 4. A0.4 6-run anatomy
    with (adir / "a0_anatomy_6runs.csv").open(encoding="utf-8", newline="") as f:
        anat_rows = list(csv.DictReader(f))
    if [r["run_id"] for r in anat_rows] != [
        "A2CF_13_ARM",
        "A2CF_04_BASE",
        "A2CF_13_BASE",
        "A2CF_21_BASE",
        "A2CF_03_ARM",
        "A2CF_03_BASE",
    ]:
        raise AssertionError(f"Unexpected 6-run anatomy order: {[r['run_id'] for r in anat_rows]}")

    # 5. A1 1320 cutoffs & 11 state intervals
    with (adir / "a1_budget_cutoffs_1320.csv").open(encoding="utf-8", newline="") as f:
        c1320 = list(csv.DictReader(f))
    if len(c1320) != 1320:
        raise AssertionError(f"Expected exactly 1320 A1 cutoff rows, got {len(c1320)}")
    unique_runs = {r["run_id"] for r in c1320}
    if len(unique_runs) != 11:
        raise AssertionError(f"Expected 11 deduplicated active recoveries, got {len(unique_runs)}")
    with (adir / "a1_state_intervals.csv").open(encoding="utf-8", newline="") as f:
        intv_rows = list(csv.DictReader(f))
    if len(intv_rows) != 11:
        raise AssertionError(f"Expected 11 state interval rows, got {len(intv_rows)}")

    return {
        "rebuilt_paired": rebuilt,
        "a0_v5_vs_v4_flips": v5_flips,
        "short_hold_at42_diffs": len(short_hold_at42_diffs),
        "reconstructed_decisions": len(ev80),
        "a1_cutoff_rows": len(c1320),
        "a1_dedup_active_runs": len(unique_runs),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify R35-A2-CF A0+A1 Audit & Rebuilt Summaries")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args()
    res = verify_a0_a1_outputs(args.repo_root)
    rp = res["rebuilt_paired"]
    print(
        f"A0+A1 AUDIT VERIFIED: rebuilt_from_episodes=True "
        f"Q1(BASE at42={rp['q1_base_at42']}/3 cred={rp['q1_base_credible42']}/3) "
        f"Q2(ARM at42={rp['q2_arm_at42']}/4 cred={rp['q2_arm_credible42']}/4, "
        f"BASE at42={rp['q2_base_at42']}/4 cred={rp['q2_base_credible42']}/4) "
        f"v5_flips={res['a0_v5_vs_v4_flips']} decisions={res['reconstructed_decisions']} "
        f"a1_cutoffs={res['a1_cutoff_rows']} ({res['a1_dedup_active_runs']} dedup runs / 7 states)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
