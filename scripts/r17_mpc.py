"""Run only the installed MPC and manager in an actuator-free R13 namespace."""

import hashlib
import json
import os
import signal
import subprocess
import time
from pathlib import Path

from r8_life import isolated
from r12_stream import NODE, PORTS, checked
from r16_path import reserve, world

from rua.harness.installation import Installation

ns = time.monotonic_ns
P = "/r17/"
events = []


def note(event, **fields):
    events.append(dict(ns=ns(), event=event, **fields))


def win(m):
    return [
        list(m.time_trajectory),
        [list(x.value) for x in m.state_trajectory],
        [list(x.value) for x in m.input_trajectory],
    ]


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def execute(ros, manager, node, proc, tag, snapshot, scenario=None):
    from go2_x5_planning.ee_trajectory import Pose
    from ocs2_msgs.msg import MpcFlattenedController, MpcObservation, MpcTargetTrajectories
    from ocs2_msgs.srv import Reset
    from rclpy.duration import Duration
    from rosidl_runtime_py.convert import message_to_ordereddict
    from std_msgs.msg import String

    def pub(topic, typ=MpcObservation):
        return node.create_publisher(typ, P + topic, 10)

    ee = pub("ee_state")
    ob = pub("observation")
    send = pub("trajectory_json", String)
    solve = pub("tick")
    service = node.create_client(Reset, P + "reset")
    windows = []
    policies = []

    def output(msg, info):
        windows.append(win(msg))
        note(
            "target_seen",
            digest=digest(windows[-1]),
            dds=info["source_timestamp"],
            seq=info["publication_sequence_number"],
        )

    def policy(msg, info):
        policies.append(msg)
        note(
            "policy_seen",
            digest=digest(win(msg.plan_target_trajectories)),
            dds=info["source_timestamp"],
            seq=info["publication_sequence_number"],
        )

    node.create_subscription(MpcTargetTrajectories, P + "target", output, 10)
    node.create_subscription(MpcFlattenedController, P + "policy", policy, 10)

    def pump(done, seconds=3, receiver=True):
        end = time.monotonic() + seconds
        while not done():
            if proc.poll() is not None or time.monotonic() > end:
                raise RuntimeError(("solver island timeout", proc.poll(), events[-2:]))
            if receiver:
                ros.spin_once(manager, timeout_sec=0.0003)
            ros.spin_once(node, timeout_sec=0.0002)

    def exclusive():
        return (
            all(
                p.get_subscription_count() == 1 and node.count_publishers(p.topic_name) == 1
                for p in (ee, ob, send, solve)
            )
            and node.count_publishers(P + "target") == 1
            and manager.target_pub.get_subscription_count() == 2
            and node.count_publishers(P + "policy") == 1
            and service.service_is_ready()
        )

    pump(exclusive, 35)
    t, meas, en = snapshot["ee"]
    assert t == snapshot["obs"][0] and en == 1

    def msg(data, delta=0):
        v = MpcObservation()
        v.time = t + delta
        v.state.value = data[1]
        v.input.value = snapshot["input"]
        v.mode = data[2]
        return v

    note(
        "exclusive",
        nodes=node.get_node_names(),
        period=manager.timer.timer_period_ns,
        clock=str(manager.timer.clock.clock_type),
        use_sim_time=manager.get_parameter("use_sim_time").value,
    )
    base = Pose.from_base_state(snapshot["obs"][1]).as_state()
    reset = Reset.Request()
    reset.reset = True
    reset.target_trajectories = manager._message([t], [Pose.from_state(meas)])
    initial = win(reset.target_trajectories)
    fault = tag.startswith("X")
    if fault:
        held = msg(snapshot["ee"], -0.1)
        held.mode = 0
        ee.publish(held)
        pump(lambda: len(windows) > 0)
        assert manager.target_pub.wait_for_all_acked(Duration(seconds=0.25))
        assert windows[-1][0] == [t - 0.1]
        note("pre_reset_hold", digest=digest(windows[-1]))
        windows.clear()
    note("reset_call", digest=digest(initial))
    f = service.call_async(reset)
    pump(f.done)
    assert f.result().done
    note("server_done")

    def tick(delta, desired):
        n = len(policies)
        note("tick", time=t + delta)
        solve.publish(msg(snapshot["obs"], delta))
        pump(lambda: len(policies) > n)
        assert win(policies[-1].plan_target_trajectories) == desired
        assert list(policies[-1].init_observation.state.value) == snapshot["obs"][1]
        note("carry", digest=digest(desired), time=policies[-1].init_observation.time)

    if fault:
        tick(0, initial)
        note("reset_replaced_old")
        windows.clear()
        t += 0.1
    if scenario is not None:
        assert tag == "WX" and not fault
        scenario(manager, node, proc, snapshot, ee, ob, send, msg, exclusive, pump, tick, windows)
    elif tag.startswith("reset"):
        tick(0, initial)
    else:
        phase = int(tag[1])
        immediate = tag[0] == "B"
        ordered = (ee, ob) if phase != 4 else (ob, ee)
        for sender in ordered:
            sender.publish(msg(snapshot["ee" if sender is ee else "obs"]))
            pump(
                lambda sender=sender: (
                    manager.ee_time == t
                    if sender is ee
                    else manager.observation is not None and manager.observation.time == t
                )
            )
            note("state", name=sender.topic_name)
        assert manager.reference_enabled
        doc = world(meas, meas, "M0" if phase == 0 else "C2")
        if "dual" in tag:
            doc["base"] = world(base, base, "M0")["ee"]

        if tag == "H0dual":
            assert (
                json.loads(Path("../inputs/assist.audit.json").read_bytes())["decision"]
                == "PRIVATE_ONLY"
            )
            doc = json.loads(Path("../inputs/assist.json").read_bytes())
            assert (
                max(
                    sum((a - b) ** 2 for a, b in zip(point["position"], meas[:3], strict=True))
                    for point in doc["ee"]["waypoints"]
                )
                < 1e-16
            )
            assert (
                max(
                    sum((a - b) ** 2 for a, b in zip(point["position"], base[:3], strict=True))
                    for point in doc["base"]["waypoints"]
                )
                < 1e-16
            )

        def ready():
            left = manager.timer.time_until_next_call() * 1e-6
            target = [51, 97, 50, 7, 50][phase]
            return target - 3 <= left <= target

        pump(ready)
        assert not windows and manager.bound_start is None and exclusive()
        # Fresh, unchanged fixture state on both channels before the final check.
        stamp = ns()
        for sender in ordered:
            sender.publish(msg(snapshot["ee" if sender is ee else "obs"]))
            ros.spin_once(manager, timeout_sec=0.001)
        ticket = reserve(tag, "private-1", 1, node.get_name(), "snap:" + str(t), stamp, ns(), doc)
        note("permit", key=ticket.request.key, expiry=ticket.request.expires, observed=stamp)

        def submit(blob):
            note("submit", phase_remaining_ms=manager.timer.time_until_next_call() * 1e-6)
            send.publish(String(data=blob.decode()))

        scope = (str(proc.pid), tag + "-epoch")
        owner = node.get_name()
        permit = Installation(ticket, *scope, ns() + 1_000_000_000, 14 if "dual" in tag else 7)
        assert permit.send(ns(), *scope, owner, f.result().done, exclusive(), submit)
        assert not permit.send(ns(), *scope, owner, True, True, submit)
        note("duplicate_blocked", scope=scope, until=permit.until)
        pump(lambda: manager.trajectory_started)
        assert ticket.receipt(ns(), "private-1", ticket.request.key)
        note("armed", bound=manager.bound_start)
        assert (manager.bound_start == t) == immediate
        pump(lambda: len(windows) > 0)
        assert manager.bound_start == t
        assert manager.target_pub.wait_for_all_acked(Duration(seconds=0.25))
        note("bound", start=manager.bound_start)

        def carry(delta, index):
            w = windows[-1]
            assert permit.window(ns(), *scope, index, digest(w), len(w[1][0]))
            tick(delta, w)
            assert permit.carried(
                ns(), *scope, index, digest(win(policies[-1].plan_target_trajectories))
            )

        carry(0, 1)
        ob.publish(msg(snapshot["obs"], 0.1))
        ee.publish(msg(snapshot["ee"], 0.1))
        pump(lambda: manager.observation.time == t + 0.1 and manager.ee_time == t + 0.1)
        pump(lambda: any(w[0][0] == t + 0.1 for w in windows))
        assert manager.target_pub.wait_for_all_acked(Duration(seconds=0.25))
        carry(0.1, 2)
        permit.cancel(ns())
        note(
            "local_revoke",
            sent=ticket.sent is not None,
            account=permit.outcome(),
            ledger=permit.journal,
        )
        assert not permit.window(ns(), *scope, 3, digest(windows[0]), permit.width)
        note("late_window_refused")
        stop = msg(snapshot["ee"], 0.2)
        stop.mode = 0
        ee.publish(stop)
        pump(lambda: not manager.reference_enabled)
        pump(lambda: windows[-1][0] == [t + 0.2])
        assert manager.target_pub.wait_for_all_acked(Duration(seconds=0.25))
        tick(0.2, windows[-1])
        note("disabled_hold_carry")
        count = len(windows)
        ee.publish(msg(snapshot["ee"], 0.3))
        pump(lambda: manager.reference_enabled)
        until = ns() + 220_000_000
        pump(lambda: ns() >= until)
        assert len(windows) == count and not manager.trajectory_started
        note("no_revival")
    Path("policy.json").write_text(
        json.dumps([message_to_ordereddict(m) for m in policies], allow_nan=False)
    )
    Path("windows.json").write_text(json.dumps(windows))
    return dict(
        tag=tag,
        observations=len(policies),
        window_count=len(windows),
        solver=True,
        scope="isolated replay of fixed observation, no MRT or dynamics",
        reset=digest(initial),
        first=digest(win(policies[0].plan_target_trajectories)),
        snapshot=snapshot["source"],
    )


