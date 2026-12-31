"""Re-run the frozen decision packets through the no-motion host. No model API."""

import json
import re
from dataclasses import asdict
from hashlib import sha256

from rua.agents.mobile_demo import prepare_demo
from rua.agents.mobile_planner import PROMPT, MobilePlanner
from rua.agents.mobile_tools import MobileTools
from rua.harness.mobile import MobileRequest

from .dialogue import episode
from .pilot import HERE, as_provider, cases, literal, observations, score

REPORTS = HERE.parents[1] / "reports/rua_llm"


def request_parity(answers, enriched):
    """Compare each requested MobileRequest against the preselected scripted target."""
    matched = 0
    for case in cases():
        if case["action"] != "deliver":
            continue
        task = case["id"]
        near = MobileRequest(task + "-near")
        far = MobileRequest(task + "-far", goal_xy=(0.6, 1.0))
        expected = near if case["goal_id"] == "b_near" else far
        captured = []

        def prepare(assignment, captured=captured):
            demo = prepare_demo(assignment)
            captured.append(demo.task.request)
            return demo

        tools = MobileTools({"b_near": near, "b_far": far}, prepare, mode="demo", allow_submit=True)
        planner = MobilePlanner(tools)
        turn = planner.begin(case["instruction"], with_feedback=enriched)
        planner.apply(turn, turn.infer(as_provider(answers[task])))
        tools.wait(2)
        planner.close()
        matched += captured == [expected]
    return matched


def recount():
    out = {}
    for variant in ("literal", "plain", "enriched"):
        enriched = variant == "enriched"
        turns = observations(enriched)
        if variant == "literal":
            answers = {k: asdict(literal(t.payload)) for k, t in turns.items()}
        else:
            exported = dict(
                system=PROMPT,
                function=next(iter(turns.values())).request()["tools"][0]["function"],
                inputs={k: json.loads(t.payload) for k, t in turns.items()},
            )
            raw = json.dumps(exported, ensure_ascii=False, indent=2) + "\n"
            protocol = (HERE / "PROTOCOL.md").read_text(encoding="utf-8")
            digests = re.findall(r"(?m)^[0-9a-f]{64}$", protocol)
            if len(digests) != 2 or sha256(raw.encode()).hexdigest() != digests[int(enriched)]:
                raise ValueError("observation packet drift")
            answers = json.loads((REPORTS / f"{variant}.json").read_text(encoding="utf-8"))
        if set(answers) != set(turns):
            raise ValueError("wrong response set")
        result = score(answers, enriched)
        out[variant] = dict(
            counts=result["counts"],
            misses=result["misses"],
            starts=[row["id"] for row in result["rows"] if row["starts"]],
            wrong_starts=[row["id"] for row in result["rows"] if row["wrong_start"]],
            wrong_cancels=[row["id"] for row in result["rows"] if row["wrong_cancel"]],
            request_matches=request_parity(answers, enriched),
        )
    for name in ("prestart", "running"):
        saved = json.loads((REPORTS / f"{name}.json").read_text(encoding="utf-8"))
        proposals = iter(step["proposed"] for step in saved["steps"])
        actual = episode(name == "running", lambda _, proposals=proposals: next(proposals))
        if saved != actual:
            raise ValueError("interactive trace changed")
        out[name] = dict(
            renewed=actual["renewed"],
            demo_runs=actual["demo_runs"],
            final=actual["final"]["status"],
            actions=[s["result"]["action"] for s in actual["steps"]],
        )
    return out


if __name__ == "__main__":
    print(json.dumps(recount(), indent=2))
