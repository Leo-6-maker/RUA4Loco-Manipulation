"""Pure-Stdlib Independent Verifier for R35-A2 T1-S2 Pre-Launch Lock & 16-Cell Prefix Results.

Run from repo root with zero native dependencies:
  `python3 -I -B research/r35a/t1_s2/verify_t1_s2.py`
  `python3 -I -B research/r35a/t1_s2/verify_t1_s2.py --require-results`
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

EXPECTED_T1_S2_MATRIX_SHA256 = "c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef"
EXPECTED_TESTBED_SHA256 = "c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a"
PRIVATE_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _check_lf_and_clean(path: Path, label: str) -> None:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssertionError(f"CRLF detected in {label}")
    for m in PRIVATE_MARKERS:
        if m.encode("utf-8") in raw:
            raise AssertionError(f"Private path {m!r} leaked in {label}")


def verify_t1_s2_lock(repo_root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    t1_dir = repo_root / "research/r35a/t1_s2"
    lm_p = t1_dir / "t1_s2_lock_manifest.json"
    mat_p = t1_dir / "t1_s2_matrix.json"
    if not lm_p.is_file() or not mat_p.is_file():
        raise AssertionError("Missing T1-S2 lock manifest or matrix")
    _check_lf_and_clean(lm_p, "research/r35a/t1_s2/t1_s2_lock_manifest.json")
    _check_lf_and_clean(mat_p, "research/r35a/t1_s2/t1_s2_matrix.json")

    actual_mat_sha = sha256_file(mat_p)
    if actual_mat_sha != EXPECTED_T1_S2_MATRIX_SHA256:
        raise AssertionError(
            f"T1-S2 matrix SHA mismatch: {actual_mat_sha} != {EXPECTED_T1_S2_MATRIX_SHA256}"
        )

    lm = json.loads(lm_p.read_text(encoding="utf-8"))
    mat = json.loads(mat_p.read_text(encoding="utf-8"))
    if lm.get("binary_sha256") != EXPECTED_TESTBED_SHA256:
        raise AssertionError("Locked binary_sha256 mismatch")
    if lm.get("matrix_sha256") != EXPECTED_T1_S2_MATRIX_SHA256:
        raise AssertionError("Lock manifest matrix_sha256 mismatch")
    if (
        lm.get("max_prefix_starts") != 16
        or lm.get("reruns") != 0
        or lm.get("counterfactual_starts") != 0
    ):
        raise AssertionError("Lock manifest budget limits violated")

    for rel, expected in lm["locked_files_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise AssertionError(f"Missing locked file: {rel}")
        if rel.startswith("research/r35a/t1_s2/") or rel.startswith("tests/r35a/test_t1_s2"):
            _check_lf_and_clean(fp, rel)
        elif b"\r" in fp.read_bytes():
            raise AssertionError(f"CRLF detected in {rel}")
        if sha256_file(fp) != expected:
            raise AssertionError(f"Locked file SHA mismatch on {rel}")

    # Independently check 4-block balance across q=0,1,2,3
    cells = mat["cells"]
    if len(cells) != 16:
        raise AssertionError(f"Expected 16 cells, got {len(cells)}")
    qs = set()
    for idx, c in enumerate(cells, 1):
        if int(c["rank"]) != idx or c["candidate_id"] != f"T1S2_{idx:02d}":
            raise AssertionError(f"Rank/ID order mismatch at {idx}")
        q = (int(c["phase"]) - int(c["shift"])) % 4
        if q != int(c["relative_rl_phase"]):
            raise AssertionError(f"Relative RL phase mismatch on {c['candidate_id']}")
        if int(c["origin_step"]) != (2300 + int(c["shift"])) * 5 // 2:
            raise AssertionError(f"origin_step mismatch on {c['candidate_id']}")
        qs.add(q)
    if qs != {0, 1, 2, 3}:
        raise AssertionError(f"Expected balanced q={{0,1,2,3}}, got {qs}")

    return lm, mat


def verify_t1_s2_results(
    repo_root: Path, lm: dict[str, Any], mat: dict[str, Any]
) -> dict[str, Any]:
    rdir = repo_root / "reports/r35a/t1_s2"
    man_p = rdir / "t1_s2_manifest.json"
    if not man_p.is_file():
        raise AssertionError("Missing reports/r35a/t1_s2/t1_s2_manifest.json")
    _check_lf_and_clean(man_p, "reports/r35a/t1_s2/t1_s2_manifest.json")
    man = json.loads(man_p.read_text(encoding="utf-8"))

    if man["reruns"] != 0 or man["counterfactual_starts"] != 0:
        raise AssertionError("Reruns or counterfactual branches detected in T1-S2 results!")
    if man["t1_s2_matrix_sha256"] != EXPECTED_T1_S2_MATRIX_SHA256:
        raise AssertionError("Results manifest matrix SHA mismatch")
    if man["binary_sha256"] != lm["binary_sha256"]:
        raise AssertionError("Results manifest binary SHA mismatch")

    for fn, exp in man["files_sha256"].items():
        fp = rdir / fn
        if not fp.is_file():
            raise AssertionError(f"Missing result file: reports/r35a/t1_s2/{fn}")
        _check_lf_and_clean(fp, f"reports/r35a/t1_s2/{fn}")
        if sha256_file(fp) != exp:
            raise AssertionError(f"SHA mismatch on {fn}")

    with (rdir / "t1_s2_prefix_screen.csv").open(encoding="utf-8", newline="") as f:
        srows = list(csv.DictReader(f))
    with (rdir / "t1_s2_below10_8_watchlist.csv").open(encoding="utf-8", newline="") as f:
        wrows = list(csv.DictReader(f))
    sel = json.loads((rdir / "t1_s2_candidates_selected.json").read_text(encoding="utf-8"))

    if len(srows) != int(man["executed_cells"]):
        raise AssertionError("Manifest executed_cells mismatch vs CSV row count")
    if len(srows) > 16:
        raise AssertionError(f"Exceeded max 16 starts: {len(srows)}")

    # Rebuild T1 qualification, distinct-block selection, and <10.8s watchlist from per-row CSV!
    rebuilt_in: list[str] = []
    rebuilt_out: list[str] = []
    used_in_blk: set[int] = set()
    used_out_blk: set[int] = set()
    rebuilt_watch: list[str] = []

    for r, c in zip(srows, mat["cells"][: len(srows)], strict=True):
        if r["candidate_id"] != c["candidate_id"] or int(r["rank"]) != int(c["rank"]):
            raise AssertionError(f"Order mismatch on {r['candidate_id']}")
        ft = int(r["fork_tick"]) if r["fork_tick"] != "" else None
        qual = r["qualified_for_t1"] == "True"
        watch = r["below_10_8_watchlist"] == "True"
        if qual:
            if ft is None or not (3001 <= ft <= 3120):
                raise AssertionError(
                    f"Out-of-bounds fork_tick={ft} marked qualified on {r['candidate_id']}"
                )
            blk = int(r["block"])
            if r["t1_stratum"] == "T1_in":
                if len(rebuilt_in) < 2 and blk not in used_in_blk:
                    rebuilt_in.append(r["candidate_id"])
                    used_in_blk.add(blk)
            elif r["t1_stratum"] == "T1_out":
                if len(rebuilt_out) < 2 and blk not in used_out_blk:
                    rebuilt_out.append(r["candidate_id"])
                    used_out_blk.add(blk)
            else:
                raise AssertionError(f"Qualified row has invalid stratum {r['t1_stratum']}")
        if watch:
            if ft is None or ft <= 3120 or qual:
                raise AssertionError(
                    f"Invalid below_10_8 watchlist entry: {r['candidate_id']} ft={ft}"
                )
            rebuilt_watch.append(r["candidate_id"])

    if rebuilt_in != sel["selected_T1_in_ids"] or rebuilt_in != man["selected_T1_in_ids"]:
        raise AssertionError(f"Rebuilt T1_in mismatch: {rebuilt_in} vs {sel['selected_T1_in_ids']}")
    if rebuilt_out != sel["selected_T1_out_ids"] or rebuilt_out != man["selected_T1_out_ids"]:
        raise AssertionError(
            f"Rebuilt T1_out mismatch: {rebuilt_out} vs {sel['selected_T1_out_ids']}"
        )
    if (
        rebuilt_watch != [w["candidate_id"] for w in wrows]
        or rebuilt_watch != man["below_10_8_watchlist_ids"]
    ):
        raise AssertionError("Rebuilt below_10_8 watchlist mismatch!")

    return {
        "executed_cells": len(srows),
        "stop_reason": man["stop_reason"],
        "selected_T1_in": rebuilt_in,
        "selected_T1_out": rebuilt_out,
        "watchlist": rebuilt_watch,
        "all_pair_prefixes_exact": man["all_pair_prefixes_exact"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify R35-A2 T1-S2 Lock & Results")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--require-results", action="store_true")
    args = parser.parse_args()

    lm, mat = verify_t1_s2_lock(args.repo_root)
    print(
        f"T1-S2 pre-launch lock & 16-cell matrix VERIFIED "
        f"({len(lm['locked_files_sha256'])} files, 4 blocks / 16 cells, q={{0,1,2,3}}, "
        f"binary={lm['binary_sha256'][:16]}...)"
    )

    if (
        args.repo_root / "reports/r35a/t1_s2/t1_s2_manifest.json"
    ).is_file() or args.require_results:
        res = verify_t1_s2_results(args.repo_root, lm, mat)
        print(
            f"T1-S2 prefix results VERIFIED: executed={res['executed_cells']}/16 "
            f"stop={res['stop_reason']} pair_prefixes_exact={res['all_pair_prefixes_exact']} "
            f"T1_in={res['selected_T1_in']} T1_out={res['selected_T1_out']} "
            f"below10_8_watchlist={res['watchlist']} cf_starts=0"
        )
    else:
        print("T1-S2 prefix results not yet present (pre-launch verification passed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
