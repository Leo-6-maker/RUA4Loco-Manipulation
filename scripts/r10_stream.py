"""Matched subscriber only. Never import the planning node or the old receiver."""

import hashlib
import json
import os
import signal
import sys
import time
from dataclasses import asdict
from pathlib import Path

from r8_life import HERE, isolated, processes
from r9_stream import CLOCK, TOPIC, note, read_log, wait_until


def listener(slot):
    import rclpy
    from ocs2_msgs.msg import MpcObservation, _mpc_observation
    from rclpy.utilities import get_rmw_implementation_identifier

    trace = []
    handlers = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}

    def observe(frame, kind, arg):
        if kind not in ("call", "return"):
            return
        name = frame.f_code.co_name
        if name in (
            "spin",
            "spin_until_stopped",
            "shutdown",
            "remove_node",
            "destroy_node",
            "request_stop",
            "add_node",
            "run",
        ):
            module = frame.f_globals.get("__name__", "")
            if module in (
                "rclpy",
                "rclpy.executors",
                "rclpy.node",
                "rclpy.context",
                "r10_history_lifetime",
            ):
                trace.append(
                    dict(
                        ns=CLOCK(),
                        kind=kind,
                        name=name,
                        module=module,
                        signum=frame.f_locals.get("signum"),
                        owner=type(frame.f_locals.get("self")).__name__,
                    )
                )

    def on_sample(msg):
        note("listener", "CALLBACK", seq=int(msg.time), dim=len(msg.state.value))

    def factory():
        node = rclpy.create_node(
            "r9_lab_listener", enable_rosout=False, start_parameter_services=False
        )
        note("listener", "INIT", pid=os.getpid(), pgid=os.getpgid(0))
        node.create_subscription(MpcObservation, TOPIC, on_sample, 10)
        files = {sys.executable, rclpy.__file__, _mpc_observation.__file__}
        for line in Path("/proc/self/maps").read_text().splitlines():
            name = line.split()[-1]
            if name.startswith("/") and any(
                t in name for t in ("_rclpy", "librmw", "libfast", "librosidl", "ocs2_msgs")
            ):
                files.add(name)
        rmw = get_rmw_implementation_identifier()
        if rmw != "rmw_fastrtps_cpp":
            raise RuntimeError("unexpected RMW")
        Path("identity.json").write_text(
            json.dumps(
                dict(
                    slot=slot,
                    python=sys.version,
                    rmw=rmw,
                    binaries={
                        n: hashlib.sha256(Path(n).read_bytes()).hexdigest() for n in sorted(files)
                    },
                )
            )
        )
        note("listener", "READY", ok=rclpy.ok())
        return node

    sys.setprofile(observe)
    try:
        if slot == "client-A":
            rclpy.init()
            node = factory()
            try:
                rclpy.spin(node)
            except KeyboardInterrupt:
                note("listener", "INTERRUPT", ok=rclpy.ok())
            finally:
                node.destroy_node()
                if rclpy.ok():
                    rclpy.shutdown()
        elif slot == "client-B":
            code = Path("../source/receiver_lifecycle.py").read_bytes()
            if (
                hashlib.sha256(code).hexdigest()
                != "89762f217488ce907edb7bd785d42be99b9ac7e14a4fb3925f54ddeb20d62b63"
            ):
                raise RuntimeError("lifecycle source")
            namespace = {"__name__": "r10_history_lifetime"}
            exec(compile(code, "receiver_lifecycle.py", "exec"), namespace)
            namespace["run"](rclpy, factory)
        else:
            raise ValueError(slot)
    finally:
        sys.setprofile(None)
        Path("lifetime.json").write_text(json.dumps(trace))
        note(
            "listener",
            "END",
            ok=rclpy.ok(),
            restored=all(signal.getsignal(s) == v for s, v in handlers.items()),
        )


def supervise(slot):
    from rua.evaluation.lifecycle import Owned, outcome

    group = Owned()
    data = dict(slot=slot, before=processes())
    src = None
    with Path("launch.log").open("xb") as launch, Path("publisher.log").open("xb") as publisher:
        proc = group.start(
            ["ros2", "launch", str(HERE / "r10_receiver.launch.py")], stdout=launch, stderr=launch
        )
        try:
            wait_until(proc, lambda: any(e["kind"] == "READY" for e in read_log("listener")))
            src = group.start(
                [sys.executable, "-Bu", str(HERE / "r9_stream.py"), "D2-A"],
                stdout=publisher,
                stderr=publisher,
            )
            wait_until(src, lambda: any(e["kind"] == "CALLBACK" for e in read_log("listener")))
            data.update(during=processes(), launch_pid=proc.pid, source_pid=src.pid)
            t0 = next(e["ns"] for e in read_log("source") if e["kind"] == "PUBLISH")
            time.sleep(max(0, (t0 + 1_300_000_000 - CLOCK()) * 1e-9))
            data["request_ns"] = CLOCK()
        finally:
            data["closure"] = asdict(group.close(proc))
            Path("release-source").touch(exist_ok=False)
            if src is not None:
                try:
                    src.wait(timeout=5)
                finally:
                    data["publisher"] = asdict(group.close(src))
            data["after"] = processes()
            text = Path("launch.log").read_text()
            leaf = (
                0
                if "process has finished cleanly" in text
                else 1
                if "process has died" in text
                else None
            )
            data["leaf"] = leaf
            data["result"] = outcome(
                data["closure"]["code"],
                {"receiver": leaf, "source": data.get("publisher", {}).get("code")},
                {"receiver", "source"},
                traceback="Traceback" in text,
                forced=data["closure"]["signals"] != ("SIGINT",)
                or bool(data.get("publisher", {}).get("signals")),
            )
            Path("account.json").write_text(json.dumps(data, indent=2))
            print(data["result"], flush=True)


if __name__ == "__main__":
    isolated()
    slot = os.environ["R10_ARM"]
    if slot != Path.cwd().name or slot not in ("client-A", "client-B"):
        raise RuntimeError("slot")
    if sys.argv[1:] == ["listen"]:
        listener(slot)
    elif sys.argv[1:] == [slot]:
        supervise(slot)
    else:
        raise ValueError("unsupported")
