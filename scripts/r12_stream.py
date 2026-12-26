"""Isolated marker wait. The only data source is a sealed, enabled WBC stream."""

import hashlib
import json
import math
import os
import signal
import sys
import time
from dataclasses import asdict
from pathlib import Path

from r8_life import HERE, isolated, processes
from r9_stream import CLOCK, note, read_log, wait_until

NODE = "29a905d66a221c0efa504f0b6ccaef94ebe6290a9fbbb5b767667beb0f5199e5"
LIFE = "89762f217488ce907edb7bd785d42be99b9ac7e14a4fb3925f54ddeb20d62b63"
ARMS = ("L1", "L2", "L3", "L4")
PHASE = dict(L1=1300, L2=1300, L3=1800, L4=1327)
TOPICS = ("/r12/ee_state", "/r12/observation")
PORTS = (
    "observation",
    "target",
    "trajectory_json",
    "goal",
    "base_goal",
    "base_goal_clear",
    "base_planned_path",
    "ee_state",
    "marker_target",
    "start_trajectory",
    "planned_path",
)


def checked(file, expected):
    data = Path(file).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(file)
    return data


def source():
    import rclpy
    from ocs2_msgs.msg import MpcObservation

    stream = json.loads(checked("samples.json", os.environ["R12_STREAM"]))
    if len(stream) != 300 or any(
        ee[2] != 1
        or obs[2] != 0
        or ee[0] != obs[0]
        or len(ee[1]) != 7
        or len(obs[1]) != 12
        or not all(map(math.isfinite, [ee[0], *ee[1], *obs[1]]))
        for ee, obs in stream
    ):
        raise ValueError("not an enabled WBC segment")
    rclpy.init()
    node = rclpy.create_node("r12_log", enable_rosout=False, start_parameter_services=False)
    try:
        pubs = [node.create_publisher(MpcObservation, topic, 10) for topic in TOPICS]
        until = time.monotonic() + 10
        while not all(p.get_subscription_count() == 1 for p in pubs) and time.monotonic() < until:
            time.sleep(0.01)
        if not all(p.get_subscription_count() == 1 for p in pubs):
            raise RuntimeError("unexpected readers")
        start = CLOCK()
        for i, pair in enumerate(stream):
            time.sleep(max(0, (start + 5_000_000 * i - CLOCK()) / 1e9))
            for p, (stamp, state, mode) in zip(pubs, pair, strict=True):
                msg = MpcObservation()
                msg.time = stamp
                msg.state.value = state
                msg.mode = mode
                p.publish(msg)
                note("source", "PUBLISH", topic=p.topic_name, seq=i, stamp=stamp)
        note("source", "STOPPED")
        until = time.monotonic() + 10
        while not Path("release-source").exists():
            if time.monotonic() >= until:
                raise RuntimeError("release")
            time.sleep(0.01)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def listener(slot):
    import rclpy
    from go2_x5_planning import ee_trajectory_node as original
    from ocs2_msgs.msg import _mpc_observation
    from rclpy.utilities import get_rmw_implementation_identifier

    checked(original.__file__, NODE)
    sys.argv = [sys.argv[0], "--ros-args", "-p", "mode:=marker"]
    for key in PORTS:
        sys.argv += ["-p", f"{key}_topic:=/r12/{key}"]
    trace = []
    handlers = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}

    def observe(frame, kind, arg):
        if kind not in ("call", "return"):
            return
        name = frame.f_code.co_name
        module = frame.f_globals.get("__name__", "")
        obj = frame.f_locals.get("self")
        if module == original.__name__ and isinstance(obj, original.EETrajectoryManager):
            if name == "__init__" and kind == "return":
                files = {
                    sys.executable,
                    rclpy.__file__,
                    _mpc_observation.__file__,
                    original.__file__,
                }
                for line in Path("/proc/self/maps").read_text().splitlines():
                    path = line.split()[-1]
                    if path.startswith("/") and any(
                        t in path for t in ("_rclpy", "librmw", "libfast", "librosidl", "ocs2_msgs")
                    ):
                        files.add(path)
                info = dict(
                    pid=os.getpid(),
                    rmw=get_rmw_implementation_identifier(),
                    binaries={
                        n: hashlib.sha256(Path(n).read_bytes()).hexdigest() for n in sorted(files)
                    },
                )
                Path("identity.json").write_text(json.dumps(info))
                note(
                    "listener",
                    "READY",
                    mode=obj.mode,
                    idle=obj.ee_state is None
                    and obj.ee_time is None
                    and not obj.trajectory_started
                    and obj.goal is None
                    and obj.base_goal is None
                    and obj.trajectory_source is None,
                )
            elif name in ("on_observation", "on_ee_state") and kind == "return":
                msg = frame.f_locals["msg"]
                note(
                    "listener",
                    "CALLBACK",
                    stamp=msg.time,
                    dim=len(msg.state.value),
                    topic=TOPICS[int(name == "on_observation")],
                    mode=msg.mode,
                    stored=(
                        obj.observation is msg
                        if name == "on_observation"
                        else obj.reference_enabled
                        and obj.ee_state is not None
                        and obj.ee_time == msg.time
                    ),
                    idle=obj.goal is None and obj.base_goal is None and not obj.trajectory_started,
                )
            elif kind == "call" and (
                name.startswith("on_") or name.startswith("publish") or name == "_send"
            ):
                trace.append(dict(ns=CLOCK(), kind=kind, module=module, name=name))
        if module in (
            "rclpy",
            "rclpy.executors",
            "rclpy.node",
            "rclpy.context",
            "history_life",
            "go2_x5_planning.ee_trajectory_node",
        ) and name in (
            "spin",
            "spin_until_stopped",
            "shutdown",
            "remove_node",
            "destroy_node",
            "request_stop",
            "add_node",
            "run",
        ):
            trace.append(
                dict(
                    ns=CLOCK(),
                    kind=kind,
                    name=name,
                    module=module,
                    owner=type(obj).__name__,
                    signum=frame.f_locals.get("signum"),
                )
            )

    sys.setprofile(observe)
    try:
        if slot == "L1":
            original.main()
        else:
            ns = {"__name__": "history_life"}
            exec(
                compile(checked(os.environ["R12_LIFE"], LIFE), "receiver_lifecycle.py", "exec"), ns
            )
            ns["run"](rclpy, original.EETrajectoryManager)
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
            ["ros2", "launch", str(HERE / "r12_receiver.launch.py")], stdout=launch, stderr=launch
        )
        try:
            wait_until(
                proc,
                lambda: any(
                    e["kind"] == "READY" and e["mode"] == "marker" and e["idle"]
                    for e in read_log("listener")
                ),
            )
            src = group.start(
                [sys.executable, "-Bu", str(HERE / "r12_stream.py"), "source"],
                stdout=publisher,
                stderr=publisher,
            )
            wait_until(src, lambda: any(e["kind"] == "CALLBACK" for e in read_log("listener")))
            data.update(during=processes(), launch_pid=proc.pid, source_pid=src.pid)
            t0 = next(e["ns"] for e in read_log("source") if e["kind"] == "PUBLISH")
            time.sleep(
                max(
                    0,
                    (t0 + PHASE[slot] * 1_000_000 - CLOCK()) * 1e-9,
                )
            )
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
    if set(os.listdir("/dev")) - {
        "shm",
        "random",
        "urandom",
        "null",
        "zero",
        "fd",
        "stdin",
        "stdout",
        "stderr",
    }:
        raise RuntimeError("non-virtual devices")
    slot = os.environ["R12_ARM"]
    if slot != Path.cwd().name or slot not in ARMS:
        raise RuntimeError("slot")
    if sys.argv[1:] == ["listen"]:
        listener(slot)
    elif sys.argv[1:] == ["source"]:
        source()
    elif sys.argv[1:] == [slot]:
        supervise(slot)
    else:
        raise ValueError("unsupported")
