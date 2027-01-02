from dataclasses import replace

import pytest

from research.r47c.dialogue import CASES, example, scripted, turn
from research.r47c.host import Host, sample
from research.r47c.selector import select
from rua.agents.mobile_planner import MobilePlanner
from rua.agents.mobile_tools import Assignment, MobileTools
from rua.harness.mobile import MobileRequest


def test_scripted():
    results = {name: example(name) for name in CASES}
    for name, r in results.items():
        assert r["evidence_kind"] == "synthetic"
        assert r["starts"] == int(name not in ("clarify", "unauthorized", "primitive"))
        assert r["terminal"]["complete"] is (name == "positive")
        assert r["terminal"].get("reason") != "host_error"
    assert results["placed_only"]["outcome"] == "placed_only"
    assert results["protected"]["outcome"] == "safety"
    assert results["failure"]["outcome"] == "failed"
    assert results["duplicate"]["turns"][1]["duplicate"]
    assert results["status"]["turns"][1]["outcome"] == "pending"
    for name in ("expired", "missing", "lost_receipt", "no_settlement", "fault"):
        assert results[name]["outcome"] == "unknown"
    for name in ("cancel", "replace"):
        events = [e["event"] for e in results[name]["events"]]
        assert results[name]["turns"][1]["status"] == "cancel_requested"
        assert events.index("fence_requested") < events.index("stop") < events.index("retired")
        assert "accepted_in_memory" not in events[events.index("fence_requested") :]
        assert results[name]["outcome"] == "cancelled"
    assert results["replace"]["turns"][1]["pending_review"] == "other"


def test_public_flow():
    row = example()
    events = row["events"]
    proposals = [e for e in events if e["event"] == "proposed"]
    assert [p["route"] for p in proposals] == ["carry", "arm_recovery"]
    assert [e["version"] for e in events if e["event"] == "accepted_in_memory"] == [1, 2]
    assert [e["tick"] for e in events if e["event"] == "feedback"] == [881, 2871]
    assert events[-3]["claim"] == 4100 and not row["terminal"]["complete"]
    assert events[-2]["event"] == "sealed" and events[-1]["same_attempt"]
    assert [e["tick"] for e in events if e["event"] == "discard_uncommitted_goal"] == [1060]


def test_recheck():
    def stale(menu):
        return select(replace(menu, view=replace(menu.view, goal_version=0)))

    assert example("positive", selector=stale)["outcome"] == "unknown"
    assert not [e for e in example(offer=lambda _: None)["events"] if e["event"] == "proposed"]

    def reused(view):
        return sample(view) if view.goal_version == 1 else None

    assert sum(e["event"] == "accepted_in_memory" for e in example(offer=reused)["events"]) == 1


def test_no_side_effect(tmp_path):
    host = Host(tmp_path / "result", "positive")
    assignment = Assignment(MobileRequest("mission", goal_xy=(0.425, 1.18)))
    prepared = host.prepare(assignment)
    assert not host.dest.exists() and not host.starts
    assert prepared.task.request is assignment.request
    assert prepared.run_and_settle().receipt.verified
    with pytest.raises(RuntimeError):
        prepared.run_and_settle()
    assert host.starts == 1


def test_scope_and_late_model(tmp_path):
    host = Host(tmp_path / "result", "positive")
    tools = MobileTools(
        {"far": MobileRequest("m", goal_xy=(0.425, 1.18))},
        host.prepare,
        mode="demo",
        allow_submit=True,
    )
    p = MobilePlanner(tools)
    with pytest.raises(ValueError):
        turn(p, "桌外", scripted("deliver", "foreign", ""))
    t = p.begin("送到远槽")
    assert "attempt_id" not in t.payload and "session" not in t.payload
    decision = t.infer(scripted("deliver", "far", ""))
    p.begin("等一下")
    with pytest.raises(ValueError):
        p.apply(t, decision)
    assert host.starts == 0


def test_false_positive_without_binding_or_replan(tmp_path):
    from research.r47c import scoring
    from rua.harness.mobile import TaskResult

    for limited in (lambda v: None, lambda v: sample(v) if v.goal_version == 1 else None):
        event = example("positive", offer=limited)
        assert event["outcome"] == "unknown" and event["terminal"]["at42"] is None

    host = Host(tmp_path / "out", "positive")
    req = MobileRequest("same", goal_xy=(0.425, 1.18))
    for wrong in (replace(req, max_retries=0), MobileRequest("other")):
        with pytest.raises(ValueError):
            host.prepare(Assignment(wrong))
    old, new = Assignment(req), Assignment(req)
    task = host.prepare(old).task
    assert task.run().status == "unknown" and not host.events and host.starts == 0
    digest = scoring.seal_synthetic(host.dest, new, at42=True, measured_exit42=True)
    old_receipt = TaskResult("same", "verified", "delivery", 4100, True)
    for foreign in (old_receipt, scoring.AttemptReceipt(old, old_receipt)):
        result = scoring.settle_synthetic(host.dest, digest, new, foreign, full_acceptance=True)
        assert result.integrity_fault and result.at42 is None
