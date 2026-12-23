"""Real installed ROS reference manager with a private, synthetic source and a sink.

No solver, simulator, key publisher, arm publisher or controller is reachable.
All topics are local to the private mount, network, process and IPC namespaces.
"""

import hashlib
import json
import time
from pathlib import Path

from r8_life import isolated
from r12_stream import NODE, PORTS, checked
from r16_path import bound, inspect, reserve, world

from rua.evaluation.r1_request import validates

clock = time.monotonic_ns
PREFIX = "/r16/"
RUN = "isolated-r16"
POSE = [0.3125, 0.015625, 0.5625, 0.0, 0.0, 0.0, 1.0]


def digest(x):
    return hashlib.sha256(json.dumps(x, separators=(",", ":")).encode()).hexdigest()


def execute(ros, provider, manager, sink, log):
    from go2_x5_planning import ee_trajectory as planner
    from ocs2_msgs.msg import MpcObservation, MpcTargetTrajectories
    from std_msgs.msg import String

    def note(event, **extra):
        log.append(dict(event=event, ns=clock(), **extra))

    def sender(k, kind):
        return sink.create_publisher(kind, PREFIX + k, 10)

    ee = sender("ee_state", MpcObservation)
    obs = sender("observation", MpcObservation)
    wire = sender("trajectory_json", String)
    windows = []

    def observe(msg):
        w = [list(msg.time_trajectory), [list(s.value) for s in msg.state_trajectory]]
        windows.append(w)
        note("output", sha256=digest(w), times=w[0], dimensions=sorted({len(x) for x in w[1]}))

    sink.create_subscription(MpcTargetTrajectories, PREFIX + "target", observe, 10)

    def pump(until, seconds=2):
        end = time.monotonic() + seconds
        while not until():
            if time.monotonic() >= end:
                raise TimeoutError("private fixture")
            ros.spin_once(manager, timeout_sec=0.002)
            ros.spin_once(sink, timeout_sec=0.001)

    def owners():
        return (
            all(
                p.get_subscription_count() == 1 and sink.count_publishers(p.topic_name) == 1
                for p in (ee, obs, wire)
            )
            and manager.target_pub.get_subscription_count() == 1
            and sink.count_publishers(PREFIX + "target") == 1
        )

    pump(owners, 5)
    assert all(p.topic_name.startswith(PREFIX) for p in (ee, obs, wire, manager.target_pub))
    note("exclusive", graph=sorted(sink.get_node_names()), ports=PORTS)

    def state(t, enabled):
        msg = MpcObservation()
        msg.time = t
        msg.mode = int(enabled)
        msg.state.value = POSE
        ee.publish(msg)
        msg.state.value = [0.0, 0.0, 0.3] + [0.0] * 21
        obs.publish(msg)
        pump(
            lambda: (
                manager.ee_time == t
                and manager.observation is not None
                and manager.observation.time == t
                and manager.reference_enabled == enabled
            )
        )
        note("state_received", controller=t, enabled=enabled)

    state(9.9, False)
    pump(lambda: len(windows) > 0)
    assert len(windows[-1][0]) == 1
    state(10.0, True)
    sample = clock()
    doc = world(POSE, POSE)
    geom = inspect(POSE, POSE, doc, bound(planner, doc, POSE, 10.0))
    assert not geom["reject"]
    ticket = reserve(RUN, "fixture-1", 1, sink.get_name(), "obs:10", sample, clock(), doc)
    note(
        "registered",
        key=ticket.request.key,
        owner=ticket.request.owner,
        state=ticket.request.observation,
        valid=[ticket.request.valid_from, ticket.request.expires],
    )

    def send(blob):
        note("sent", sha256=hashlib.sha256(blob).hexdigest())
        wire.publish(String(data=blob.decode()))

    legal = (
        owners()
        and not manager.trajectory_started
        and manager.reference_enabled
        and manager.ee_time == 10.0
    )
    if not ticket.submit(clock(), "fixture-1", sink.get_name(), legal, send):
        raise ValueError("not allowed")
    pump(lambda: manager.trajectory_started)
    armed = ticket.receipt(clock(), "fixture-1", ticket.request.key)
    note("armed", correlated=armed, started=manager.bound_start)

    def bound_at(t):
        pump(lambda: any(len(w[0]) > 1 and w[0][0] == t for w in windows))
        w = next(w for w in windows if w[0][0] == t and len(w[0]) > 1)
        assert manager.bound_start == 10.0 and not manager.target_has_base
        assert validates(w, doc, 10.0, POSE) and owners()
        original = manager.trajectory.window(t, 2.0, 0.05)
        expected = [list(original[0]), [p.as_state() for p in original[1]]]
        assert len(expected[1]) == len(w[1]) and expected[0] == w[0]
        assert (
            max(
                abs(x - y)
                for a, b in zip(expected[1], w[1], strict=True)
                for x, y in zip(a, b, strict=True)
            )
            < 2e-6
        )
        note("binding_checked", epoch=manager.bound_start, controller=t, window=digest(w))

    bound_at(10.0)
    state(10.1, True)
    bound_at(10.1)
    assert ticket.cancel(clock())
    note("cancel_local", mode="synthetic disabled EE input, no HOLD key")
    state(10.2, False)
    assert not manager.trajectory_started and manager.bound_start is None
    mark = len(windows)
    pump(lambda: len(windows) >= mark + 2)
    assert all(len(w[0]) == 1 and w[1] == [POSE] for w in windows[mark:])
    state(10.3, True)
    final_time = time.monotonic() + 0.24
    pump(lambda: time.monotonic() >= final_time)
    assert not manager.trajectory_started and all(len(w[0]) == 1 for w in windows[mark:])
    assert not ticket.submit(clock(), "fixture-1", sink.get_name(), True, send)
    note("no_reactivation", after_disable=len(windows) - mark)
    Path("windows.json").write_text(json.dumps(windows))
    return dict(
        scope="synthetic private ROS, no actuators",
        node_sha=NODE,
        instance=RUN,
        submissions=sum(x["event"] == "sent" for x in log),
        armed=armed,
        windows=sum(len(w[0]) > 1 for w in windows),
        unique_windows=len({digest(w) for w in windows if len(w[0]) > 1}),
        disabled_holds=len(windows) - mark,
        solver="UNKNOWN",
        applied="UNKNOWN",
        physical="NA",
        native_cancel="UNKNOWN",
        hardware=False,
    )


def main():
    isolated()
    import rclpy
    from go2_x5_planning import ee_trajectory_node as provider

    checked(provider.__file__, NODE)
    args = ["--ros-args", "-p", "mode:=marker"]
    for key in PORTS:
        args += ["-p", f"{key}_topic:={PREFIX}{key}"]
    rclpy.init(args=args)
    manager = provider.EETrajectoryManager()
    sink = rclpy.create_node("r16_source_sink", enable_rosout=False, start_parameter_services=False)
    log = []
    try:
        summary = execute(rclpy, provider, manager, sink, log)
    finally:
        sink.destroy_node()
        manager.destroy_node()
        rclpy.shutdown()
        Path("events.jsonl").write_text("".join(json.dumps(x) + "\n" for x in log))
    Path("summary.json").write_text(json.dumps(summary))


if __name__ == "__main__":
    main()
