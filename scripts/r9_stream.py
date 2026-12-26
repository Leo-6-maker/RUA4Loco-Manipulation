"""Private measurement only. No recording input, planner, actuator or command topics."""

import hashlib
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

from r8_life import HERE, isolated, processes

TOPIC = "/r9_lab/measurement"
CLOCK = time.monotonic_ns


def note(file, kind, **record):
    with Path(file + ".jsonl").open("a") as f:
        f.write(json.dumps(dict(ns=CLOCK(), kind=kind, **record)) + "\n")


def identity(rclpy):
    from ocs2_msgs.msg import _mpc_observation
    from rclpy.utilities import get_rmw_implementation_identifier

    libs = set()
    for line in Path("/proc/self/maps").read_text().splitlines():
        name = line.split()[-1]
        if name.startswith("/") and any(
            tag in name for tag in ("_rclpy", "librmw", "libfast", "librosidl", "ocs2_msgs")
        ):
            libs.add(name)
    paths = [sys.executable, rclpy.__file__, _mpc_observation.__file__, *sorted(libs)]
    doc = dict(
        python=sys.version,
        executor=type(rclpy.get_global_executor()).__name__,
        rmw=get_rmw_implementation_identifier(),
        path=sys.path,
        env={
            v: os.environ.get(v)
            for v in (
                "AMENT_PREFIX_PATH",
                "LD_LIBRARY_PATH",
                "PYTHONPATH",
                "FASTDDS_BUILTIN_TRANSPORTS",
                "ROS_DOMAIN_ID",
            )
        },
        binaries={k: hashlib.sha256(Path(k).read_bytes()).hexdigest() for k in paths},
    )
    if doc["rmw"] != "rmw_fastrtps_cpp" or doc["executor"] != "SingleThreadedExecutor":
        raise RuntimeError("unregistered runtime")
    Path("identity.json").write_text(json.dumps(doc, indent=2))


def participant(mode):
    import rclpy
    from ocs2_msgs.msg import MpcObservation

    rclpy.init()
    accepting = mode == "listen"
    name = "listener" if accepting else "source"
    node = rclpy.create_node("r9_lab_" + name, enable_rosout=False, start_parameter_services=False)
    note(name, "INIT", pid=os.getpid(), pgid=os.getpgid(0))
    try:
        if accepting:

            def on_sample(msg):
                note(name, "CALLBACK", seq=int(msg.time), dim=len(msg.state.value))

            node.create_subscription(MpcObservation, TOPIC, on_sample, 10)
            identity(rclpy)
            note(name, "READY", ok=rclpy.ok())
            rclpy.spin(node)
        else:
            pub = node.create_publisher(MpcObservation, TOPIC, 10)
            until = time.monotonic() + 10
            while not pub.get_subscription_count() and time.monotonic() < until:
                time.sleep(0.01)
            if pub.get_subscription_count() != 1:
                raise RuntimeError("expected one measurement receiver")
            msg = MpcObservation()
            msg.state.value = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
            count = {"D1-S": 1, "D2-D": 200, "D2-A": 300}[mode]
            origin = CLOCK()
            for i in range(count):
                delay = (origin + i * 5_000_000 - CLOCK()) * 1e-9
                if delay > 0:
                    time.sleep(delay)
                msg.time = float(i + 1)
                pub.publish(msg)
                note(name, "PUBLISH", seq=i + 1)
            note(name, "STOPPED")
            until = time.monotonic() + 10
            while not Path("release-source").exists():
                if time.monotonic() >= until:
                    raise RuntimeError("no supervisor release")
                time.sleep(0.01)
    except KeyboardInterrupt:
        note(name, "INTERRUPT", ok=rclpy.ok())
    finally:
        note(name, "FINALLY", ok=rclpy.ok())
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        note(name, "END", ok=rclpy.ok())


def read_log(name):
    path = Path(name + ".jsonl")
    if not path.exists():
        return []
    data = path.read_bytes()
    return [json.loads(row) for row in data.split(b"\n")[:-1]]


def wait_until(process, predicate):
    deadline = time.monotonic() + 14
    while time.monotonic() < deadline:
        if predicate():
            return
        if process.poll() is not None:
            break
        time.sleep(0.001)
    raise RuntimeError("missing participant evidence")


def supervise(slot):
    from rua.evaluation.lifecycle import Owned, outcome

    group = Owned()
    data = dict(slot=slot, before=processes())
    src = None
    with Path("launch.log").open("xb") as launch, Path("publisher.log").open("xb") as publisher:
        proc = group.start(
            ["ros2", "launch", str(HERE / "r9_receiver.launch.py")], stdout=launch, stderr=launch
        )
        try:
            wait_until(proc, lambda: any(e["kind"] == "READY" for e in read_log("listener")))
            src = group.start(
                [sys.executable, "-Bu", __file__, slot], stdout=publisher, stderr=publisher
            )
            wait_until(src, lambda: any(e["kind"] == "CALLBACK" for e in read_log("listener")))
            data.update(during=processes(), launch_pid=proc.pid, source_pid=src.pid)
            if slot == "D1-S":
                wait_until(src, lambda: any(e["kind"] == "STOPPED" for e in read_log("source")))
            else:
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
    if len(sys.argv) == 3 and sys.argv[1] == "supervise":
        supervise(sys.argv[2])
    elif len(sys.argv) == 2 and sys.argv[1] in ("listen", "D1-S", "D2-D", "D2-A"):
        participant(sys.argv[1])
    else:
        raise ValueError("unsupported role")
