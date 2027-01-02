"""Pure-stdlib independent recount for R46-A7 (zero external dependencies).

Verified under ``python3 -S -B -m research.r46a7.recount``.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = REPO_ROOT / "reports" / "r46a7"
CODE_DIR = REPO_ROOT / "research" / "r46a7"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        r = csv.DictReader(fh)
        return list(r.fieldnames or []), list(r)


def compute_recount() -> dict[str, Any]:
    sc_cols, sc_rows = _read_csv(REPORT_DIR / "source_check.csv")
    sc_sum = json.loads((REPORT_DIR / "source_check_summary.json").read_text(encoding="utf-8"))

    frozen_files = {
        "policy_a62_py": REPO_ROOT / "research" / "r46a_relift" / "policy_a62.py",
        "sync_draft_24cells_csv": REPO_ROOT / "reports" / "r46a_relift" / "sync_draft_24cells.csv",
        "sync_draft_candidates_csv": REPO_ROOT
        / "reports"
        / "r46a_relift"
        / "sync_draft_candidates.csv",
        "scene_two_station_xml": REPO_ROOT
        / "research"
        / "r34"
        / "scenes"
        / "scene_two_station.xml",
    }
    a7_files = {
        "config_py": CODE_DIR / "config.py",
        "verify_sources_py": CODE_DIR / "verify_sources.py",
        "executor_py": CODE_DIR / "executor.py",
        "scorer_py": CODE_DIR / "scorer.py",
        "source_check_csv": REPORT_DIR / "source_check.csv",
    }

    frozen_shas = {k: _sha256(p) for k, p in frozen_files.items()}
    a7_shas = {k: _sha256(p) for k, p in a7_files.items()}
    crlf_counts = {
        k: p.read_bytes().count(b"\r\n") for k, p in {**frozen_files, **a7_files}.items()
    }

    trig = [r for r in sc_rows if r["neg_ctrl_3way_full_12d_ok"] == "NA"]
    negs = [r for r in sc_rows if r["neg_ctrl_3way_full_12d_ok"] != "NA"]

    all_closed = all(
        int(r["hashes_ok"]) == 1
        and int(r["whole_frames_ok"]) == 1
        and int(r["durable_journal_ok"]) == 1
        and int(r["link_event_ok"]) == 1
        and int(r["tail_audit_ok"]) == 1
        and int(r["command_chain_ok"]) == 1
        and int(r["source_eof_ok"]) == 1
        and int(r["in_flight_crossing_f"]) == 0
        and int(r["pre_fork_v_vs_sealed_12d_ok"]) == 1
        and int(r["pre_fork_lh_vs_sealed_12d_ok"]) == 1
        and int(r["fork_v_eq_sealed_12d_ok"]) == 1
        and int(r["fork_zero_pollution_ok"]) == 1
        and r["first_diff"] == "NONE"
        for r in sc_rows
    )
    trig_ok = len(trig) == 10 and all(
        int(r["fork_lh_distinct_from_v_12d"]) == 1 and r["fork_lh_phase"] == "CHECK_ALIGN_B"
        for r in trig
    )
    neg_ok = len(negs) == 2 and all(
        int(r["fork_lh_distinct_from_v_12d"]) == 0 and int(r["neg_ctrl_3way_full_12d_ok"]) == 1
        for r in negs
    )

    return {
        "schema": "rua.r46a7.recount.v1",
        "new_physics_launches": 0,
        "default_launchable": False,
        "frozen_artifacts_sha256": frozen_shas,
        "a7_artifacts_sha256": a7_shas,
        "crlf_counts": crlf_counts,
        "source_check": {
            "rows": len(sc_rows),
            "columns": len(sc_cols),
            "all_12_sources_closed": bool(all_closed and trig_ok and neg_ok),
            "triggered_10_ok": trig_ok,
            "neg_ctrl_2_three_way_ok": neg_ok,
            "eof_classes": dict(sorted(Counter(r["source_eof_class"] for r in sc_rows).items())),
            "total_pre_fork_records": sum(int(r["pre_fork_records"]) for r in sc_rows),
            "first_diffs": [
                {"candidate_id": r["candidate_id"], "first_diff": r["first_diff"]}
                for r in sc_rows
                if r["first_diff"] != "NONE"
            ],
            "summary_json_matches": (
                sc_sum["source_check_csv_sha256"] == a7_shas["source_check_csv"]
                and sc_sum["all_12_sources_closed"] == bool(all_closed and trig_ok and neg_ok)
            ),
        },
    }


def main() -> None:
    print(json.dumps(compute_recount(), indent=2))


if __name__ == "__main__":
    main()
