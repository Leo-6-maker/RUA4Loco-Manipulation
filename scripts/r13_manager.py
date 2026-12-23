"""Local-only launch adapter for the historical executor and installed manager."""

import json
import os
import sys
import time
from pathlib import Path

from r12_stream import LIFE, NODE, checked
from r13_trial import private


def resolve():
    import rclpy
    from go2_x5_planning import ee_trajectory_node as original

    checked(original.__file__, NODE)
    path = os.environ["R13_LIFE"]
    namespace = {"__name__": "history_life"}
    exec(compile(checked(path, LIFE), path, "exec"), namespace)
    return namespace["run"], rclpy, original.EETrajectoryManager


def launch():
    private()
    run, ros, manager = resolve()
    out = Path(os.environ["RUA_TRACE"])
    grant = json.loads((out.parent.parent / "admission.json").read_bytes())
    if grant["gate"] != "READY" or grant["run_id"] != os.environ["R13_RUN"]:
        raise RuntimeError("undeclared")
    events = []

    def observe(frame, kind, arg):
        name = frame.f_code.co_name
        if kind not in ("call", "return") or name not in (
            "request_stop",
            "spin_until_stopped",
            "shutdown",
            "remove_node",
            "destroy_node",
            "_send",
            "on_observation",
            "on_ee_state",
            "on_trajectory_json",
        ):
            return
        module = frame.f_globals.get("__name__", "")
        if module in ("history_life", "rclpy", "rclpy.executors", "rclpy.node", manager.__module__):
            obj = frame.f_locals.get("self")
            events.append(
                [time.monotonic_ns(), module, name, kind, getattr(obj, "reference_enabled", None)]
            )

    sys.setprofile(observe)
    try:
        run(ros, manager)
    finally:
        sys.setprofile(None)
        with (out / "managed.json").open("x") as f:
            json.dump(
                dict(
                    pid=os.getpid(),
                    class_name=manager.__name__,
                    node=NODE,
                    entry=LIFE,
                    context=ros.ok(),
                    events=events,
                ),
                f,
            )
