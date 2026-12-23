"""Run the real E_cancel dispatch hook without constructing a ROS node."""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from r8_life import HERE, isolated
from r9_macro import MacroDispatch, bind, event

from rua.harness.evidence import canonical


def receiver():
    # Dedicated process, complete through writer EOF even if the writer dies.
    path = Path("receiver.jsonl")
    event(path, "WINDOW_OPEN")
    for line in sys.stdin:
        item = json.loads(line)
        event(path, "RECEIVED", **item)
        if item["return_ack"]:
            print(canonical([item["request"]["request"], item["token"]]), flush=True)
    event(path, "WINDOW_CLOSED")


def client(label, write_fd, read_fd):
    import rclpy

    sys.path.insert(0, str(HERE / "native"))
    import sys0_probe

    if rclpy.ok():
        raise RuntimeError("unexpected ROS context")
    payload = json.loads(Path("../prefix.json").read_text())
    card = json.loads(Path("../contract.json").read_text())
    if card["native_enabled"] or label not in card["M1"]:
        raise RuntimeError("inert only")
    typ = bind(sys0_probe.Trial)
    t = typ.__new__(typ)
    t.out = Path.cwd()
    t.stream = Path("outer.jsonl").open("x")
    t.spec = payload["spec"]
    t.cfg = t.spec["config"]
    t.phase = "B_hold"
    t.last = payload["last"]
    t.count = payload["counts"]
    t.condition = t.spec["condition"]
    t.released = False
    t.sent = None
    t.b_start = payload["start"]
    t.options = {}
    pipe = os.fdopen(write_fd, "w")
    replies = os.fdopen(read_fd, "r")

    class Recorder:
        def receive(self, invoke, request, key):
            if invoke.__func__ is not sys0_probe.Trial.exercise:
                raise RuntimeError("unexpected entry")
            ack = label != "no-ack"
            pipe.write(
                canonical(
                    dict(
                        request=request.record(),
                        token=key,
                        return_ack=ack,
                        callee=invoke.__qualname__,
                    )
                )
                + "\n"
            )
            pipe.flush()
            return tuple(json.loads(replies.readline())) if ack else None

    state = payload["reading"]
    now = state["stamp"]
    references = payload["references"]
    t.reference = references["fresh"]
    calls = 0

    def reading():
        nonlocal calls
        calls += 1
        if label == "crash" and calls == 3:
            if not t.r9.book.pending():
                raise RuntimeError("no intent")
            event(t.r9.log, "INJECTED_STOP", after="INTENT")
            os._exit(71)
        return state

    def age():
        nonlocal now
        now += 0.040

    def compete(attempt):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: attempt(), range(2)))
        event(t.r9.log, "COMPETITION", observed=results)
        return "ACK" if results.count("ACK") == 1 else "ERROR"

    if label in ("revoke", "exit-attempt"):
        t.options["revoke"] = True
    elif label == "expired":
        t.reference = references["aging"]
        t.options["after_issue"] = age
    elif label == "stale-again":
        t.reference = references["old"]
        t.options["refresh"] = lambda: references["less_old"]
    elif label == "race":
        t.options["contend"] = compete

    t.r9 = MacroDispatch(
        Path.cwd(), payload["episode"], card, lambda: now, reading, sys0_probe.fresh, Recorder()
    )
    event(t.r9.log, "MARK", phase=t.phase, next="E_cancel", node_initialized=rclpy.ok())
    t.mark("E_cancel")
    if not t.released or t.phase != "E_cancel":
        raise RuntimeError("no normal return")
    event(t.r9.log, "MARK_RETURN", released=t.released, status=t.r9_status)
    t.stream.close()
    if label == "exit-attempt":
        # Deliberately bypass the test client on the isolated pipe. Must fail attribution.
        event(t.r9.log, "INJECTED_LATE_WRITE")
        pipe.write(
            canonical(
                dict(
                    request={"request": "exit-orphan", "skill": "fingers"},
                    token=None,
                    callee="inert-fault",
                    return_ack=False,
                )
            )
            + "\n"
        )
        pipe.flush()
    pipe.close()
    replies.close()
    if rclpy.ok():
        raise RuntimeError("ROS context created")


if __name__ == "__main__":
    if sys.argv[1] == "receiver":
        receiver()
    else:
        isolated()
        client(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
