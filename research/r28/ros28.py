"""Installed manager and bridge with one private MuJoCo consumer. Never launch outside the island."""

import json
import math
import os
import signal
import socket
import struct
import subprocess
import time
from pathlib import Path

from r8_life import isolated
from r12_stream import NODE, checked


def main():
    isolated()
    import rclpy as ros
    from geometry_msgs.msg import PoseStamped
    from go2_x5_planning import ee_trajectory_node as installed
    from nav_msgs.msg import Odometry
    from ocs2_msgs.msg import MpcFlattenedController
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String
    from trajectory_msgs.msg import JointTrajectory

    env = os.environ
    study = int(env["STUDY"])
    window = int(env["WINDOW"])
    assert study in (0, 7, 14) and 10 <= window <= 50
    checked(installed.__file__, NODE)
    ros.init(args=["--ros-args", "-p", "mode:=marker"])
    owner = installed.EETrajectoryManager()
    node = ros.create_node("private_plant", enable_rosout=False, start_parameter_services=False)
    qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    mode = node.create_publisher(String, "/go2_x5/arm/mode/state", qos)
    arm = node.create_publisher(JointState, "/go2_x5/arm/state", 10)
    odom = node.create_publisher(Odometry, "/go2_x5/slam/odom_mocap", 10)
    topic = "/go2_x5/" + ("base" if study == 14 else "ee") + "/goal"
    goal = node.create_publisher(PoseStamped, topic, 1) if study else None
    clock = time.monotonic
    events, policies, commands, requests, samples = [], [], [], [], []
    local, remote = socket.socketpair(type=socket.SOCK_SEQPACKET)
    local.setblocking(False)
    procs = []
    epoch = -1
    state = 0
    arm_time = 0

    def record(*v):
        events.append([clock(), *v])

    def control(msg):
        p = msg.points[0]
        now = clock()
        stamp = msg.header.stamp.sec + 1e-9 * msg.header.stamp.nanosec
        age = time.time() - stamp
        u = [*p.positions, *p.velocities]
        commands.append([now, epoch, state, age, *u])
        if state != 2 or stamp < arm_time:
            return
        assert 0 <= age < 0.1 and len(u) == 12 and all(map(math.isfinite, u))
        assert msg.joint_names == [f"x5_joint{i + 1}" for i in range(6)]
        local.send(struct.pack("15d", epoch, now, len(commands), *u))

    def policy(msg):
        w = msg.plan_target_trajectories
        assert len(w.time_trajectory) == 1
        policies.append(
            [
                clock(),
                epoch,
                state,
                msg.init_observation.time,
                w.time_trajectory[0],
                list(w.state_trajectory[0].value),
            ]
        )

    prefix = "/private_r28"
    node.create_subscription(JointTrajectory, prefix + "/arm", control, 50)
    node.create_subscription(String, prefix + "/stop", lambda m: requests.append(m.data), 10)
    node.create_subscription(MpcFlattenedController, "/mobile_manipulator_mpc_policy", policy, 20)
    executor = ros.executors.SingleThreadedExecutor()
    executor.add_node(owner)
    executor.add_node(node)

    def exclusive():
        return (
            node.count_publishers("/mobile_manipulator_mpc_target") == 1
            and owner.target_pub.get_subscription_count() == 1
            and node.count_publishers(prefix + "/arm") == 1
            and node.count_subscribers(prefix + "/arm") == 1
            and node.count_subscribers(prefix + "/base") == 0
            and node.count_publishers("/go2_x5/ee/marker_target") == 0
            and node.count_publishers("/go2_x5/ee/trajectory_json") == 0
            and node.count_publishers("/go2_x5/ee/goal") == int(study == 7)
            and node.count_publishers("/go2_x5/base/goal") == int(study == 14)
            and (not goal or goal.get_subscription_count() == 1)
            and arm.get_subscription_count()
            == odom.get_subscription_count()
            == mode.get_subscription_count()
            == 1
            and node.count_publishers("/mobile_manipulator_mpc_policy") == 1
            and node.count_subscribers("/mobile_manipulator_mpc_policy") >= 2
        )

    def start(key, flags):
        args = [env[key], "--ros-args"]
        for p, k in [("taskFile", "TASK"), ("urdfFile", "URDF"), ("libFolder", "OCS2_CODEGEN_DIR")]:
            args += ["-p", p + ":=" + env[k]]
        with open(key + ".log", "xb") as f:
            procs.append(
                subprocess.Popen(args + flags, stdout=f, stderr=f, stdin=subprocess.DEVNULL)
            )

    def spin():
        assert not requests and all(p.poll() is None for p in procs)
        executor.spin_once(timeout_sec=0.00025)

    def until(test):
        limit = clock() + 20
        while not test():
            assert clock() < limit, node.get_node_names()
            spin()

    def feed(s):
        m = JointState()
        m.position = list(s[12:18])
        m.velocity = list(s[30:36])
        o = Odometry()
        p = o.pose.pose
        p.position.x, p.position.y, p.position.z = s[64:67]
        p.orientation.w, p.orientation.x, p.orientation.y, p.orientation.z = s[54:58]
        v = o.twist.twist
        v.linear.x, v.linear.y, v.linear.z = s[67:70]
        v.angular.x, v.angular.y, v.angular.z = s[58:61]
        arm.publish(m)
        odom.publish(o)

    plant = None
    try:
        assert not Path("/dev/input").exists()
        start("MPC", [])
        until(lambda: node.count_publishers("/mobile_manipulator_mpc_policy") == 1)
        start(
            "BRIDGE",
            [
                "-p",
                "command_topic:=" + prefix + "/arm",
                "-p",
                "base_command_topic:=" + prefix + "/base",
                "-r",
                "/go2_x5/arm/mode/request:=" + prefix + "/stop",
            ],
        )
        until(exclusive)
        names = set(node.get_node_names())
        record("graph", sorted(names), node.get_topic_names_and_types())
        isolated()
        assert names == {
            "go2_x5_ee_trajectory_manager",
            "private_plant",
            "go2_x5_ocs2",
            "mobile_manipulator_mpc",
        }
        with open("plant.log", "xb") as f:
            plant = subprocess.Popen(
                [
                    env["EXE"],
                    env["SCENE"],
                    env["TASK"],
                    "cache",
                    env["URDF"],
                    env["PH"],
                    env["SHIFT"],
                    "750",
                ],
                env={**env, "PAIR_FD": str(remote.fileno())},
                pass_fds=(remote.fileno(),),
                stdout=f,
                stderr=f,
                stdin=subprocess.DEVNULL,
            )
        remote.close()
        sent = False
        reset = None
        expected = -100
        last = clock()
        while True:
            try:
                raw = local.recv(704)
            except BlockingIOError:
                assert clock() - last < (0.1 if samples else 15), "missing feedback"
                spin()
                continue
            if not raw:
                break
            last = clock()
            row = struct.unpack("88d", raw)
            epoch, n, new = map(int, row[:3])
            assert (
                n + epoch * 1500 == expected
                and 0 <= last - row[3] < 0.1
                and all(map(math.isfinite, row))
            )
            expected += 1
            s = row[5:77]
            xyz = row[77:80]
            samples.append([last, *row[:5], *xyz, *row[84:]])
            feed(s)
            if new != state:
                state = new
                if new == 2:
                    assert not owner.reference_enabled and not owner.has_goal()
                    arm_time = time.time()
                    sent = False
                    reset = None
                    first = len(policies)
                mode.publish(String(data={1: "HOME", 2: "OCS2", 3: "HOLD"}[state]))
                record("mode", epoch, n, state)
            if n % 40 == 0:
                assert exclusive() and set(node.get_node_names()) == names
            if (
                state == 2
                and len(policies) > first
                and row[86]
                and owner.reference_enabled
                and owner.observation
            ):
                if reset is None:
                    reset = policies[first][-1]
                    assert len(reset) == 7
                    record("reset", epoch, n, reset)
                if goal and not sent and window <= n < 195:
                    ee = owner.ee_state.as_state()
                    gap = math.dist(reset[:3], xyz)
                    age = abs(owner.observation.time - owner.ee_time)
                    fresh = (
                        age < 0.03
                        and last - policies[-1][0] < 0.03
                        and last - commands[-1][0] < 0.03
                    )
                    ok = (
                        fresh
                        and max(gap, math.dist(xyz, ee[:3]), math.dist(reset[:3], ee[:3])) <= 0.01
                        and min(s[13], s[14], row[84], row[85]) >= 0
                    )
                    record("check", epoch, n, gap, age, ok)
                    if ok:
                        assert (
                            exclusive()
                            and not requests
                            and not owner.trajectory_started
                            and not owner.has_goal()
                            and not owner.target_has_base
                        )
                        assert policies[-1][-1] == reset
                        q = owner.base_state().as_state() if study == 14 else ee
                        m = PoseStamped()
                        m.header.frame_id = "world"
                        m.header.stamp = node.get_clock().now().to_msg()
                        p = m.pose
                        p.position.x, p.position.y, p.position.z = q[:3]
                        p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w = q[3:]
                        sent = True
                        goal.publish(m)
                        record("submit", epoch, n, q, ee, xyz, owner.observation.time)
            if n == 1015:
                record(
                    "retire",
                    epoch,
                    owner.reference_enabled,
                    owner.has_goal(),
                    owner.target_has_base,
                )
            if n == 1458:
                assert (
                    not owner.reference_enabled
                    and not owner.has_goal()
                    and not owner.target_has_base
                )
            spin()
        assert plant.wait(timeout=4) == 0 and not requests and exclusive()
        assert expected == 1500 * int(env["ROUNDS"])
        record("complete", len(samples), len(commands), len(policies))
    finally:
        if plant and plant.poll() is None:
            local.close()
            record("plant_exit", plant.wait(timeout=5))
        for p in reversed(procs):
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
        for p in procs:
            record("exit", p.wait(timeout=5))
        for key, value in [
            ("events", events),
            ("commands", commands),
            ("policies", policies),
            ("requests", requests),
            ("samples", samples),
        ]:
            Path(key + ".json").write_text(json.dumps(value, allow_nan=False))
        executor.shutdown()
        owner.destroy_node()
        node.destroy_node()
        ros.shutdown()
    assert all(p.returncode == 0 for p in procs)


if __name__ == "__main__":
    main()
