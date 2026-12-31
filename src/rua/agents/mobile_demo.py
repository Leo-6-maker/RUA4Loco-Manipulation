"""Offline demo. Real Runtime.mobile, an empty sensor stream and no robot writer."""

import argparse
import asyncio
import json

from rua.agents.mobile_chat import MobileChat
from rua.agents.mobile_tools import MobileTools, Prepared, Settlement
from rua.harness.mobile import MobileRequest
from rua.harness.runtime import Runtime


class EmptySession:
    def bind(self, task_id):
        pass

    def request_fence(self):
        pass

    def observe(self):
        raise EOFError


class NoMotion:
    def summary(self):
        return {"claimed_success": False}


def prepare_demo(assignment):
    task = Runtime.mobile(assignment.request, EmptySession(), lambda _: NoMotion())

    def run():
        online = task.run()
        return Settlement(assignment, online, None, None, None, False)

    return Prepared(assignment, task, run)


def demo_tools():
    goals = {
        "b_near": MobileRequest("demo-near"),
        "b_far": MobileRequest("demo-far", goal_xy=(0.6, 1.0)),
    }
    return MobileTools(goals, prepare_demo, mode="demo", allow_submit=True)


def scripted_reply(*, messages, tools, parallel_tool_calls):
    """Deterministic provider fixture for the specific instruction below."""
    turn = sum(m["role"] == "tool" for m in messages)
    name = ("rua_capabilities", "rua_deliver", "rua_status")[turn]
    args = {}
    if turn:
        caps = json.loads(messages[3]["content"])
        args["session"] = caps["session"]
        if turn == 1:
            args["goal_id"] = "b_near"
    function = dict(name=name, arguments=json.dumps(args))
    call = dict(id=f"demo-{turn}", type="function", function=function)
    return dict(choices=[dict(message=dict(role="assistant", tool_calls=[call]))])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp", action="store_true", help="start the demo-only stdio server")
    args = parser.parse_args()
    tools = demo_tools()
    if args.mcp:
        from rua.agents.mobile_mcp import serve

        asyncio.run(serve(tools))
        return

    chat = MobileChat(tools, scripted_reply, "Deliver the target cube to b_near.")
    print(json.dumps(chat.turn()))
    print(json.dumps(chat.turn()))
    tools.wait(2)
    print(json.dumps(chat.turn()))


if __name__ == "__main__":
    main()
