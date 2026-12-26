"""Emit the synthetic abnormal-outcome table via actual grade.finish calls."""

import csv
import runpy
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]


def lost(task):
    if not task.reconcile().verified:
        raise ValueError("expected independently verified result")
    raise TimeoutError("no caller acknowledgement")


def run():
    module = runpy.run_path(str(Path(__file__).with_name("test_grade.py")))
    grade = module["g"]
    cases = module["test_matrix"].pytestmark[0].args[1]
    writer = None
    for name, primary, full, stop in [*cases, ("lost_ack", True, None, True)]:
        with tempfile.TemporaryDirectory() as tmp:
            if name == "lost_ack":
                with patch.object(grade, "_receive", lost):
                    _, cell, result = module["trial"](Path(tmp), "delivered")
            else:
                _, cell, result = module["trial"](Path(tmp), name)
        out, row = result["outcome"], result["row"]
        assert (row["at42"], out["full_acceptance"], result["stop_review"]) == (primary, full, stop)
        total = grade.aggregate([row])["arms"][cell["arm"]]
        line = dict(
            case=name,
            physical=result["physical"]["at42"],
            counted=row["at42"],
            assigned=total["assigned"],
            credit=total["successes"],
            execution_missing=result["execution_missing"],
            **{
                k: out[k]
                for k in (
                    "credible_claim",
                    "eligible_for_acceptance",
                    "committed",
                    "published",
                    "restart_verified",
                    "caller_received",
                    "full_acceptance",
                    "false_public",
                )
            },
            stop_review=result["stop_review"],
        )
        if writer is None:
            writer = csv.DictWriter(sys.stdout, list(line), lineterminator="\n")
            writer.writeheader()
        writer.writerow({k: v if v is not None else "NA" for k, v in line.items()})


if __name__ == "__main__":
    run()