def main(scenario=None):
    isolated()
    import rclpy
    from go2_x5_planning import ee_trajectory_node as provider

    checked(provider.__file__, NODE)
    tag = os.environ["TAG"]
    snap = json.loads(Path("../inputs/snapshot.json").read_bytes())
    exe = Path(os.environ["MPC"])
    assert (
        hashlib.sha256(exe.read_bytes()).hexdigest()
        == "865fde62f2c17bde7bcb1e53643bc676aa0f7c35b003645de297d154b832e5be"
    )
    args = [
        str(exe),
        "--ros-args",
        "-p",
        "taskFile:=" + os.environ["TASK"],
        "-p",
        "urdfFile:=" + os.environ["URDF"],
        "-p",
        "libFolder:=" + os.environ["OCS2_CODEGEN_DIR"],
    ]
    for name in ("observation", "target", "policy", "reset", "mode_schedule"):
        args += [
            "-r",
            "mobile_manipulator_mpc_"
            + name
            + ":="
            + P
            + ("tick" if name == "observation" else name),
        ]
    cfg = ["--ros-args", "-p", "mode:=marker"]
    for key in PORTS:
        cfg += ["-p", f"{key}_topic:={P}{key}"]
    rclpy.init(args=cfg)

    class Observed(provider.EETrajectoryManager):
        def on_trajectory_json(self, m):
            note("receive", raw=hashlib.sha256(m.data.encode()).hexdigest())
            super().on_trajectory_json(m)
            note("queue", bound=self.bound_start)
            if (
                tag.startswith("B")
                and self.trajectory_started
                and self.reference_enabled
                and self.observation.time == self.ee_time
            ):
                self.publish_trajectory()

        def _send(self, m):
            note(
                "publish_begin",
                bound=self.bound_start,
                start=m.time_trajectory[0],
                dimension=len(m.state_trajectory[0].value),
            )
            super()._send(m)
            note("publish_end")

    manager = Observed()
    node = rclpy.create_node("r17_inert", enable_rosout=False, start_parameter_services=False)
    with Path("solver.log").open("xb") as log:
        proc = subprocess.Popen(args, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        try:
            result = execute(rclpy, manager, node, proc, tag, snap, scenario)
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            rc = proc.wait(timeout=8)
            note("exit", rc=rc)
            Path("events.jsonl").write_text("".join(json.dumps(r) + "\n" for r in events))
            node.destroy_node()
            manager.destroy_node()
            rclpy.shutdown()
    assert rc == 0
    Path("summary.json").write_text(json.dumps(result))


if __name__ == "__main__":
    main()
