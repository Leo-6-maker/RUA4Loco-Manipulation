"""Pure-Stdlib Offline Verifier for `reports/r35a/errata_v2/`."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]


def verify_errata_v2(*, repo_root: Path = DEFAULT_REPO_ROOT, quiet: bool = False) -> dict[str, Any]:
    edir = repo_root / "reports/r35a/errata_v2"
    m = json.loads((edir / "errata_v2_manifest.json").read_text(encoding="utf-8"))
    for fname, expected in m["files_sha256"].items():
        raw = (edir / fname).read_bytes()
        assert b"\r" not in raw, f"CR byte found in errata_v2/{fname}"
        actual = hashlib.sha256(raw).hexdigest()
        assert actual == expected, f"SHA mismatch on errata_v2/{fname}: {actual} != {expected}"

    bf = list(
        csv.DictReader((edir / "a2_historical_body_frame.csv").open(encoding="utf-8", newline=""))
    )
    assert len(bf) == 6
    by_ck = {r["case_key"]: r for r in bf}
    # Confirm F2 s5 origin 5800 / rec_step 19425 and F3 s5 true body dy > 165 mm
    assert int(by_ck["D34_F2_borderline_offset_nudge_s5"]["origin_step"]) == 5800
    assert int(by_ck["D34_F2_borderline_offset_nudge_s5"]["rec_step"]) == 19425
    assert float(by_ck["D34_F3_far_misalign_A_gust_s5"]["true_body_abs_dy_mm"]) > 165.0
    assert all(r["dev_only_not_confirmatory"] == "True" for r in bf)

    fsm = list(csv.DictReader((edir / "fsm_snapshot_audit.csv").open(encoding="utf-8", newline="")))
    assert len(fsm) == 52
    assert all(r["status"] == "reconstructed" for r in fsm)
    assert all(r["reconstructed_matches_captured"] == "True" for r in fsm)
    assert all(r["reconstructed_matches_orig_h1"] == "True" for r in fsm)

    paths = list(
        csv.DictReader((edir / "unrounded_paths_and_hold_z.csv").open(encoding="utf-8", newline=""))
    )
    assert len(paths) == 15
    nat_sum = sum(float(r["natural_minus_hold_m_unrounded"]) for r in paths)
    forced_sum = sum(float(r["base_minus_hold_m_unrounded"]) for r in paths)
    assert abs(nat_sum - 2.784825) < 1e-6
    assert abs(forced_sum - 4.389823) < 1e-6
    assert sum(int(r["orig_b1_post4200_active_cmds"]) for r in paths) == 44

    rs3 = list(csv.DictReader((edir / "rescore_v3.csv").open(encoding="utf-8", newline="")))
    assert len(rs3) == 75
    exec3 = [r for r in rs3 if not r["terminal_reason"].startswith("ineligible:")]
    assert len(exec3) == 67
    assert all(r["integrity_ok"] == "True" for r in exec3)
    assert all(r["full_acceptance_42"] == "False" for r in exec3)

    if not quiet:
        print(
            "Errata v2 verified: 6 body-frame historical rows (F2 s5=5800/19425, F3 s5 body dy>165mm), "
            "52/52 FSM reconstructed exact, unrounded paths (natural=2.784825m, forced=4.389823m), "
            "67/67 causal rescore_v3 OK."
        )
    return {"bf": len(bf), "fsm": len(fsm), "paths": len(paths), "rescore_v3": len(exec3)}


def main() -> int:
    try:
        verify_errata_v2()
    except Exception as exc:
        print(f"Errata v2 verification FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
