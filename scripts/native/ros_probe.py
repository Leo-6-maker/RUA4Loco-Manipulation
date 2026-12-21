"""Run only inside an isolated local simulator graph, with the system ROS Python."""

import json
import math
import os
import signal
import subprocess
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

import psutil
import rclpy
from nav_msgs.msg import Odometry
from ocs2_msgs.msg import MpcFlattenedController, MpcObservation, MpcTargetTrajectories
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32MultiArray, String
from trajectory_msgs.msg import JointTrajectory

KEY = "/go2_x5/fsm/key"
REF = "/go2_x5/ee/trajectory_json"
SIM = "go2_x5_mujoco_ros"
now = time.monotonic


def trajectory(distance, seconds, axis):
    points = []
    for i in range(51):
        u = i / 50
        p = [0.0, 0.0, 0.0]
        p[axis] = distance * u**3 * (10 - 15 * u + 6 * u * u)
        points.append(dict(time=u * seconds, position=p, quaternion_xyzw=[0.0, 0.0, 0.0, 1.0]))
    return dict(frame="world_offset", waypoints=points)


def target(msg):
    return [list(msg.time_trajectory), [list(v.value) for v in msg.state_trajectory]]


class Trial:
    def __init__(self, folder):
        self.out = folder
        self.spec = json.loads((folder / "manifest.json").read_text())
        self.cfg = self.spec["config"]
        self.stream = (folder / "ros.jsonl").open("w", buffering=1)
        self.children = []
        self.last = {}
        self.count = Counter()
        self.windows = {}
        self.phase = "init"
        self.next_resources = 0
        self.node = rclpy.create_node("rua_sim_observer")
        self.keys = self.node.create_publisher(String, KEY, 10)
        self.refs = self.node.create_publisher(String, REF, 1)
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        for name, topic, kind, qos in [
            ("mode", "/go2_x5/arm/mode/state", String, latched),
            ("odom", "/go2_x5/slam/odom_mocap", Odometry, qos_profile_sensor_data),
            ("arm", "/go2_x5/arm/state", JointState, qos_profile_sensor_data),
            ("ee", "/go2_x5/ee/state", MpcObservation, 10),
            ("obs", "/mobile_manipulator_mpc_observation", MpcObservation, 10),
            ("target", "/mobile_manipulator_mpc_target", MpcTargetTrajectories, 10),
            ("policy", "/mobile_manipulator_mpc_policy", MpcFlattenedController, 10),
            ("ac", "/go2_x5/arm/command/request", JointTrajectory, 10),
            ("bc", "/go2_x5/base/command", Float32MultiArray, 10),
        ]:
            self.node.create_subscription(kind, topic, lambda m, n=name: self.receive(n, m), qos)

    def log(self, k, v):
        self.stream.write(json.dumps([now(), k, v], allow_nan=False, separators=(",", ":")) + "\n")

    def receive(self, k, m):
        self.count[k] += 1
        if k == "mode":
            v = m.data
        elif k == "odom":
            p = m.pose.pose.position
            v = [p.x, p.y, p.z]
        elif k == "arm":
            v = list(m.position)
        elif k in ("ee", "obs"):
            v = [m.time, list(m.state.value), m.mode]
        elif k == "ac":
            v = list(m.points[-1].positions)
        elif k == "bc":
            v = list(m.data)
        elif k in ("target", "policy"):
            win = target(m if k == "target" else m.plan_target_trajectories)
            if win != self.windows.get(k):
                self.windows[k] = win
                self.log(k + "_window", win)
            v = m.init_observation.time if k == "policy" else len(win[0])
        if self.phase == "B_hold":
            if k == "ee":
                self.hold_tcp.append(v[1][:3])
            if k == "odom":
                self.hold_z.append(v[2])
        self.last[k] = v
        self.log(k, v)

    def mark(self, phase):
        self.phase = phase
        self.log("phase", phase)
        print(phase, dict(self.count), flush=True)

    def start(self, name, args):
        with (self.out / (name + ".log")).open("w") as log:
            self.children.append(
                subprocess.Popen(
                    args,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            )

    def resources(self):
        if now() < self.next_resources:
            return
        self.next_resources = now() + 0.4
        items = []
        for child in self.children:
            proc = psutil.Process(child.pid)
            for p in [proc, *proc.children(recursive=True)]:
                try:
                    c = p.cpu_times()
                    items.append([p.pid, p.name(), c.user + c.system, p.memory_info().rss])
                except psutil.NoSuchProcess:
                    pass
        self.log("usage", items)

    def spin(self, sec, predicate=None, wbc=False):
        end = now() + sec
        while now() < end:
            if any(p.poll() is not None for p in self.children):
                raise RuntimeError("Native child exited")
            rclpy.spin_once(self.node, timeout_sec=0.02)
            self.resources()
            if wbc:
                z = self.last["odom"][2]
                if (
                    self.last["mode"] != "WBC"
                    or not self.cfg["height_range_m"][0] < z < self.cfg["height_range_m"][1]
                ):
                    raise RuntimeError("Unexpected mode or unsafe base height")
            if predicate and predicate():
                return
        if predicate:
            raise TimeoutError(f"No evidence at {self.phase}: {dict(self.count)}")

    def owners(self, topic):
        return [s.node_name for s in self.node.get_subscriptions_info_by_topic(topic)]

    def key(self, value):
        if self.owners(KEY) != [SIM]:
            raise RuntimeError("Not an exclusive simulator")
        self.log("key", value)
        self.keys.publish(String(data=value))

    def request(self, base=False, reverse=False):
        if self.owners(REF) != ["go2_x5_ee_trajectory_manager"] or self.owners(KEY) != [SIM]:
            raise RuntimeError("Unexpected native graph")
        obj = {
            "version": 1,
            "ee": trajectory(
                0 if base else self.cfg["move_m"] * (-1 if reverse else 1), self.cfg["ramp_s"], 2
            ),
        }
        # Do not jump to measured TCP when the current controller has a static bias.
        anchor = self.windows["policy"][1][-1][:7]
        if len(anchor) != 7 or not all(map(math.isfinite, anchor)):
            raise RuntimeError("No policy anchor")
        obj["ee"]["frame"] = "world"
        for pt in obj["ee"]["waypoints"]:
            pt["position"] = [a + b for a, b in zip(anchor[:3], pt["position"], strict=True)]
            pt["quaternion_xyzw"] = anchor[3:]
        if base:
            obj["base"] = trajectory(self.cfg["move_m"], self.cfg["ramp_s"], 0)
        self.log("send", obj)
        self.refs.publish(String(data=json.dumps(obj)))

    def run(self, binary):
        self.spin(0.65)
        if self.owners(KEY) or self.owners(REF) or self.count:
            raise RuntimeError("Occupied ROS domain")
        self.start("sim", [binary, "go2_x5", "scene"])
        self.start(
            "wbc", ["./run.sh", "wbc", "rviz:=false", "start_rviz:=false", "remote_marker:=false"]
        )
        self.mark("A_start")
        self.spin(
            30,
            lambda: (
                self.count["arm"] > 15 and self.count["odom"] > 15 and self.owners(KEY) == [SIM]
            ),
        )
        self.key("0")
        self.spin(self.cfg["warmup_stand_s"])
        self.key("1")
        self.spin(1)
        self.spin(
            10,
            lambda: b"Active state: RLFSMStateRLLocomotion" in (self.out / "sim.log").read_bytes(),
        )
        self.key("3")
        self.spin(5, lambda: self.last.get("mode") == "HOME")
        self.spin(self.cfg["warmup_policy_s"] - 1)
        self.spin(100, lambda: self.count["ee"] > 10 and self.refs.get_subscription_count() == 1)
        self.key("5")
        self.spin(
            30,
            lambda: (
                self.last.get("mode") == "WBC"
                and self.count["policy"] >= 4
                and min(self.count["ac"], self.count["bc"]) > 100
            ),
        )
        self.spin(1, wbc=True)
        self.mark("B_hold")
        c = self.count.copy()
        self.initial = self.last["ee"][1][:3]
        self.hold_z = []
        self.hold_tcp = []
        initial = self.last["odom"][2]
        self.spin(self.cfg["hold_s"], wbc=True)
        if (
            any(self.count[x] - c[x] < 5 for x in ("ee", "ac", "bc", "policy"))
            or math.dist(self.initial, self.last["ee"][1][:3]) > self.cfg["max_hold_tcp_drift_m"]
            or abs(self.last["odom"][2] - initial) > self.cfg["max_hold_z_span_m"]
        ):
            raise RuntimeError("Unstable feedback")
        if (
            max(self.hold_z) - min(self.hold_z) > self.cfg["max_hold_z_span_m"]
            or max(math.dist(self.initial, p) for p in self.hold_tcp)
            > self.cfg["max_hold_tcp_drift_m"]
        ):
            raise RuntimeError("Hold envelope")
        trial = self.spec["trial"]
        if trial in ("track", "base"):
            self.mark("C_track" if trial == "track" else "G_base")
            self.request(base=trial == "base")
            self.spin(self.cfg["ramp_s"] + self.cfg["settle_s"] + 0.4, wbc=True)
        if trial == "track":
            self.mark("D_no_actuator")
            self.log("blocked", "No gripper DOF")
            self.mark("E_active")
            self.request(reverse=True)
            self.spin(self.cfg["cancel_after_s"], wbc=True)
        self.mark("E_cancel")
        self.key("2")
        self.spin(2, lambda: self.last["mode"] == "HOLD")
        self.mark("E_hold")
        self.spin(1.6)
        if self.last["mode"] != "HOLD":
            raise RuntimeError("HOLD lost")
        self.mark("end")

    def close(self):
        for p in self.children:
            if p.poll() is None:
                os.kill(p.pid, signal.SIGINT)
        for p in self.children:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
            self.log("exit", p.returncode)
        self.node.destroy_node()
        self.stream.close()


def main():
    folder = Path(sys.argv[1])
    if (
        os.environ.get("FASTDDS_BUILTIN_TRANSPORTS") != "SHM"
        or os.environ.get("ROS_DOMAIN_ID") != "72"
    ):
        raise RuntimeError("Require isolated simulation domain")
    rclpy.init()
    t = Trial(folder)
    try:
        t.run(sys.argv[2])
    except Exception as exc:
        t.log("error", str(exc))
        traceback.print_exc()
        return 1
    finally:
        t.close()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
