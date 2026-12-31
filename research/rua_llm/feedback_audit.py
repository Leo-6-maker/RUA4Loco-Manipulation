"""Audit archived evidence projections only. No task receipts, model or dynamics replay."""

import csv
import json
from collections import Counter
from pathlib import Path

from rua.agents.mobile_feedback import feedback

LEDGERS = Path(__file__).resolve().parents[2] / "reports/r42b/ledgers"
FLAGS = {"0": False, "1": True, "NA": None}


def audit():
    """Withhold live receipts, then compare the evidence intersection to the published J."""
    seen = set()
    counts = Counter()
    by_stage = {}
    for stage in "SCXDL":
        grouped = Counter()
        with (LEDGERS / f"{stage}.csv").open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                key = row["run_id"]
                if not key or key in seen or row["stage"] != stage:
                    raise ValueError("invalid ledger identity")
                seen.add(key)
                view = dict(status="unknown", complete=False)
                if row["integrity_fault"] == "0" and row["safety_stop"] == "0":
                    for field in ("at42", "measured_exit42", "full_acceptance"):
                        view[field] = FLAGS[row[field]]
                else:
                    counts["withheld"] += 1
                result = feedback(view)
                flags = result["evidence"]
                group = "/".join(flags[k] for k in ("delivery", "withdrawal", "acceptance"))
                grouped[group] += 1
                counts["rows"] += 1
                counts["raw_at42"] += row["at42"] == "1"
                counts["public_at42"] += flags["delivery"] == "yes"
                counts["triple_positive"] += group == "yes/yes/yes"
                if int(group == "yes/yes/yes") != int(row["J"]):
                    raise ValueError(f"evidence intersection mismatch: {key}")
                if result["next_action"] != "reconcile" or result["diagnostic"] == "complete":
                    raise ValueError(f"live advice without a receipt: {key}")
        by_stage[stage] = dict(grouped)
    if len(seen) != 251:
        raise ValueError("incomplete R42-B ledger set")
    return {
        "scope": "archived flags only, no live receipts",
        "counts": dict(counts),
        "delivery/withdrawal/acceptance": by_stage,
    }


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2, sort_keys=True))
