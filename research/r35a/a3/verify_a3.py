"""Pure-Stdlib Rebuilding Independent Verifier for R35-A3 Lock & 8-Cell Results.

Run from repo root with zero native dependencies:
  `python3 -I -B research/r35a/a3/verify_a3.py`
  `python3 -I -B research/r35a/a3/verify_a3.py --require-results`
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

EXPECTED_APPROVAL_SHA256 = "b513785bd7af2ea9e286e698cacea89175092e896ac30d1b5e70219dfc2760b9"
EXPECTED_TESTBED_SHA256 = "c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a"
EXPECTED_GRANT_ID = "r35-a3-t1-03-05-v1"
PRIVATE_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _check_lf_and_clean(path: Path, label: str, *, check_private: bool = True) -> None:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssertionError(f"CRLF detected in {label}")
    if check_private:
        for m in PRIVATE_MARKERS:
            if m.encode("utf-8") in raw:
                raise AssertionError(f"Private path {m!r} leaked in {label}")


def verify_a3_lock(repo_root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    a3_dir = repo_root / "research/r35a/a3"
    lm_p = a3_dir / "a3_lock_manifest.json"
    app_p = a3_dir / "a3_approval.json"
    if not lm_p.is_file() or not app_p.is_file():
        raise AssertionError("Missing A3 lock manifest or approval copy")
    _check_lf_and_clean(lm_p, "research/r35a/a3/a3_lock_manifest.json")
    _check_lf_and_clean(app_p, "research/r35a/a3/a3_approval.json")

    if sha256_file(app_p) != EXPECTED_APPROVAL_SHA256:
        raise AssertionError("A3 approval raw SHA mismatch")
    lm = json.loads(lm_p.read_text(encoding="utf-8"))
    app = json.loads(app_p.read_text(encoding="utf-8"))

    if lm["grant_id"] != EXPECTED_GRANT_ID or app["grant_id"] != EXPECTED_GRANT_ID:
        raise AssertionError("Grant ID mismatch")
    if lm["binary_sha256"] != EXPECTED_TESTBED_SHA256:
        raise AssertionError("Locked binary_sha256 mismatch")
    if lm["allocated_cells"] != 8 or lm["reruns"] != 0 or lm["additional_screens"] != 0:
        raise AssertionError("A3 lock budget invariants violated")

    for rel, expected in lm["locked_files_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise AssertionError(f"Missing locked file: {rel}")
        check_priv = rel.startswith(("research/r35a/a3/", "tests/r35a/a3/", "reports/r35a/a3/"))
        _check_lf_and_clean(fp, rel, check_private=check_priv)
        if sha256_file(fp) != expected:
            raise AssertionError(f"Locked file SHA mismatch on {rel}")

    pre = json.loads(
        (repo_root / "reports/r35a/a3/prelaunch_a3_audit.json").read_text(encoding="utf-8")
    )
    if pre["a2_cf_25_v6_recheck"]["v6_vs_v5_flip_count"] != 0:
        raise AssertionError("Non-zero v6 flip count on historical A2-CF!")
    if not pre["all_2_states_reverse_plus1_exact"]:
        raise AssertionError("Pre-launch reverse +1 checkpoint verification failed!")
    return lm, app


def verify_a3_results(repo_root: Path, lm: dict[str, Any], app: dict[str, Any]) -> dict[str, Any]:
    rdir = repo_root / "reports/r35a/a3"
    man_p = rdir / "a3_manifest.json"
    if not man_p.is_file():
        raise AssertionError("Missing reports/r35a/a3/a3_manifest.json")
    _check_lf_and_clean(man_p, "reports/r35a/a3/a3_manifest.json")
    man = json.loads(man_p.read_text(encoding="utf-8"))

    if man["grant_id"] != EXPECTED_GRANT_ID or man["approval_sha256"] != EXPECTED_APPROVAL_SHA256:
        raise AssertionError("Results manifest grant/approval mismatch")
    if man["reruns"] != 0 or man["additional_screens"] != 0:
        raise AssertionError("Reruns or additional screens detected!")
    if man["binary_sha256"] != lm["binary_sha256"]:
        raise AssertionError("Results manifest binary_sha256 mismatch")

    for fn, exp in man["files_sha256"].items():
        fp = rdir / fn
        if not fp.is_file():
            raise AssertionError(f"Missing result file: reports/r35a/a3/{fn}")
        _check_lf_and_clean(fp, f"reports/r35a/a3/{fn}")
        if sha256_file(fp) != exp:
            raise AssertionError(f"Result file SHA mismatch on {fn}")

    with (rdir / "episodes_a3.csv").open(encoding="utf-8", newline="") as f:
        ep_rows = list(csv.DictReader(f))
    with (rdir / "paired_2state_summary.csv").open(encoding="utf-8", newline="") as f:
        pair_rows = list(csv.DictReader(f))

    if len(ep_rows) != int(man["executed_cells"]) or len(ep_rows) > 8:
        raise AssertionError("Episode row count mismatch vs manifest / 8-cell limit")
    for e, c in zip(ep_rows, app["cells"][: len(ep_rows)], strict=True):
        if e["run_id"] != c["cell_id"] or e["branch"] != c["branch"]:
            raise AssertionError(f"Execution order mismatch on {e['run_id']}")
        if e["branch"] == "HOLD" and (
            e["primary_phys_delivery_42"] == "True" or e["final_credible_delivery_42"] == "True"
        ):
            raise AssertionError(f"HOLD awarded delivery success on {e['run_id']}!")

    # Rebuild paired_2state_summary.csv cell-by-cell from episodes_a3.csv (rejects summary-only tamper!)
    ep_by_key = {(e["case_key"], e["branch"]): e for e in ep_rows}
    arm_phys = arm_cred = base_phys = base_cred = 0
    for pr in pair_rows:
        cid = pr["candidate_id"]
        for br in ("orig_H1", "ARM", "BASE"):
            e = ep_by_key.get((cid, br))
            exp_p = e["primary_phys_delivery_42"] if e else ""
            exp_c = e["final_credible_delivery_42"] if e else ""
            if pr[f"{br}_phys42"] != exp_p or pr[f"{br}_cred42"] != exp_c:
                raise AssertionError(
                    f"Summary tampering/mismatch on {cid} {br}: "
                    f"summary=({pr[f'{br}_phys42']}, {pr[f'{br}_cred42']}) != rebuilt=({exp_p}, {exp_c})"
                )
        if pr["ARM_phys42"] == "True":
            arm_phys += 1
        if pr["ARM_cred42"] == "True":
            arm_cred += 1
        if pr["BASE_phys42"] == "True":
            base_phys += 1
        if pr["BASE_cred42"] == "True":
            base_cred += 1

    if (arm_phys, arm_cred, base_phys, base_cred) != (
        man["arm_phys42"],
        man["arm_cred42"],
        man["base_phys42"],
        man["base_cred42"],
    ):
        raise AssertionError("Manifest ARM/BASE totals disagree with rebuilt episodes_a3.csv!")

    return {
        "executed_cells": len(ep_rows),
        "stop_reason": man["stop_reason"],
        "all_homology_ok": man["all_homology_ok"],
        "all_parity_ok": man["all_parity_ok"],
        "arm_phys42": arm_phys,
        "arm_cred42": arm_cred,
        "base_phys42": base_phys,
        "base_cred42": base_cred,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify R35-A3 Lock & 8-Cell Results")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--require-results", action="store_true")
    args = parser.parse_args()

    lm, app = verify_a3_lock(args.repo_root)
    print(
        f"A3 pre-launch lock & grant VERIFIED (grant={lm['grant_id']}, "
        f"{len(lm['locked_files_sha256'])} locked files, 2 states / 8 cells, binary={lm['binary_sha256'][:16]}...)"
    )

    if (args.repo_root / "reports/r35a/a3/a3_manifest.json").is_file() or args.require_results:
        res = verify_a3_results(args.repo_root, lm, app)
        print(
            f"A3 8-cell results VERIFIED: executed={res['executed_cells']}/8 "
            f"stop={res['stop_reason']} hom={res['all_homology_ok']} parity={res['all_parity_ok']} "
            f"ARM(phys={res['arm_phys42']}/2 cred={res['arm_cred42']}/2) "
            f"BASE(phys={res['base_phys42']}/2 cred={res['base_cred42']}/2)"
        )
    else:
        print("A3 8-cell results not yet present (pre-launch verification passed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
