import json
from pathlib import Path

from rua.evaluation.sys0 import matched_prefix, task_score
from rua.harness.sys0 import SKILLS, admitted, evidence

CFG = json.loads(Path("configs/experiments/SYS0.json").read_text())["task"]


def test_required_chain():
    gates = dict.fromkeys("ABCD", "PASS")
    assert admitted("stand", gates, 0, "empty")
    assert admitted("open_gripper", gates, 0.09, "empty")
    assert not admitted("close_gripper", gates, 0.101, "empty")
    assert not admitted("close_gripper", gates, 0, "loaded")
    for k in set(SKILLS) - {"stand", "close_gripper", "open_gripper"}:
        assert not admitted(k, gates, 0.01, SKILLS[k].load)
    assert not evidence(True, True, True, None, None)["ready_for_next"]


def test_physical_truth():
    v = dict(
        feet=4,
        safety=False,
        authority=True,
        left=True,
        right=True,
        support=False,
        height_gain=0.021,
        relative=(0, 0, 0),
        speed=0,
        target_error=0,
        retracted=False,
    )
    rows = [dict(v, t=i * 0.01) for i in range(101)]
    assert task_score(rows, CFG)["held"]
    assert task_score(rows, CFG)["status"] == "FAIL"
    rows.extend(
        dict(v, t=i * 0.01, retracted=True, left=False, right=False, support=True, height_gain=0)
        for i in range(101, 203)
    )
    assert task_score(rows, CFG)["status"] == "PASS"
    for change in (
        dict(relative=(0.003, 0, 0)),
        dict(support=True),
        dict(left=False),
        dict(safety=True),
        dict(authority=False),
        dict(feet=3),
    ):
        a = rows.copy()
        a[50] = dict(a[50], **change)
        assert task_score(a, CFG)["status"] == "FAIL"
    assert task_score(rows[:3] + rows[7:], CFG)["status"] == "UNKNOWN"


def test_future_h_pilot():
    arms = {
        k: dict.fromkeys(
            [
                "model",
                "controller",
                "skills",
                "prefix",
                "budget",
                "owner",
                "initial",
                "scorer",
                "perturbation",
            ],
            1,
        )
        for k in ("H0", "H1", "H2")
    }
    arms["H2"]["extra"] = 1
    assert matched_prefix(arms)
    arms["H1"]["extra"] = 1
    assert not matched_prefix(arms)
    arms["H1"]["extra"] = 0
    arms["H0"]["controller"] = 2
    assert not matched_prefix(arms)
