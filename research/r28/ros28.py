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


def steer(old, measured, target, sensed):
    """Return one bounded waypoint. The old reference is never replaced by the measurement."""
    desired = [(x - y) * k for x, y, k in zip(target, measured, (1.0, 1.0, 1.0), strict=True)]
    direction = [x / max(1e-9, math.hypot(*desired)) for x in desired]
    # Prefer forward progress but reserve 0.35 mm margin on both measured poses.
    # Project the nominal next endpoint into the intersection of the three balls.
    v = [a + 0.00995 * d for a, d in zip(old, direction, strict=True)]
    for _ in range(8):
        for origin, radius in [(measured, 0.00965), (sensed, 0.00965), (old, 0.00998)]:
            delta = [x - y for x, y in zip(v, origin, strict=True)]
            scale = min(1.0, radius / max(1e-9, math.hypot(*delta)))
            v = [x + scale * y for x, y in zip(origin, delta, strict=True)]
    return v


def yaw(q, angle):
    """World left rotation of an xyzw quaternion, limited to a small sensitivity probe."""
    if not math.isfinite(angle) or abs(angle) > 0.02600001 or abs(math.hypot(*q) - 1) > 1e-6:
        raise ValueError("rotation outside the probe")
    x, y, z, w = q
    a, b = math.cos(angle / 2), math.sin(angle / 2)
    return [a * x - b * y, a * y + b * x, a * z + b * w, a * w - b * z]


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

    op = env.get("OP")
    extra = int(env.get("EXTEND", "0"))
    request = node.create_publisher(String, "/go2_x5/ee/trajectory_json", 1) if op else None
    paths = []
    windows = []
    evidence = []

    def fresh_enough(row):
        return (
            owner.reference_enabled
            and owner.observation
            and row[86] > 0
            and abs(owner.observation.time - owner.ee_time) < 0.03
            and clock() - row[3] < 0.03
            and clock() - commands[-1][0] < 0.03
            and clock() - policies[-1][0] < 0.03
        )

    def offer(n, row):
        from go2_x5_planning.ee_trajectory import TaskTrajectory

        old = policies[-1][5] if not paths else paths[-1][-1]
        amount = (
            {"H": 0, "C": 10, "D": 10, "S": 10, "A": 5, "B": 5, "R": 10, "Z": 10, "Q": 10, "Y": 10}[
                op
            ]
            if n == 1000
            else (-3 if op in ("D", "A") else 0)
        )
        xyz = row[77:80]
        end = list(old)
        end[2] += amount * 0.001
        if op in ("R", "Z", "Q", "Y") and n > 1000:
            # Fixed world goal, no edits to any previous waypoint. Compare a single stroke
            # followed by waiting, vertical-only steps, and feedback in xyz.
            target = policies[0][5][:3]
            if op == "Q" or math.dist(xyz, target) <= 0.008:
                record("wait", n, math.dist(xyz, target))
                return
            if op == "Z":
                end[2] += min(0.01, max(0, target[2] - old[2]))
            else:
                end[:3] = steer(old[:3], xyz, target, owner.ee_state.position)
            amount = (end[2] - old[2]) * 1000
            if math.dist(old[:3], end[:3]) < 0.0004:
                record("blocked", n)
                return
        twist = -0.026 if op == "Y" and n == 1760 else 0.0
        if twist:
            end[3:7] = yaw(old[3:7], twist)
        gap = math.dist(old[:3], xyz)
        peak = max(gap, math.dist(end[:3], xyz))
        reason = []
        if len(evidence) != 800 or not all(evidence):
            reason.append("B")
        if (
            not fresh_enough(row)
            or not exclusive()
            or not sent
            or not row[86]
            or min(row[18], row[19], row[84], row[85]) < 0
        ):
            reason.append("state")
        if len(old) != 14 or owner.trajectory_started or not owner.target_has_base:
            reason.append("owner")
        if n == 1000 and (
            not owner.has_goal() or len(set(v[4] for v in policies[first:] if v[5] == old)) < 2
        ):
            reason.append("static")
        if paths:
            _, prev_n, _, prev, _, goal_pose = paths[-1]
            tail = samples[-761:-60]
            assert len(tail) == 701 and tail[0][2] == prev_n
            err = []
            for point in tail:
                u = min(1.0, (point[2] - prev_n) / 500)
                f = u**3 * (10 - 15 * u + 6 * u * u)
                truth = [a + (b - a) * f for a, b in zip(prev[:3], goal_pose[:3], strict=True)]
                err.append(math.dist(point[6:9], truth))
            if max(err) > 0.02 or sum(t * t for t in err) > len(err) * 0.01**2:
                reason.append("previous tracking")
            if (
                not windows
                or windows[-1][0] < paths[-1][0]
                or not all(abs(a - b) < 1e-6 for a, b in zip(windows[-1][2][-1], old, strict=True))
            ):
                reason.append("previous policy")
        if n != 1000 and (
            not windows
            or math.dist(windows[-1][2][-1][:3], old[:3]) > 1e-6
            or owner.has_goal()
            or clock() - paths[-1][0] < 3.6
        ):
            reason.append("unresolved")
        if (
            peak > 0.01
            or math.dist(old[:3], owner.ee_state.position) > 0.01
            or math.dist(end[:3], owner.ee_state.position) > 0.01
        ):
            reason.append("geometry")
        record("admission", n, gap, peak, reason)
        if reason:
            return

        def wp(v, t):
            return dict(time=t, position=v[:3], quaternion_xyzw=v[3:7])

        pts = []
        for i in range(51):
            u = i / 50
            v = list(old[:7])
            for j in range(3):
                v[j] += (end[j] - old[j]) * u**3 * (10 - 15 * u + 6 * u * u)
            if twist:
                v[3:7] = yaw(old[3:7], twist * u**3 * (10 - 15 * u + 6 * u * u))
            pts.append(wp(v, i * 0.05))
        doc = dict(
            version=1,
            ee=dict(frame="world", waypoints=pts),
            base=dict(frame="world", waypoints=[wp(old[7:], 0.0), wp(old[7:], 2.5)]),
        )
        data = json.dumps(doc, allow_nan=False)
        bound = TaskTrajectory.from_json(data).bind(
            owner.ee_state, owner.base_state(), owner.observation.time
        )
        for sample in [0.0, 0.1, 2.5]:
            times, ee, base = bound.window(owner.observation.time + sample, 2.0, 0.05)
            assert base and max(math.dist(x.position, xyz) for x in ee) <= 0.010000001
        assert not requests and exclusive() and fresh_enough(row)
        paths.append([clock(), n, amount, old, doc, end])
        request.publish(String(data=data))
        record("offer", n, amount, old, end, owner.observation.time)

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
        if len(w.time_trajectory) != 1:
            assert op and paths and epoch == 1
            if not windows or w.time_trajectory[0] != windows[-1][1][0]:
                windows.append(
                    [clock(), list(w.time_trajectory), [list(v.value) for v in w.state_trajectory]]
                )
            assert len(w.state_trajectory[-1].value) == 14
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
            and node.count_publishers("/go2_x5/ee/trajectory_json") == int(bool(op))
            and (not request or request.get_subscription_count() == 1)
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
            if op and epoch and state == 2:
                if 200 <= n < 1000:
                    active = policies[-1][5]
                    evidence.append(
                        bool(
                            sent
                            and fresh_enough(row)
                            and len(active) == 14
                            and math.dist(xyz, active[:3]) <= 0.01
                        )
                    )
                if n == 1000 or (paths and n == 1000 + 760 * len(paths) and n < 1000 + extra):
                    offer(n, row)
            if n == 1015 + epoch * extra:
                record(
                    "retire",
                    epoch,
                    owner.reference_enabled,
                    owner.has_goal(),
                    owner.target_has_base,
                )
            if n == 1458 + epoch * extra:
                assert (
                    not owner.reference_enabled
                    and not owner.has_goal()
                    and not owner.target_has_base
                )
            spin()
        assert plant.wait(timeout=4) == 0 and not requests and exclusive()
        assert expected == 1500 * int(env["ROUNDS"]) + extra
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
            ("paths", paths),
            ("windows", windows),
            ("evidence", evidence),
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
