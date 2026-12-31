"""Semantic decisions, cancellation races and the explicit renewal boundary."""

import json
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest

from rua.agents.mobile_demo import demo_tools, prepare_demo
from rua.agents.mobile_planner import Decision, MobilePlanner
from rua.agents.mobile_tools import MobileTools
from rua.harness.mobile import MobileRequest

ROOT = Path(__file__).resolve().parents[1]
NEAR = Decision("deliver", "b_near")
CHANGE = Decision("replace", "b_far")


def delayed():
    gate = Event()
    goals = {"b_near": MobileRequest("first"), "b_far": MobileRequest("next", goal_xy=(0.6, 1))}

    def prepare(assignment):
        gate.wait(3)
        return prepare_demo(assignment)

    tools = MobileTools(goals, prepare, mode="demo", allow_submit=True)
    return MobilePlanner(tools), tools, gate


def test_clarification_preserves_context_without_start():
    planner = MobilePlanner(demo_tools())
    ask = planner.begin("Carry to B")
    assert planner.apply(ask, Decision("clarify"))["outcome"] == "ready"
    turn = planner.begin("the near slot")
    assert json.loads(turn.payload)["previous_ambiguous_instruction"] == "Carry to B"
    assert "session" not in turn.payload
    assert planner.apply(turn, NEAR)["state"]["status"] == "queued"


def test_late_foreign_and_consumed_model_replies():
    planner = MobilePlanner(demo_tools())
    old = planner.begin("Go near")
    other = planner.begin("Hold off")
    for delayed_turn in (old, replace(other)):
        with pytest.raises(ValueError, match="stale"):
            planner.apply(delayed_turn, NEAR)
    planner.apply(other, Decision("refuse"))
    with pytest.raises(ValueError, match="consumed"):
        planner.apply(other, NEAR)
    assert planner.snapshot()["status"] == "ready"


def test_bad_or_truncated_function_call_cannot_write():
    planner = MobilePlanner(demo_tools())
    turn = planner.begin("go")
    fn = dict(
        name="choose_mobile_action",
        arguments='{"action":"deliver","goal_id":"b_near","outcome":""}',
    )
    msg = dict(role="assistant", tool_calls=[dict(type="function", function=fn)])
    choice = dict(message=msg, finish_reason="length")

    def complete(**kwargs):
        assert not kwargs["parallel_tool_calls"]
        return dict(choices=[choice])

    with pytest.raises(ValueError):
        turn.infer(complete)
    choice["finish_reason"] = "tool_calls"
    assert turn.infer(complete) == NEAR
    fn["arguments"] = '{"action":"report",' + fn["arguments"][1:]
    with pytest.raises(ValueError, match="duplicate"):
        turn.infer(complete)
    assert planner.snapshot()["status"] == "ready"


def test_unknown_evidence_cannot_be_overridden_or_relaunched():
    tools = demo_tools()
    planner = MobilePlanner(tools)
    planner.apply(planner.begin("near"), NEAR)
    assert tools.wait(2)["status"] == "unknown"
    lie = planner.apply(planner.begin("done?"), Decision("report", outcome="complete"))
    assert lie["outcome"] == "unknown" and lie["model_match"] is False
    with pytest.raises(ValueError, match="grant"):
        planner.apply(planner.begin("again"), NEAR)
    with pytest.raises(ValueError, match="active"):
        planner.apply(planner.begin("far"), CHANGE)


def test_stale_cancellation_cannot_affect_another_caller():
    planner, tools, gate = delayed()
    try:
        turn = planner.begin("stop")
        session = tools.call("rua_capabilities", {})["session"]
        tools.call("rua_deliver", dict(session=session, goal_id="b_near"))
        with pytest.raises(ValueError, match="active"):
            planner.apply(turn, Decision("cancel"))
        assert not tools.snapshot()["cancel_requested"]
    finally:
        gate.set()
        tools.wait(2)


def test_change_is_a_proposal_requiring_retirement_and_separate_grant():
    planner, tools, gate = delayed()
    planner.apply(planner.begin("near"), NEAR)
    replacement = planner.begin("switch to far")
    change = planner.apply(replacement, CHANGE)
    assert change["pending_review"] == "b_far"
    assert change["state"]["status"] == "cancel_requested"

    def approve(task_id):
        return planner.approve_replacement(
            replacement.revision, "b_far", task_id=task_id, prepare=prepare_demo
        )

    with pytest.raises(ValueError):
        approve("fresh")
    gate.set()
    assert tools.wait(2)["status"] == "cancelled"
    status = planner.begin("progress?")
    with pytest.raises(ValueError):
        approve("fresh")
    assert planner.apply(status, Decision("report", outcome="cancelled"))["model_match"]
    with pytest.raises(ValueError):
        approve("first")
    fresh = approve("fresh")
    assert fresh.snapshot()["status"] == "ready"
    assert fresh.call("rua_capabilities", {})["goals"][0]["world_xy_m"] == [0.6, 1.0]
    prior = tools.call("rua_capabilities", {})["session"]
    assert fresh.call("rua_deliver", dict(session=prior, goal_id="b_far"))["status"] == "error"
    with pytest.raises(ValueError):
        approve("another")
    with pytest.raises(ValueError, match="unlisted"):
        planner.apply(planner.begin("near"), NEAR)
    planner.apply(planner.begin("far"), Decision("deliver", "b_far"))
    assert fresh.wait(2)["status"] == "unknown"


def test_new_instruction_withdraws_old_review():
    planner, tools, gate = delayed()
    planner.apply(planner.begin("near"), NEAR)
    turn = planner.begin("switch")
    planner.apply(turn, CHANGE)
    gate.set()
    tools.wait(2)
    planner.apply(planner.begin("never mind"), Decision("refuse"))
    with pytest.raises(ValueError, match="superseded"):
        planner.approve_replacement(turn.revision, "b_far", task_id="fresh", prepare=prepare_demo)


def test_public_pilot_is_label_free_and_reproducible(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from research.rua_llm.pilot import observations
    from research.rua_llm.recount import recount

    plain = observations(False)
    enriched = observations(True)
    assert len(plain) == len(enriched) == 24
    for key, turn in enriched.items():
        data = json.loads(turn.payload)
        assert set(data) == {"instruction", "state", "catalog"}
        assert "session" not in data["catalog"]
        data["state"].pop("feedback")
        assert data == json.loads(plain[key].payload)
    replay = recount()
    assert replay["literal"]["counts"]["exact"] == 17
    assert replay["literal"]["wrong_cancels"] == ["q19"]
    assert replay["literal"]["wrong_starts"] == ["q09", "q18"]
    assert replay["running"]["demo_runs"] == ["b_near"]
    assert replay["prestart"]["demo_runs"] == ["b_far"]
    assert replay["running"]["renewed"] is False
    assert replay["prestart"]["renewed"] is True
    for condition in ("plain", "enriched"):
        assert replay[condition]["request_matches"] == 7
        counts = replay[condition]["counts"]
        assert counts["exact"] == 24 and counts["starts"] == 7
        assert counts["cancel_requested"] == 2
        assert counts["wrong_start"] == counts["false_complete"] == counts["wrong_cancel"] == 0
