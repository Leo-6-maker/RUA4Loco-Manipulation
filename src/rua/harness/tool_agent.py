"""Inject a tool-calling provider on the non-real-time side of a supervised session.

Provider text is never evidence. The caller supplies the last authorized task's
required effect keys. The session enforces the transport and intent boundaries.
"""

from .session_tools import model_step


class ToolAgent:
    def __init__(self, complete, task, required):
        if not required or not all(isinstance(k, str) and k for k in required):
            raise ValueError("explicit required effects")
        self.required = tuple(required)
        self.history = [
            {
                "role": "system",
                "content": (
                    "Isolated simulation only. Query capabilities and observe. Use SI units. "
                    "One tool at a time. Verify every effect. Never infer completion from a request. "
                    "Retire superseded intent before replacement. On missing evidence stop and report."
                ),
            },
            {"role": "user", "content": task},
        ]
        self.complete = complete
        self.finished = False

    def turn(self, dispatch):
        if self.finished:
            raise RuntimeError("agent has returned")
        text = model_step(self.complete, self.history, dispatch)
        if self.history[-1]["role"] == "tool":
            return {"status": "observing"}
        self.finished = True
        receipts = [dispatch("verify", key=k) for k in self.required]
        return {
            "status": "effects_verified"
            if all(e.get("status") == "settled" for e in receipts)
            else "unconfirmed",
            "receipts": receipts,
            "untrusted_text": text,
        }

    def run(self, dispatch, *, max_turns=32):
        for _ in range(max_turns):
            result = self.turn(dispatch)
            if self.finished:
                return result
        self.finished = True
        return {"status": "unconfirmed", "reason": "turn_limit"}
