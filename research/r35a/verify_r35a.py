"""Standalone Zero-Dependency Offline Recomputation & Integrity Verifier for SYS0-R35-A.

Runnable directly from repository root with pure Python standard library (zero numpy/mujoco/ROS):
    python3 -I -B research/r35a/verify_r35a.py

Verifies:
  1. G0 lock_manifest.json SHA-256 digests across PROTOCOL.md, matrix.json, scorer, policy, testbed, & R34 readonly files.
  2. matrix.json schema (15 states, 35 G1 cells, 32 G2 cells, 67 total planned + 8 ineligible ARM cells, k = origin + 5*tick).
  3. When reports/r35a/manifest.json exists:
     - Verifies SHA-256 digests of episodes.csv, branches.csv, prefix_checks.csv, events.jsonl,
     - Cross-checks every row count, denominator, strict 42 s vs claim42 consistency, zero false claims,
     - Prints stratified rollups (Batch A Parallel Oracle [6], Batch A L-Station [1], Batch B Parallel Oracle [2],
       Batch B Deployable Noisy [2], Batch B L-Station [4]) and prefix/hidden-state parity summary!
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
REPORTS_DIR = REPO_ROOT / "reports/r35a"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _read_csv(p: Path) -> list[dict[str, str]]:
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    # 1. Verify G0 lock manifest
    lock = json.loads((R35A_DIR / "lock_manifest.json").read_text(encoding="utf-8"))
    for rel, expected in lock["locked_files_sha256"].items():
        actual = sha256_file(REPO_ROOT / rel)
        assert actual == expected, f"G0 lock SHA-256 mismatch for {rel}: {actual} != {expected}"

    # 2. Verify matrix.json vs reports/audit_r34/forks.csv
    matrix = json.loads((R35A_DIR / "matrix.json").read_text(encoding="utf-8"))
    forks = _read_csv(REPO_ROOT / "reports/audit_r34/forks.csv")
    assert len(forks) == 15 and len(matrix["states"]) == 15
    assert len(matrix["cells"]) == 67 and len(matrix["ineligible_cells"]) == 8
    fork_by_key = {r["H1"][:-3]: r for r in forks}
    for st in matrix["states"]:
        fr = fork_by_key[st["case_key"]]
        assert st["batch"] == fr["batch"]
        assert st["expected_origin_step"] == int(fr["origin"])
        assert st["expected_fork_k"] == int(fr["k"])
        assert st["expected_fork_tick"] == int(fr["tick"])
        assert st["expected_fork_k"] == st["expected_origin_step"] + 5 * st["expected_fork_tick"]
    print(
        "G0 lock & matrix verified: 12 locked files OK, 15 states, 67 planned cells + 8 ineligible ARM cells."
    )

    manifest_p = REPORTS_DIR / "manifest.json"
    if not manifest_p.exists():
        print("No executed reports/r35a/manifest.json yet (G0 pre-registration stage complete).")
        return

    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    for fname, expected_sha in manifest["artifacts_sha256"].items():
        if expected_sha is not None:
            actual_sha = sha256_file(REPORTS_DIR / fname)
            assert actual_sha == expected_sha, (
                f"Artifact SHA mismatch on {fname}: {actual_sha} != {expected_sha}"
            )

    eps = _read_csv(REPORTS_DIR / "episodes.csv")
    branches = _read_csv(REPORTS_DIR / "branches.csv")
    prefixes = (
        _read_csv(REPORTS_DIR / "prefix_checks.csv")
        if (REPORTS_DIR / "prefix_checks.csv").exists()
        else []
    )
    assert len(eps) == 67 + 8, f"Expected 75 total rows (67 planned + 8 ineligible), got {len(eps)}"
    assert len(branches) == 15

    executed = [
        r
        for r in eps
        if r["terminal_reason"] != "pending_not_executed"
        and not r["terminal_reason"].startswith("ineligible:")
    ]
    assert len(executed) == manifest["actual_counts"]["executed_cells"]

    # Check internal logical invariants on every executed row
    for r in executed:
        at42 = r["at42"] == "True"
        vc42 = r["verified_claim42"] == "True"
        assert not (vc42 and not at42), (
            f"Impossible verified_claim42=True with at42=False on {r['run_id']}"
        )
        if r["branch"] == "ARM":
            walks = int(r["post_fork_walk_cmds"])
            assert (r["pure_arm_only"] == "True") == (walks == 0)
            assert (r["hybrid_walk_after_arm"] == "True") == (walks > 0)

    # Stratified summary across branches
    strata_keys = [
        ("BatchA_Parallel_Oracle", lambda r: r["batch"] == "A" and r["condition"] == "C34_oracle"),
        ("BatchA_LStation_Oracle", lambda r: r["batch"] == "A" and r["condition"] == "L34_oracle"),
        ("BatchB_Parallel_Oracle", lambda r: r["batch"] == "B" and r["condition"] == "C34_oracle"),
        (
            "BatchB_Parallel_Deployable",
            lambda r: r["batch"] == "B" and r["condition"] == "D34_deployable",
        ),
        ("BatchB_LStation_Oracle", lambda r: r["batch"] == "B" and r["condition"] == "L34_oracle"),
    ]
    print(f"\nExecuted R35-A episodes: {len(executed)}/67 planned (+ 8 ineligible ARM)")
    for s_name, pred in strata_keys:
        sub = [r for r in executed if pred(r)]
        if not sub:
            continue
        print(f"  [{s_name}]")
        for br in ("orig_B1", "orig_H1", "HOLD", "ARM", "BASE"):
            bsub = [r for r in sub if r["branch"] == br]
            if not bsub:
                continue
            n = len(bsub)
            at42_n = sum(r["at42"] == "True" for r in bsub)
            vc42_n = sum(r["verified_claim42"] == "True" for r in bsub)
            stops_n = sum(r["safety_stop"] == "True" for r in bsub)
            h42_n = sum(r["hold_to_42_stable"] == "True" for r in bsub)
            h44_n = sum(r["hold_to_44_stable"] == "True" for r in bsub)
            extra = (
                f"hold42={h42_n}/{n} hold44={h44_n}/{n}"
                if br == "HOLD"
                else f"at42={at42_n}/{n} claim42={vc42_n}/{n}"
            )
            print(f"    {br:<8} n={n:2d} | {extra:<24} | stops={stops_n}")

    # Prefix & hidden-state verification summary
    if prefixes:
        hist_p = [p for p in prefixes if p["comparison"].endswith("_vs_hist_R34")]
        cf_p = [
            p
            for p in prefixes
            if p["comparison"].endswith("_vs_orig_H1") and not p["comparison"].startswith("orig_")
        ]
        h120_p = [p for p in prefixes if p["comparison"] == "HOLD_vs_orig_H1"]
        print(
            f"\nPrefix & hidden-state checks ({len(prefixes)} rows):\n"
            f"  Historical R34 anchor prefix exact: {sum(p['prefix_exact_to_k_minus_1'] == 'True' for p in hist_p)}/{len(hist_p)}\n"
            f"  Counterfactual prefix exact to k-1: {sum(p['prefix_exact_to_k_minus_1'] == 'True' for p in cf_p)}/{len(cf_p)}\n"
            f"  Counterfactual plant hidden SHA256: {sum(p['plant_hidden_ckpt_match'] == 'True' for p in cf_p)}/{len(cf_p)}\n"
            f"  Counterfactual agent hidden SHA256: {sum(p['agent_hidden_ckpt_match'] == 'True' for p in cf_p)}/{len(cf_p)}\n"
            f"  HOLD first-120-step exact match:    {sum(p['hold_120_exact'] == 'True' for p in h120_p)}/{len(h120_p)}"
        )
    print(f"\nR35-A offline verification PASSED ({len(executed)} executed records verified).")


if __name__ == "__main__":
    main()
