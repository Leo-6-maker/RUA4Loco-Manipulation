"""A task decision per user turn. Only the host can renew a cancelled assignment."""

from __future__ import annotations

import json
from dataclasses import dataclass
from threading import Lock

from rua.agents.mobile_chat import _unique
from rua.agents.mobile_tools import MobileTools

ACTIONS = ("deliver", "clarify", "refuse", "cancel", "replace", "report")
OUTCOMES = (
    "ready",
    "pending",
    "unknown",
    "safety",
    "cancelled",
    "complete",
    "placed_only",
    "failed",
)
PENDING = ("queued", "running", "cancel_requested", "settling")

PROMPT = """Choose ONE next action for an isolated mobile manipulation task.
Use the user's latest instruction and this turn's approved catalog. A single cube can go
to one named goal. Honor conditions and negations. Ask to clarify ambiguous intent.
Refuse unsupported objects, destinations or direct robot commands. Never infer success
from the user's text. Do not restart an active, unknown or terminal task.
deliver selects an authorized goal while ready. cancel requests a stop. replace requests
cancellation and proposes a different approved goal for human review while active.
For deliver/replace set goal_id to a catalog key, otherwise use "". For clarify/refuse
do not issue movement. For status queries or terminal evidence use report with outcome:
ready = idle, pending = active or settling, unknown = insufficient or inconsistent evidence,
safety = protected stop, cancelled = confirmed cancellation, complete = verified delivery
with withdrawal and acceptance, placed_only = physical delivery without all three,
failed = known non-delivery. For all non-report actions set outcome to ""."""


@dataclass(frozen=True)
class Decision:
    action: str
    goal_id: str = ""
    outcome: str = ""

    def __post_init__(self):
        if (
            self.action not in ACTIONS
            or type(self.goal_id) is not str
            or bool(self.goal_id) != (self.action in ("deliver", "replace"))
            or self.outcome not in (OUTCOMES if self.action == "report" else ("",))
        ):
            raise ValueError("invalid decision")


def conclusion(view):
    """Independent of any proposed wording or next action."""
    status = view["status"]
    if status in PENDING:
        return "pending"
    if status in ("safety", "unknown", "cancelled", "ready"):
        return status
    if view["complete"] is True:
        return "complete"
    if view.get("at42") is True:
        return "placed_only"
    if status in ("failed", "refused") and view.get("at42") is False:
        return "failed"
    return "unknown"


@dataclass(frozen=True)
class Turn:
    revision: int
    payload: str

    def request(self):
        """Return only public context and the decision schema to a Chat-style model."""
        goals = [goal["goal_id"] for goal in json.loads(self.payload)["catalog"]["goals"]]
        choices = {"action": ACTIONS, "goal_id": ["", *goals], "outcome": ["", *OUTCOMES]}
        spec = dict(
            name="choose_mobile_action",
            description="Propose the next task decision. The host checks execution and evidence.",
            strict=True,
            parameters=dict(
                type="object",
                required=list(choices),
                additionalProperties=False,
                properties={k: dict(type="string", enum=list(v)) for k, v in choices.items()},
            ),
        )
        return dict(
            messages=[dict(role="system", content=PROMPT), dict(role="user", content=self.payload)],
            tools=[dict(type="function", function=spec)],
            tool_choice=dict(type="function", function=dict(name=spec["name"])),
            parallel_tool_calls=False,
        )

    def infer(self, complete):
        """Injected provider. Model latency never holds a dispatch lock."""
        (choice,) = complete(**self.request())["choices"]
        message = choice["message"]
        (call,) = message["tool_calls"]
        fn = call["function"]
        if (
            choice.get("finish_reason") not in (None, "tool_calls", "stop")
            or message.get("role") != "assistant"
            or message.get("refusal")
            or call.get("type") != "function"
            or fn["name"] != "choose_mobile_action"
            or type(fn["arguments"]) is not str
            or len(fn["arguments"]) > 2048
        ):
            raise ValueError("invalid model reply")
        raw = json.loads(fn["arguments"], object_pairs_hook=_unique)
        if type(raw) is not dict or set(raw) != {"action", "goal_id", "outcome"}:
            raise ValueError("invalid model decision")
        return Decision(**raw)


class MobilePlanner:
    """Use a dedicated MobileTools per conversation. begin() supersedes late replies."""

    def __init__(self, tools: MobileTools):
        self._tools = tools
        self._lock = Lock()
        self._revision = 0
        self._turn = None
        self._replacement = None
        self._clarification = None

    def begin(self, instruction: str, *, with_feedback=True) -> Turn:
        with self._lock:
            self._revision += 1
            caps = self._tools.call("rua_capabilities", {})
            del caps["session"]
            view = self._tools.snapshot()
            if not with_feedback:
                view.pop("feedback", None)
            context = dict(instruction=instruction, catalog=caps, state=view)
            if self._clarification:
                context["previous_ambiguous_instruction"] = self._clarification
            self._turn = Turn(self._revision, json.dumps(context, ensure_ascii=False))
            return self._turn

    def apply(self, turn: Turn, decision: Decision) -> dict:
        with self._lock:
            if turn is not self._turn or self._turn is None:
                raise ValueError("stale or consumed user turn")
            self._turn = None
            caps = self._tools.call("rua_capabilities", {})
            session = dict(session=caps["session"])
            view = self._tools.snapshot()
            allowed = {g["goal_id"] for g in caps["goals"]}
            action, goal = decision.action, decision.goal_id
            prior = json.loads(turn.payload)
            if action != "report":
                self._replacement = None
            self._clarification = prior["instruction"] if action == "clarify" else None
            if goal and goal not in allowed:
                raise ValueError("unlisted goal")
            if action == "deliver":
                if (
                    not prior["catalog"]["can_submit"]
                    or view["status"] != "ready"
                    or not caps["can_submit"]
                ):
                    raise ValueError("no fresh grant")
                view = self._tools.call("rua_deliver", dict(session, goal_id=goal))
            elif action in ("cancel", "replace"):
                if (
                    prior["state"]["status"] not in ("queued", "running")
                    or prior["state"]["goal_id"] != view["goal_id"]
                    or view["status"] not in ("queued", "running")
                    or goal == view["goal_id"]
                ):
                    raise ValueError("no matching active task")
                view = self._tools.call("rua_cancel", session)
                if view.get("cancel_requested") and action == "replace":
                    self._replacement = (turn.revision, goal)
            if view["status"] == "error":
                raise ValueError("dispatch rejected")
            result = dict(action=action, state=view, outcome=conclusion(view))
            if action == "report":
                result["model_match"] = decision.outcome == result["outcome"]
            if self._replacement:
                result["pending_review"] = self._replacement[1]
            return result

    def approve_replacement(self, revision: int, goal_id: str, *, task_id: str, prepare):
        """Trusted host only. A new, separately funded task always needs a fresh turn."""
        with self._lock:
            if self._replacement != (revision, goal_id) or self._turn is not None:
                raise ValueError("superseded replacement")
            self._tools = self._tools.renew_after_cancel(goal_id, task_id=task_id, prepare=prepare)
            self._replacement = None
            return self._tools

    def snapshot(self):
        with self._lock:
            return self._tools.snapshot()

    def close(self):
        with self._lock:
            self._turn = self._replacement = None
            self._tools.close()
