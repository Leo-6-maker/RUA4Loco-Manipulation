"""Pure-stdlib independent verifier for R35-A2 A-PRE lock and A2-S prefix screening outputs.

Run safely in any clean git checkout (no third-party packages required):
  python3 -I -B research/r35a/a2/verify_a2_screen.py [--repo-root PATH] [--require-screen]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

EXPECTED_CELLS = ("T1_in", "T1_out", "T2_in", "T2_out", "T3_in", "T3_out")
TICK_BINS = {
    "T1": (3001, 3120),
    "T2": (2801, 3000),
    "T3": (2651, 2800),
}
PRIVATE_PATH_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _check_lf_and_no_private_paths(path: Path, rel: str) -> None:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssertionError(f"CRLF byte found in {rel}")
    text = raw.decode("utf-8")
    for marker in PRIVATE_PATH_MARKERS:
        if marker in text:
            raise AssertionError(f"Private host path marker {marker!r} leaked in {rel}")


def verify_a_pre_lock(repo_root: Path) -> dict:
    """Verify 7-file A2 proposal lock + A-PRE screen lock manifest strictly inside repo_root."""
    # 1. Verify original 7-file A2 proposal lock
    prop_manifest_p = repo_root / "research/r35a/a2_lock_manifest.json"
    if not prop_manifest_p.is_file():
        raise AssertionError("Missing research/r35a/a2_lock_manifest.json")
    prop_doc = json.loads(prop_manifest_p.read_text(encoding="utf-8"))
    for rel, expected in prop_doc["locked_files_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise AssertionError(f"Missing A2 proposal locked file: {rel}")
        actual = sha256_file(fp)
        if actual != expected:
            raise AssertionError(f"A2 proposal SHA mismatch on {rel}: {actual} != {expected}")

    # 2. Verify A-PRE screen lock manifest
    lm_p = repo_root / "research/r35a/a2/a2_screen_lock_manifest.json"
    if not lm_p.is_file():
        raise AssertionError("Missing research/r35a/a2/a2_screen_lock_manifest.json")
    _check_lf_and_no_private_paths(lm_p, "research/r35a/a2/a2_screen_lock_manifest.json")
    lm = json.loads(lm_p.read_text(encoding="utf-8"))
    if len(lm.get("binary_sha256", "")) != 64:
        raise AssertionError("Invalid binary_sha256 in a2_screen_lock_manifest.json")
    for rel, expected in lm["locked_files_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise AssertionError(f"Missing A-PRE locked file: {rel}")
        _check_lf_and_no_private_paths(fp, rel)
        actual = sha256_file(fp)
        if actual != expected:
            raise AssertionError(f"A-PRE locked file SHA mismatch on {rel}: {actual} != {expected}")
    if (
        lm["plant35a_a2_cpp_sha256"]
        != lm["locked_files_sha256"]["research/r35a/a2/plant35a_a2.cpp"]
    ):
        raise AssertionError("plant35a_a2_cpp_sha256 disagrees with locked_files_sha256")
    if (
        lm["solver35a_cpp_sha256"]
        != lm["locked_files_sha256"]["research/r35a/testbed/solver35a.cpp"]
    ):
        raise AssertionError("solver35a_cpp_sha256 disagrees with locked_files_sha256")
    return lm


def verify_a2_screen_reports(repo_root: Path, lm: dict) -> dict:
    """Verify sealed A2-S prefix screening outputs under reports/r35a/a2_screen/."""
    rdir = repo_root / "reports/r35a/a2_screen"
    man_p = rdir / "a2_screen_manifest.json"
    csv_p = rdir / "a2_prefix_screen.csv"
    dist_p = rdir / "a2_disturbance_telemetry.csv"
    adm_p = rdir / "a2_admitted_states.json"
    rep_p = rdir / "A2_SCREEN_REPORT.md"

    for p in (man_p, csv_p, dist_p, adm_p, rep_p):
        if not p.is_file():
            raise AssertionError(f"Missing A2-S output file: {p.relative_to(repo_root)}")
        _check_lf_and_no_private_paths(p, str(p.relative_to(repo_root)))

    man = json.loads(man_p.read_text(encoding="utf-8"))
    if man.get("counterfactual_42_cells_executed") is not False:
        raise AssertionError("A2-S manifest must certify counterfactual_42_cells_executed == False")
    if man["binary_sha256"] != lm["binary_sha256"]:
        raise AssertionError("A2-S manifest binary_sha256 mismatch vs A-PRE lock manifest")
    if man["a2_screen_lock_manifest_sha256"] != sha256_file(
        repo_root / "research/r35a/a2/a2_screen_lock_manifest.json"
    ):
        raise AssertionError("A2-S manifest a2_screen_lock_manifest_sha256 mismatch")

    for fname, expected in man["files_sha256"].items():
        actual = sha256_file(rdir / fname)
        if actual != expected:
            raise AssertionError(f"A2-S output SHA mismatch on {fname}: {actual} != {expected}")

    # Independent recount from a2_prefix_screen.csv + a2_candidates.json
    cand_doc = json.loads(
        (repo_root / "research/r35a/a2_candidates.json").read_text(encoding="utf-8")
    )
    cand_ids = [c["candidate_id"] for c in cand_doc["candidates"]]
    with csv_p.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 36:
        raise AssertionError(f"Expected 36 rows in a2_prefix_screen.csv, got {len(rows)}")
    if [r["candidate_id"] for r in rows] != cand_ids:
        raise AssertionError(
            "Candidate IDs/order in a2_prefix_screen.csv deviate from locked a2_candidates.json"
        )

    recount_quotas = {c: 0 for c in EXPECTED_CELLS}
    recount_admitted: list[str] = []
    scanned_count = 0
    seen_unscanned = False

    for r in rows:
        scanned = r["scanned"] == "True"
        admitted = r["admitted"] == "True"
        if scanned:
            if seen_unscanned:
                raise AssertionError(
                    "Scanned candidate appears after early-stop unscanned candidate!"
                )
            scanned_count += 1
            if admitted:
                cell = r["true_stratum_cell"]
                if cell not in recount_quotas:
                    raise AssertionError(f"Invalid admitted cell {cell!r} on {r['candidate_id']}")
                if r["yaw_only_mismatch"] == "True":
                    raise AssertionError(
                        f"yaw_only_mismatch admitted to cell on {r['candidate_id']}"
                    )
                if r["eligible_for_a2"] != "True":
                    raise AssertionError(f"Ineligible candidate admitted on {r['candidate_id']}")
                ft = int(r["first_decision_tick"])
                t_bin = cell.split("_", 1)[0]
                lo, hi = TICK_BINS[t_bin]
                if not (lo <= ft <= hi):
                    raise AssertionError(
                        f"{r['candidate_id']} tick {ft} outside closed interval {t_bin}=[{lo},{hi}]"
                    )
                if (
                    len(r["prefix_sha256"]) != 64
                    or len(r["fsm_snapshot_sha256"]) != 64
                    or len(r["plant_all_blocks_sha256"]) != 64
                ):
                    raise AssertionError(
                        f"Missing 64-hex snapshot digests on admitted {r['candidate_id']}"
                    )
                recount_quotas[cell] += 1
                if recount_quotas[cell] > 2:
                    raise AssertionError(f"Quota > 2 in cell {cell}")
                recount_admitted.append(r["candidate_id"])
        else:
            seen_unscanned = True
            if not all(v == 2 for v in recount_quotas.values()):
                raise AssertionError(
                    f"Candidate {r['candidate_id']} left unscanned before all 6 cells reached 2/2: {recount_quotas}"
                )
            if admitted:
                raise AssertionError(f"Unscanned candidate marked admitted: {r['candidate_id']}")

    adm = json.loads(adm_p.read_text(encoding="utf-8"))
    if adm.get("counterfactual_42_cells_executed") is not False:
        raise AssertionError(
            "a2_admitted_states.json must certify counterfactual_42_cells_executed == False"
        )
    if adm["scanned_count"] != scanned_count or man["scanned_count"] != scanned_count:
        raise AssertionError("scanned_count mismatch across CSV/admitted/manifest")
    if adm["cell_quotas_achieved"] != recount_quotas or man["cell_quotas"] != recount_quotas:
        raise AssertionError("cell_quotas mismatch across CSV/admitted/manifest")
    if [a["candidate_id"] for a in adm["admitted_states"]] != recount_admitted:
        raise AssertionError("admitted_states list disagrees with a2_prefix_screen.csv")
    if adm["max_next_stage_branches"] > 42:
        raise AssertionError(f"Planned branches {adm['max_next_stage_branches']} exceeds 42 cap!")

    return {
        "scanned_count": scanned_count,
        "admitted_count": len(recount_admitted),
        "cell_quotas": recount_quotas,
        "max_next_stage_branches": adm["max_next_stage_branches"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify R35-A2 A-PRE lock and A2-S screening outputs"
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument(
        "--require-screen",
        action="store_true",
        help="Fail if reports/r35a/a2_screen/ outputs are not yet present",
    )
    args = parser.parse_args()

    lm = verify_a_pre_lock(args.repo_root)
    print(
        f"A-PRE lock VERIFIED ({len(lm['locked_files_sha256'])} files + "
        f"binary={lm['binary_sha256'][:16]}...)"
    )

    rdir = args.repo_root / "reports/r35a/a2_screen"
    if (rdir / "a2_screen_manifest.json").is_file() or args.require_screen:
        res = verify_a2_screen_reports(args.repo_root, lm)
        print(
            f"A2-S screen reports VERIFIED: scanned={res['scanned_count']}/36 "
            f"admitted={res['admitted_count']}/12 quotas={res['cell_quotas']} "
            f"max_next_branches={res['max_next_stage_branches']}"
        )
    else:
        print("A2-S screen reports not yet present (A-PRE pre-launch verification passed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
