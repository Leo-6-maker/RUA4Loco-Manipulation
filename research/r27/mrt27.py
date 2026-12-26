"""Counterfactual command streams on recorded sensors, with no actuator process."""

import json
import math
import os
import signal
import subprocess
import time
from pathlib import Path

from r8_life import isolated
from r12_stream import NODE, checked


def main():
    isolated()
    import rclpy as ros
    from go2_x5_planning import ee_trajectory_node as installed
    from go2_x5_planning.ee_trajectory import Pose
    from nav_msgs.msg import Odometry
    from ocs2_msgs.msg import MpcFlattenedController
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String
    from trajectory_msgs.msg import JointTrajectory

    checked(installed.__file__, NODE)
    fixture = json.loads(Path("../source.json").read_text())
    samples = fixture["trajectory"]
    act = os.environ["ARM"] == "active"
    ros.init(args=["--ros-args", "-p", "mode:=marker"])
    owner = installed.EETrajectoryManager()
    node = ros.create_node("isolated_history", enable_rosout=False, start_parameter_services=False)
    qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    mode = node.create_publisher(String, "/go2_x5/arm/mode/state", qos)
    arm = node.create_publisher(JointState, "/go2_x5/arm/state", 10)
    odom = node.create_publisher(Odometry, "/go2_x5/slam/odom_mocap", 10)
    clock = time.monotonic
    start = clock()
    data = []
    policies = []
    commands = []
    requests = []
    windows = []

    def record(event, *args):
        data.append([clock() - start, event, *args])

    def on_command(msg):
        cmd = msg.points[0]
        commands.append([clock() - start, list(cmd.positions), list(cmd.velocities)])

    def on_policy(msg):
        w = msg.plan_target_trajectories
        policies.append(
            [
                clock() - start,
                msg.init_observation.time,
                w.time_trajectory[0],
                len(w.time_trajectory),
                list(w.state_trajectory[-1].value),
            ]
        )

    base = "/r27_no_actuator"
    node.create_subscription(JointTrajectory, base + "/cmd", on_command, 50)
    node.create_subscription(String, base + "/request", lambda v: requests.append(v.data), 10)
    node.create_subscription(
        MpcFlattenedController, "/mobile_manipulator_mpc_policy", on_policy, 10
    )
    executor = ros.executors.SingleThreadedExecutor()
    executor.add_node(owner)
    executor.add_node(node)

    def exclusive():
        return (
            node.count_publishers("/mobile_manipulator_mpc_target") == 1
            and node.count_subscribers(base + "/cmd") == 1
            and node.count_subscribers(base + "/base") == 0
            and node.count_publishers(base + "/cmd") == 1
            and arm.get_subscription_count() == 1
            and odom.get_subscription_count() == 1
            and mode.get_subscription_count() == 1
            and owner.target_pub.get_subscription_count() == 1
            and node.count_publishers("/mobile_manipulator_mpc_policy") == 1
            and node.count_subscribers("/mobile_manipulator_mpc_policy") >= 2
        )

    procs = []

    def start_node(name, flags):
        args = [os.environ[name], "--ros-args"]
        for key, path in [
            ("taskFile", "TASK"),
            ("urdfFile", "URDF"),
            ("libFolder", "OCS2_CODEGEN_DIR"),
        ]:
            args.extend(["-p", key + ":=" + os.environ[path]])
        with open(name + ".log", "xb") as log:
            procs.append(
                subprocess.Popen(args + flags, stdout=log, stderr=log, stdin=subprocess.DEVNULL)
            )

    def spin():
        assert not requests and all(proc.poll() is None for proc in procs)
        executor.spin_once(timeout_sec=0.0004)

    def until(test, limit):
        end = clock() + limit
        while not test():
            assert clock() < end, (
                node.get_node_names(),
                node.get_topic_names_and_types(),
                len(policies),
                len(commands),
            )
            spin()

    def feed(i):
        vals = samples[i]
        m = JointState()
        m.position = vals[7:13]
        m.velocity = vals[13:19]
        o = Odometry()
        p = o.pose.pose
        p.position.x, p.position.y, p.position.z = vals[:3]
        p.orientation.w, p.orientation.x, p.orientation.y, p.orientation.z = vals[3:7]
        arm.publish(m)
        odom.publish(o)

    try:
        assert not Path("/dev/input").exists()
        start_node("MPC", [])
        until(lambda: node.count_publishers("/mobile_manipulator_mpc_policy") == 1, 20)
        start_node(
            "BRIDGE",
            [
                "-p",
                "command_topic:=" + base + "/cmd",
                "-p",
                "base_command_topic:=" + base + "/base",
                "-r",
                "/go2_x5/arm/mode/request:=" + base + "/request",
            ],
        )
        until(exclusive, 20)
        record("graph", node.get_node_names(), node.get_topic_names_and_types())
        isolated()
        assert not set(node.get_node_names()) - {
            "go2_x5_ee_trajectory_manager",
            "isolated_history",
            "go2_x5_ocs2",
            "mobile_manipulator_mpc",
        }
        mode.publish(String(data="OCS2"))
        feed(0)
        until(
            lambda: bool(policies and commands and owner.reference_enabled and owner.observation),
            0.95,
        )
        prev = policies[-1][4]
        assert len(prev) == 7
        record("reset", prev)
        ref0 = policies[-1][2]
        sent = []
        anchor = clock()
        for i in range(0, 1201):
            while clock() < anchor + i * 0.01:
                spin()
            assert clock() - anchor - i * 0.01 < 0.1
            feed(i)
            if i % 25 == 0:
                assert exclusive() and clock() - start - commands[-1][0] < 0.1
            if i not in (400, 770):
                continue
            current = owner.observation.time
            record("decision", i, current, act)
            if i == 770 and not act:
                continue
            assert (
                owner.reference_enabled
                and not owner.trajectory_started
                and not owner.has_goal()
                and not owner.target_has_base
            )
            assert exclusive() and policies[-1][4] == prev
            cmd = fixture["increments"][int(i == 770)]
            assert math.dist(cmd, [0] * 3) <= 10
            times = [current + 0.05 * j for j in range(51)]
            values = []
            for j in range(51):
                f = j / 50
                xyz = [
                    v + 0.001 * u * f**3 * (10 - 15 * f + 6 * f**2)
                    for v, u in zip(prev[:3], cmd, strict=True)
                ]
                values.append(Pose.from_state(xyz + prev[3:]))
            w = owner._message(times, values)
            last = list(w.state_trajectory[-1].value)
            assert list(w.state_trajectory[0].value) == prev
            assert not sent or times[0] > sent[-1] + 2.5
            owner._send(w)
            windows.append([times, [list(x.value) for x in w.state_trajectory]])
            record("send", times[0], last)
            sent.append(times[0])
            prev = last
        assert exclusive() and not requests
        for t, (_, poses) in zip(sent, windows, strict=True):
            matches = [v for v in policies if v[2] == t and v[3] == 51 and v[4] == poses[-1]]
            assert matches and commands[-1][0] > matches[0][0]
            record("matched", t, len(matches), matches[0][0])
        assert len(sent) == 1 + int(act)
        assert all(v[2] in [ref0, *sent] for v in policies)
        record("complete", len(commands), len(policies))
    finally:
        for p in reversed(procs):
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
        for p in procs:
            record("exit", p.wait(timeout=5))
        for name, content in [
            ("events", data),
            ("policies", policies),
            ("commands", commands),
            ("requests", requests),
            ("windows", windows),
        ]:
            Path(name + ".json").write_text(json.dumps(content, allow_nan=False))
        executor.shutdown()
        owner.destroy_node()
        node.destroy_node()
        ros.shutdown()
    assert all(p.returncode == 0 for p in procs)


if __name__ == "__main__":
    main()
