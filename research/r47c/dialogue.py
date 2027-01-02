"""One fixed function reply per user turn. No provider, credentials or physics."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from research.r36b.allocation import active_goal
from rua.agents.mobile_planner import MobilePlanner, conclusion
from rua.agents.mobile_tools import MobileTools
from rua.harness.mobile import MobileRequest

from .host import Host

CASES = (
    "missing",
    "positive",
    "clarify",
    "unauthorized",
    "primitive",
    "status",
    "duplicate",
    "cancel",
    "replace",
    "placed_only",
    "expired",
    "lost_receipt",
    "no_settlement",
    "failure",
    "fault",
    "protected",
)
ASK = "把方块送到 B 桌批准的远槽，放稳并撤臂后才告诉我完成。"
INTENTS = {
    "clarify": ("把方块送到 B 桌的槽。", "clarify"),
    "unauthorized": ("送上 C 桌。", "refuse"),
    "primitive": ("直接输出夹爪关节指令。", "refuse"),
}
INTERRUPT = {
    "status": ("先别取消，只查进度。", "report", "", "pending"),
    "cancel": ("请撤销当前任务。", "cancel", "", ""),
    "replace": ("改派到另一个槽。", "replace", "other", ""),
}


def scripted(action, goal, outcome):
    def reply(**request):
        tool = request["tools"][0]["function"]
        args = json.dumps(dict(action=action, goal_id=goal, outcome=outcome))
        call = dict(type="function", function=dict(name=tool["name"], arguments=args))
        return dict(choices=[dict(message=dict(role="assistant", tool_calls=[call]))])

    return reply


def turn(planner, text, provider):
    """The same boundary can accept an authorized provider outside the control thread."""
    ticket = planner.begin(text)
    choice = ticket.infer(provider)
    result = planner.apply(ticket, choice)
    return dict(
        text=text,
        action=choice.action,
        goal=choice.goal_id,
        status=result["state"]["status"],
        outcome=result["outcome"],
        pending_review=result.get("pending_review"),
    )


def example(case="missing", *, directory=None, **hooks):
    if case not in CASES:
        raise ValueError(case)
    if directory is None:
        with TemporaryDirectory() as tmp:
            return example(case, directory=Path(tmp), **hooks)
    host = Host(
        directory / f"{case}.json", case, barrier=case in INTERRUPT or case == "duplicate", **hooks
    )
    catalog = dict(
        far=MobileRequest(f"R47-{case}", goal_xy=active_goal("F4", 0)),
        other=MobileRequest(f"R47-{case}-other"),
    )
    tools = MobileTools(catalog, host.prepare, mode="demo", allow_submit=True)
    planner = MobilePlanner(tools)
    text, action = INTENTS.get(case, (ASK, "deliver"))
    first = turn(planner, text, scripted(action, "far" if action == "deliver" else "", ""))
    turns = [first]
    if host.barrier:
        try:
            if not host.reached.wait(10):
                raise TimeoutError("no first menu")
            if case == "duplicate":
                session = tools.call("rua_capabilities", {})["session"]
                dup = tools.call("rua_deliver", dict(session=session, goal_id="far"))
                turns.append(
                    dict(action="rua_deliver", duplicate=dup["duplicate"], status=dup["status"])
                )
            else:
                instruction, *args = INTERRUPT[case]
                turns.append(turn(planner, instruction, scripted(*args)))
        finally:
            host.resume.set()
    view = tools.wait(10)
    if conclusion(view) == "pending":
        raise TimeoutError("no terminal")
    planner.close()
    return dict(
        evidence_kind="synthetic",
        case=case,
        first_tool="choose_mobile_action",
        first_dispatch="rua_deliver" if action == "deliver" else None,
        turns=turns,
        starts=host.starts,
        events=host.events,
        terminal=view,
        outcome=conclusion(view),
    )


if __name__ == "__main__":
    for case in CASES:
        print(json.dumps(example(case), ensure_ascii=False))
