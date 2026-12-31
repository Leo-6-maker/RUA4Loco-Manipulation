"""One non-real-time model turn at a time, with an injected Chat-style provider."""

import json

from rua.agents.mobile_tools import MobileTools

INSTRUCTIONS = (
    "Isolated simulation. First inspect rua_capabilities. Only use an approved goal that "
    "matches the user's instruction. If ambiguous ask for clarification without dispatch. "
    "Use one tool per turn. Never retry a launch or infer success from submission or text. "
    "Read rua_status for evidence. A cancellation request is pending until confirmed. "
    "Report delivery, measured exit and acceptance separately. Only complete=true proves "
    "all three. Stop and report unknown if evidence is missing."
)


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate argument")
    return fields


class MobileChat:
    """The host drives turns on user input or feedback. No polling inside a robot loop."""

    def __init__(self, tools: MobileTools, complete, instruction: str):
        self.tools = tools
        self.complete = complete
        self.history = [
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": instruction},
        ]
        self._ids = set()

    def turn(self):
        response = self.complete(
            messages=list(self.history),
            tools=self.tools.chat_tools(),
            parallel_tool_calls=False,
        )
        (choice,) = response["choices"]
        message = choice["message"]
        if message["role"] != "assistant" or choice.get("finish_reason") == "length":
            raise ValueError("invalid or truncated response")
        calls = message.get("tool_calls") or []
        if not calls:
            self.history.append(message)
            return dict(untrusted_text=message.get("content"), task=self.tools.snapshot())
        if len(calls) != 1 or choice.get("finish_reason") not in (None, "tool_calls"):
            raise ValueError("one tool call required")
        call = calls[0]
        key = call["id"]
        if call["type"] != "function" or type(key) is not str or not key or key in self._ids:
            raise ValueError("invalid or repeated call id")
        fn = call["function"]
        raw = fn["arguments"]
        if type(raw) is not str or len(raw) > 2048:
            raise ValueError("invalid argument encoding")
        args = json.loads(raw, object_pairs_hook=_unique)
        self._ids.add(key)
        result = self.tools.call(fn["name"], args)
        self.history.extend(
            [message, dict(role="tool", tool_call_id=key, content=json.dumps(result))]
        )
        return dict(tool=fn["name"], result=result)
