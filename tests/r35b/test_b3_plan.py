import json
import runpy
from pathlib import Path

import pytest

B3 = runpy.run_path(str(Path(__file__).resolve().parents[2] / "research/r35b/b3/verify.py"))


def test_locked_b3_plan_is_not_a_run():
    summary = B3["verify"]()
    assert summary["cells"] == 24 and summary["pairs"] == 12
    assert summary["R0_first"] == summary["R1_first"] == 6
    assert not summary["approved"] and not summary["physical_starts"]


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "duplicate",
        "split",
        "reverse",
        "new_threshold",
        "start",
        "policy",
        "changed_pair",
        "new_seed",
        "disable",
        "drift",
        "asset",
        "pair_order",
    ],
)
def test_changed_design_fails_closed(case):
    plan = json.loads(B3["PLAN"].read_text())
    rows = plan["cells"]
    if case == "missing":
        del rows[2:4]
    elif case == "duplicate":
        rows[0] = rows[-1]
    elif case == "split":
        rows[1], rows[2] = rows[2], rows[1]
    elif case == "reverse":
        rows.reverse()
    elif case == "new_threshold":
        plan["common"]["capture_age_limit_ms"] = 110
    elif case == "start":
        plan["approved"] = True
    elif case == "policy":
        plan["common"]["provider"] = "H2"
    elif case == "changed_pair":
        rows[-1]["delay_ms"] = 0
    elif case == "new_seed":
        plan["common"]["seed"] = 99
    elif case == "disable":
        plan["common"]["keep_all_original_native_protections"] = False
    elif case == "asset":
        plan["assets"]["testbed34"] = "0" * 64
    elif case == "drift":
        rows[2]["override"] = True
    elif case == "pair_order":
        rows[:4] = rows[2:4] + rows[:2]
    if case in ("split", "pair_order"):
        for i, r in enumerate(rows, 1):
            r["order"] = i
    with pytest.raises(ValueError):
        B3["validate"](plan)
