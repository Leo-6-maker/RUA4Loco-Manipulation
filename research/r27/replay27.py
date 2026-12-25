"""Run the provider abstraction over actual tool requests and independent feed records."""

import json
import os
from pathlib import Path

import numpy as np
from paired import lines, obj

from rua.harness.session_tools import Observation, Session
from rua.harness.tool_agent import ToolAgent


def reenact(d):
    c = obj(d / "scenario.json")
    log = [v for v in lines(d / "agent.jsonl") if v["kind"] == "tool"]
    w = np.fromfile(d / "feed.bin", dtype="<f8").reshape(-1, 14)
    sent = []
    s = Session(lambda *a: sent.append(a), stop_tick=c["duration"])
    i = 0
    j = 0

    def provider(*, messages, tools):
        nonlocal i, j
        if i:
            assert json.loads(messages[-1]["content"]) == log[i - 1]["reply"]
        if i == len(log):
            return {"choices": [{"message": {"role": "assistant", "content": "done"}}]}
        a = log[i]
        while j < len(w) and w[j, 1] <= a["start"]:
            t, wall, x, y, z, epoch, count, status, peak, mode, *_ = w[j]
            assert s.update(
                Observation(
                    int(t),
                    int(wall),
                    (x, y, z),
                    int(epoch),
                    int(count),
                    ("idle", "moving", "settled", "missed", "retired")[int(status)],
                    peak,
                    "OCS2" if mode == 2 else "HOLD",
                )
            )
            j += 1
        i += 1
        f = dict(name=a["name"], arguments=json.dumps(a["args"]))
        return dict(
            choices=[
                dict(
                    message=dict(
                        role="assistant", tool_calls=[dict(id=str(i), type="function", function=f)]
                    )
                )
            ]
        )

    end = "final" if d.name in ("D_adaptive", "R_a") else "two"
    task = ToolAgent(provider, c["task"], ["one", end])
    result = task.run(s.call)
    assert i == len(log) and len(sent) == len(lines(d / "wire.jsonl"))
    expected = obj(d / "reply.json")["verified"]
    assert (result["status"] == "effects_verified") == expected
    return dict(task=d.name, rounds=i, status=result["status"], writes=0)


if __name__ == "__main__":
    o = Path(os.environ["O"])
    for k in (
        "D_normal",
        "D_retry",
        "D_return",
        "D_change",
        "D_same",
        "D_out",
        "C_a1",
        "R_a",
        "D_adaptive",
    ):
        print(reenact(o / "agents" / k))
