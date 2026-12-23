"""R13 marker manager, historical WBC/HOLD source and independent target recorder."""

import hashlib
import json
import math
import os
import signal
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

from r8_life import HERE, isolated, processes
from r9_stream import CLOCK, note, read_log, wait_until
from r12_stream import LIFE, NODE, PORTS, checked

PREFIX = "/" + os.environ["R13_NAME"] + "/"
TOPICS = (PREFIX + "ee_state", PREFIX + "observation")
TARGET = PREFIX + "target"
MANAGER = "go2_x5_ee_trajectory_manager"


def listener(slot):
    import rclpy
    from go2_x5_planning import ee_trajectory_node as original
    from ocs2_msgs.msg import _mpc_observation
    from rclpy.utilities import get_rmw_implementation_identifier

    checked(original.__file__, NODE)
    sys.argv = [sys.argv[0], "--ros-args", "-p", "mode:=marker"]
    for key in PORTS:
        sys.argv += ["-p", f"{key}_topic:={PREFIX}{key}"]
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
                    state=list(msg.state.value),
                    dim=len(msg.state.value),
                    topic=TOPICS[int(name == "on_observation")],
                    mode=msg.mode,
                    stored=(
                        obj.observation is msg
                        if name == "on_observation"
                        else obj.reference_enabled == bool(msg.mode)
                        and obj.ee_state is not None
                        and obj.ee_time == msg.time
                    ),
                    idle=obj.goal is None and obj.base_goal is None and not obj.trajectory_started,
                )
            elif kind == "call" and (
                name.startswith("on_") or name.startswith("publish") or name == "_send"
            ):
                trace.append(dict(ns=CLOCK(), kind=kind, module=module, name=name))
                if name == "_send":
                    note("listener", "SEND", **payload(frame.f_locals["msg"]))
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
        if os.environ["R13_ENTRY"] == "original":
            original.main()
        else:
            ns = {"__name__": "history_life"}
            exec(
                compile(checked(os.environ["R13_LIFE"], LIFE), "receiver_lifecycle.py", "exec"), ns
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


def payload(msg):
    return dict(
        times=list(msg.time_trajectory),
        states=[list(x.value) for x in msg.state_trajectory],
        inputs=[list(x.value) for x in msg.input_trajectory],
    )


def verify_graph(node):
    expected = {
        TARGET: ([MANAGER], ["r13_recorder"]),
        TOPICS[0]: (["r13_source"], [MANAGER]),
        TOPICS[1]: (["r13_source"], [MANAGER]),
    }
    names = node.get_node_names()
    if len(set(names)) != len(names) or set(names) - {MANAGER, "r13_source", "r13_recorder"}:
        raise RuntimeError(f"unexpected node {names}")
    # Participant and node metadata are separate DDS discoveries. No replay
    # until name-based discovery *and* independent endpoint identity agree.
    if not Path("ready").exists():
        if len(names) != 3:
            return False
        for name, expected_topics in [("r13_source", set(TOPICS)), (MANAGER, {TARGET})]:
            announced = {k for k, _ in node.get_publisher_names_and_types_by_node(name, "/")}
            if not expected_topics <= announced:
                return False
        if not set(TOPICS) <= {
            k for k, _ in node.get_subscriber_names_and_types_by_node(MANAGER, "/")
        }:
            return False
    observed = {}
    for topic, types in node.get_topic_names_and_types():
        if topic in ("/parameter_events", "/rosout"):
            continue
        if topic not in [PREFIX + p for p in PORTS]:
            raise RuntimeError(f"unexpected topic {topic}")
        pubs = [p.node_name for p in node.get_publishers_info_by_topic(topic)]
        subs = [p.node_name for p in node.get_subscriptions_info_by_topic(topic)]
        wanted = expected.get(
            topic, ([MANAGER], []) if topic.endswith("planned_path") else ([], [MANAGER])
        )
        if (
            len(pubs) > 1
            or len(subs) > 1
            or not set(pubs) <= set(wanted[0])
            or not set(subs) <= set(wanted[1])
        ):
            raise RuntimeError(f"unexpected endpoints {topic} {pubs} {subs}")
        observed[topic] = dict(pubs=pubs, subs=subs, types=types)
    full = all(
        k in observed and (observed[k]["pubs"], observed[k]["subs"]) == pair
        for k, pair in expected.items()
    )
    note("graph", "CHECK", nodes=names, endpoints=observed, full=full)
    return full


def recorder():
    import rclpy
    from ocs2_msgs.msg import MpcTargetTrajectories
    from rclpy.qos import DurabilityPolicy, QoSProfile

    rclpy.init()
    node = rclpy.create_node("r13_recorder", enable_rosout=False, start_parameter_services=False)
    try:
        node.create_subscription(
            MpcTargetTrajectories,
            TARGET,
            lambda m: note("received", "HOLD", **payload(m)),
            QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )
        start = CLOCK()
        next_check = 0
        while not Path("end-record").exists():
            if CLOCK() - start > 30_000_000_000:
                raise TimeoutError("recorder")
            if CLOCK() >= next_check:
                if verify_graph(node) and not Path("ready").exists():
                    Path("ready").touch(exist_ok=False)
                next_check = CLOCK() + 20_000_000
            rclpy.spin_once(node, timeout_sec=0.005)
        verify_graph(node)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def source():
    import rclpy
    from ocs2_msgs.msg import MpcObservation

    samples = json.loads(checked("samples.json", os.environ["R13_SHA"]))
    rclpy.init()
    node = rclpy.create_node("r13_source", enable_rosout=False, start_parameter_services=False)
    try:
        sends = [node.create_publisher(MpcObservation, t, 10) for t in TOPICS]
        deadline = time.monotonic() + 10
        while not (Path("ready").exists() and all(p.get_subscription_count() == 1 for p in sends)):
            if Path("abort").exists() or Path("end-source").exists():
                raise RuntimeError("revoked before discovery")
            if time.monotonic() >= deadline:
                raise TimeoutError("endpoints")
            time.sleep(0.003)
        start = CLOCK()
        note("source", "START", origin=start)
        for delta, j, stamp, state, mode in samples:
            if (
                j not in (0, 1)
                or len(state) != (7, 12)[j]
                or not all(map(math.isfinite, [stamp, *state]))
            ):
                raise ValueError("input identity")
            msg = MpcObservation()
            msg.time = stamp
            msg.state.value = state
            msg.mode = mode
            due = start + delta
            time.sleep(max(0, (due - CLOCK()) / 1e9))
            if Path("abort").exists():
                raise RuntimeError("graph lost")
            sends[j].publish(msg)
            note("source", "PUBLISH", channel=j, stamp=stamp, due=due, mode=mode)
        note("source", "END")
        while not Path("end-source").exists():
            if CLOCK() - start > 18_000_000_000:
                raise TimeoutError("release")
            time.sleep(0.01)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def supervise(slot):
    from contextlib import ExitStack

    from rua.evaluation.lifecycle import Owned, outcome

    group = Owned()
    processes_owned = {}
    account = dict(slot=slot, before=processes(), supervisor=os.getpid())
    with ExitStack() as stack:

        def launch(key, cmd):
            log = stack.enter_context(Path(key + ".log").open("xb"))
            child = group.start(cmd, stdout=log, stderr=log)
            processes_owned[key] = child
            return child

        def check():
            for key, p in processes_owned.items():
                if p.poll() is not None:
                    Path("abort").touch()
                    raise RuntimeError(f"{key} early exit")

        manager = launch("launch", ["ros2", "launch", str(HERE / "r13_receiver.launch.py")])
        try:
            wait_until(
                manager,
                lambda: any(
                    v["kind"] == "READY" and v["idle"] and v["mode"] == "marker"
                    for v in read_log("listener")
                ),
            )
            driver = [sys.executable, "-Bu", str(Path(__file__).resolve())]
            launch("record", driver + ["record"])
            launch("source", driver + ["source"])
            deadline = CLOCK() + 14_000_000_000
            while not read_log("source"):
                check()
                if CLOCK() > deadline:
                    raise TimeoutError("no samples")
                time.sleep(0.003)
            t0 = read_log("source")[0]["origin"]
            account.update(during=processes(), origin=t0)
            last = json.loads(Path("samples.json").read_bytes())[-1][0]
            when = (
                t0 + last + (-160_000_000 if os.environ["R13_PHASE"] == "active" else 310_000_000)
            )
            account["planned"] = when
            while CLOCK() < when:
                check()
                time.sleep(min(0.004, max(0, (when - CLOCK()) / 1e9)))
            check()
            account["request"] = CLOCK()
        finally:
            account["closure"] = asdict(group.close(manager))
            for key in ("source", "record"):
                if key in processes_owned:
                    Path("end-" + key).touch()
                    child = processes_owned[key]
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                    account[key] = asdict(group.close(child))
            account["pids"] = {k: v.pid for k, v in processes_owned.items()}
            account["after"] = processes()
            logs = Path("launch.log").read_text()
            leaf = (
                0
                if logs.count("process has finished cleanly") == 1
                and "process has died" not in logs
                else None
            )
            codes = {k: p.returncode for k, p in processes_owned.items()}
            codes["manager"] = leaf
            account["codes"] = codes
            account["status"] = outcome(
                manager.returncode,
                codes,
                {"manager", "record", "source", "launch"},
                traceback="Traceback" in logs,
                forced=account["closure"]["signals"] != ("SIGINT",)
                or any(account.get(k, {}).get("signals") for k in ("record", "source")),
            )
            Path("account.json").write_text(json.dumps(account))
    if account["status"] != "CLEAN":
        raise RuntimeError("bad exit")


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
        raise RuntimeError("unexpected device")
    slot = os.environ["R13_ARM"]
    if Path.cwd().name != slot or slot not in ("A1-1", "A1-2", "A1-3", "A1-4"):
        raise ValueError("slot")
    {
        "listen": lambda: listener(slot),
        "source": source,
        "record": recorder,
        slot: lambda: supervise(slot),
    }[sys.argv[1]]()
