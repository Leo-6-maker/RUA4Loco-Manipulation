"""Single-session startup evidence. No CLI, ROS, model or actuator imports."""

import re

CSI = re.compile(rb"\x1b\[[0-9;]*(?:m|K)")
ORDER = {
    b"[INFO] [FSM] Set initial state: RLFSMStatePassive": "PASSIVE",
    b"[NOTE] [FSM] Switch from RLFSMStatePassive to RLFSMStateGetUp": "TO_GETUP",
    b"[NOTE] [FSM] Active state: RLFSMStateGetUp": "GETUP",
    b"[INFO] Pre Getting up completed": "PRE_DONE",
    b"[INFO] Getting up completed": "DONE",
    b"[NOTE] [FSM] Switch from RLFSMStateGetUp to RLFSMStateRLLocomotion": "TO_RL",
    b"[NOTE] [FSM] Active state: RLFSMStateRLLocomotion": "RL",
}


def check(cond, error):
    if not cond:
        raise RuntimeError(error)


def message(line):
    # One *complete* physical stdout line. Only the producer's redraw may replace text.
    line = line.removesuffix(b"\r")
    if b"\r" in line:
        previous, line = line.rsplit(b"\r", 1)
        if not line.startswith(b"\x1b[K") or (previous and not previous.endswith(b"Getting up")):
            return None
    value = re.sub(rb"[ \t]+", b" ", CSI.sub(b"", line).strip(b" \t"))
    if b"InitRL() failed" in value or value.startswith(b"[ERROR]"):
        raise RuntimeError("native error")
    if value.startswith(b"[INFO] Successfully loaded Torch model: "):
        check(value.endswith(b"/go2_x5/N1_s29_175632/policy.pt"), "policy identity")
        return "LOADED"
    if b"[FSM]" in value:
        check(value in ORDER, "unexpected FSM transition")
    return ORDER.get(value)


class Startup:
    """Ordered state machine. A completion is never reconstructed from frame counts."""

    def __init__(self, generation):
        self.generation = generation
        self.tail = b""
        self.offset = 0
        self.history = []
        self.state = "NEW"
        self.deadline = None
        self.consumed = False
        self.failed = False
        self.done = None

    def arm(self, now, budget):
        check(self.state == "PASSIVE" and self.deadline is None and not self.failed, "bad origin")
        self.deadline = now + budget

    def feed(self, generation, start, chunk, now):
        try:
            check(
                not self.failed and generation == self.generation and start == self.offset,
                "source discontinuity",
            )
            self.offset += len(chunk)
            pieces = (self.tail + chunk).split(b"\n")
            self.tail = pieces.pop()
            check(len(self.tail) < 262144, "unframed output")
            for line in pieces:
                name = message(line)
                if name is None:
                    continue
                expected = {
                    "NEW": "PASSIVE",
                    "PASSIVE": "TO_GETUP",
                    "TO_GETUP": "GETUP",
                    "GETUP": "PRE_DONE",
                    "PRE_DONE": "DONE",
                    "DONE": "TO_RL",
                    "TO_RL": "LOADED",
                    "LOADED": "RL",
                }
                check(expected.get(self.state) == name, "FSM order or reentry")
                if name != "PASSIVE":
                    check(self.deadline is not None and now < self.deadline, "outside startup")
                if name == "TO_RL":
                    check(self.consumed, "unsolicited transition")
                if name == "DONE":
                    self.done = now
                self.state = name
                self.history.append((name, now))
        except Exception:
            self.failed = True
            raise

    def verify(self, now, facts):
        check(not self.failed and self.state == "DONE" and not self.tail, "incomplete event")
        check(self.done <= now < self.deadline - 1, "deadline")
        check(
            facts["generation"] == self.generation and facts["mode"] == "DAMPING",
            "generation or mode",
        )
        check(facts["leg_rl"] == 0 and facts["idle"], "conflict")
        check(facts["support"] == 15 and facts["protected"], "support or protection")
        check(facts["exclusive"] and facts["source_fresh"], "ownership or producer age")
        check(all(0 <= now - t <= facts["max_age"] for t in facts["times"]), "stale state")
        check(facts["times"][0] >= self.done, "no post-event control")

    def release(self, sample, claim, publish, clock):
        check(not self.consumed, "consumed")
        try:
            first = sample()
            self.verify(clock(), first)
            claim()
            self.consumed = True
            final = sample()
            self.verify(clock(), final)
            publish()
        except Exception:
            self.failed = True
            raise

    def active(self, now, leg_rl, inference, applied):
        check(not self.failed and self.consumed and now < self.deadline, "RL deadline")
        if self.state != "RL":
            return False
        return leg_rl == 1 and inference > 0 and applied
