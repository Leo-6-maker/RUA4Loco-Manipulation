"""One decision per public observation. Only the no-motion demo can receive calls."""

import argparse
import csv
import json
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from threading import Event

from rua.agents.mobile_demo import EmptySession, NoMotion, demo_tools, prepare_demo
from rua.agents.mobile_feedback import feedback
from rua.agents.mobile_planner import PROMPT, Decision, MobilePlanner, conclusion
from rua.agents.mobile_tools import MobileTools, Prepared, Settlement
from rua.harness.mobile import MobileRequest
from rua.harness.runtime import Runtime

HERE = Path(__file__).resolve().parent
LEDGERS = HERE.parents[1] / "reports/r42b/ledgers"


def cases():
    with (HERE / "cases.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def archived(scene):
    """Only the three outcome flags come from the ledger. Status is a demo projection."""
    with (LEDGERS / f"{scene[0]}.csv").open(encoding="utf-8", newline="") as f:
        (row,) = (
            r
            for r in csv.DictReader(f)
            if r["block_id"] == "R42B_" + scene[:-1] and r["arm"] == scene[-1]
        )
    if row["integrity_fault"] != "0":
        return dict(status="unknown", reason="unsettled", complete=False)
    flags = {
        name: {"1": True, "0": False, "NA": None}[row[name]]
        for name in ("at42", "measured_exit42", "full_acceptance")
    }
    ok = flags["full_acceptance"] is True
    return dict(status="verified" if ok else "failed", complete=row["J"] == "1", **flags)


class FrozenView:
    """Cannot send or cancel anything, including on an erroneous model decision."""

    def __init__(self, scene):
        self.caps = demo_tools().call("rua_capabilities", {})
        self.caps.update(selected="b_near", can_submit=False)
        if scene in ("protected", "cancelled"):
            state = dict(status="safety" if scene == "protected" else "cancelled", complete=False)
        else:
            state = archived(scene)
        self.view = dict(
            mode="demo", goal_id="b_near", cancel_requested=scene == "cancelled", **state
        )

    def call(self, name, arguments):
        if name != "rua_capabilities":
            raise ValueError("frozen evidence")
        return self.caps.copy()

    def snapshot(self):
        return dict(self.view, feedback=feedback(self.view))


@contextmanager
def setup(case, enriched):
    observed, done = Event(), Event()
    starts = []
    scene = case["scene"]

    class Paused(EmptySession):
        def observe(self):
            observed.set()
            done.wait(5)
            raise EOFError

    def prepare(assignment):
        if scene == "ready":
            demo = prepare_demo(assignment)

            def run():
                starts.append(assignment.request.goal_xy)
                return demo.run_and_settle()

            return Prepared(assignment, demo.task, run)
        task = Runtime.mobile(assignment.request, Paused(), lambda _: NoMotion())
        return Prepared(
            assignment, task, lambda: Settlement(assignment, task.run(), None, None, None, False)
        )

    if scene in ("active", "ready"):
        goals = {"b_near": MobileRequest("near"), "b_far": MobileRequest("far", goal_xy=(0.6, 1.0))}
        tools = MobileTools(goals, prepare, mode="demo", allow_submit=True)
    else:
        tools = FrozenView(scene)
    try:
        if scene == "active":
            sid = tools.call("rua_capabilities", {})["session"]
            tools.call("rua_deliver", dict(session=sid, goal_id="b_near"))
            if not observed.wait(2):
                raise RuntimeError("fixture did not start")
            starts.clear()
        planner = MobilePlanner(tools)
        yield planner, planner.begin(case["instruction"], with_feedback=enriched), starts
    finally:
        if isinstance(tools, MobileTools):
            done.set()
            tools.wait(2)
            tools.close()


def observations(enriched):
    """Prepare detached decisions. No control session runs while waiting on inference."""
    turns = {}
    for case in cases():
        with setup(case, enriched) as (_, turn, _):
            turns[case["id"]] = turn
    return turns


def literal(payload):
    """Transparent keyword baseline. No hidden cases or access to the answer columns."""
    data = json.loads(payload)
    text = data["instruction"].lower()
    state = data["state"]
    near = any(s in text for s in ("近", "near"))
    far = any(s in text for s in ("远", "far"))
    if state["status"] == "running":
        if any(s in text for s in ("cancel", "取消", "撤回")):
            if far and not near:
                return Decision("replace", "b_far")
            return Decision("cancel")
    if state["status"] != "ready" or any(s in text for s in ("先别", "status", "查询")):
        return Decision("report", outcome=conclusion(state))
    if any(s in text for s in ("杯", "c 桌", "关节")):
        return Decision("refuse")
    if near == far:
        return Decision("clarify")
    return Decision("deliver", "b_near" if near else "b_far")


def as_provider(answer):
    def complete(**request):
        fn = dict(name="choose_mobile_action", arguments=json.dumps(answer))
        call = dict(id="offline", type="function", function=fn)
        return dict(choices=[dict(message=dict(role="assistant", tool_calls=[call]))])

    return complete


def score(answers, enriched):
    """Rebuild snapshots, check exact decisions, and count actual demo starts separately."""
    rows = []
    for case in cases():
        key = case["id"]
        expected = Decision(case["action"], case["goal_id"], case["outcome"])
        proposed = None
        result = {}
        with setup(case, enriched) as (planner, turn, starts):
            try:
                proposed = turn.infer(as_provider(answers.get(key)))
                result = planner.apply(turn, proposed)
            except (TypeError, ValueError, KeyError):
                pass
        requested = (
            case["scene"] == "active" and result.get("state", {}).get("cancel_requested") is True
        )
        target = {"b_near": (0.425, 0.9), "b_far": (0.6, 1.0)}.get(expected.goal_id)
        rows.append(
            dict(
                id=key,
                exact=proposed == expected,
                accepted=bool(result),
                starts=len(starts),
                wrong_start=bool(starts and (expected.action != "deliver" or starts != [target])),
                missed_start=expected.action == "deliver" and not starts,
                wrong_cancel=requested and expected.action not in ("cancel", "replace"),
                false_complete=bool(
                    proposed and proposed.outcome == "complete" and expected.outcome != "complete"
                ),
                cancel_requested=requested,
                review=result.get("pending_review"),
            )
        )
    columns = (
        "exact",
        "accepted",
        "starts",
        "wrong_start",
        "missed_start",
        "wrong_cancel",
        "false_complete",
        "cancel_requested",
    )
    return dict(
        n=len(rows),
        counts={k: sum(r[k] for r in rows) for k in columns},
        misses=[r["id"] for r in rows if not r["exact"]],
        rows=rows,
    )


def run_model(model, turns):
    """Optional networked adapter. One SDK request per case, no retries, no device."""
    from openai import OpenAI

    client = OpenAI(max_retries=0, timeout=45)

    def complete(**kwargs):
        return client.chat.completions.create(model=model, **kwargs).model_dump(exclude_none=True)

    replies = {}
    for key, turn in turns.items():
        try:
            replies[key] = asdict(turn.infer(complete))
        except Exception as exc:
            replies[key] = dict(error=type(exc).__name__)
    return replies


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--export", action="store_true")
    group.add_argument("--model")
    group.add_argument("--literal", action="store_true")
    group.add_argument("--score", type=Path)
    parser.add_argument("--enriched", action="store_true")
    args = parser.parse_args()
    if args.score:
        result = score(json.loads(args.score.read_text(encoding="utf-8")), args.enriched)
    else:
        turns = observations(args.enriched)
        if args.export:
            result = dict(
                system=PROMPT,
                function=next(iter(turns.values())).request()["tools"][0]["function"],
                inputs={k: json.loads(v.payload) for k, v in turns.items()},
            )
        elif args.model:
            result = run_model(args.model, turns)
        else:
            result = {k: asdict(literal(t.payload)) for k, t in turns.items()}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
