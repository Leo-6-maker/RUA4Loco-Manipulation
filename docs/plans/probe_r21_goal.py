"""Offline callback semantics on an exact private snapshot. No ROS, node init or control."""

import argparse
import ast
import hashlib
import json
import math
from pathlib import Path
from types import SimpleNamespace as Record

NODE = "29a905d66a221c0efa504f0b6ccaef94ebe6290a9fbbb5b767667beb0f5199e5"
POSE = "3fd59ca29b257a4fec2a66409d33099d0cc0befe4ef6a5039d80b44d03dadf90"


def source(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected input: {path.name}. Check installation separately.")
    return ast.parse(data)


def load_callbacks(node, pose):
    # Only these two reviewed hashes, no third-party imports or class constructors.
    types = source(pose, POSE)
    tree = source(node, NODE)
    wanted = {
        "_pose",
        "on_goal",
        "on_ee_state",
        "on_observation",
        "has_goal",
        "publish_goal",
        "_message",
        "_send",
        "publish",
    }
    manager = next(
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "EETrajectoryManager"
    )
    methods = [n for n in manager.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    if len(methods) != len(wanted):
        raise ValueError("method mismatch")
    parts = [
        n
        for n in types.body
        if isinstance(n, ast.FunctionDef) and n.name in {"number", "vector", "quaternion"}
    ]
    pose_type = next(n for n in types.body if isinstance(n, ast.ClassDef) and n.name == "Pose")
    clock = Record(now=0.0)
    clock.monotonic = lambda: clock.now
    from dataclasses import dataclass

    env = {
        "dataclass": dataclass,
        "math": math,
        "__name__": __name__,
        "time": clock,
        "MpcTargetTrajectories": Record,
        "MpcInput": Record,
        "MpcState": Record,
    }
    code = "from __future__ import annotations\n" + ast.unparse(
        ast.Module(body=[*parts, pose_type], type_ignores=[])
    )
    code += "\nclass Offline:\n" + "\n".join(
        "    " + line for method in methods for line in ast.unparse(method).splitlines()
    )
    exec(compile(code, "<reviewed-callbacks>", "exec"), env)
    return env["Offline"], env["Pose"], clock


def simulate(node, pose):
    cls, pose_type, clock = load_callbacks(node, pose)

    def new(mode="marker"):
        ob = cls()
        ob.mode = mode
        ob.trajectory_started = False
        ob.reference_enabled = True
        ob.ee_state = ob.ee_time = None
        ob.goal = ob.base_goal = None
        ob.observation = Record(time=3.0)
        ob.input_dim = 12
        ob.log = []
        ob.target_pub = Record(
            publish=lambda m: ob.log.append([m.time_trajectory[0], m.state_trajectory[0].value])
        )
        clock.now = 0.0
        return ob

    def goal(stamp, frame):
        return Record(
            header=Record(stamp=stamp, frame_id=frame),
            pose=Record(
                position=Record(x=0.1, y=0.0, z=0.2), orientation=Record(x=0.0, y=0.0, z=0.0, w=1.0)
            ),
        )

    def state(t, mode):
        return Record(state=Record(value=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]), time=t, mode=mode)

    def check(ok, key):
        if not ok:
            raise ValueError(key)
        results.append(key)

    results = []
    a, b = new(), new()
    a.on_goal(goal(2.0, "world"))
    b.on_goal(goal(99.0, "other"))
    check(len(a.log) == 1 and a.log == b.log and a.log[0][0] == 3.0, "header_change_same_payload")
    a.on_observation(state(3.6, 1))
    clock.now = 0.5
    a.publish()
    check(len(a.log) == 1, "no_refresh_at_half_second")
    clock.now = 0.501
    a.publish()
    check(
        len(a.log) == 2 and a.log[1][0] == 3.6 and a.log[1][1] == a.log[0][1],
        "marker_refresh_new_time_same_pose",
    )
    b = new()
    b.base_goal = pose_type.from_state([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0])
    b.on_goal(goal(2.9, "world"))
    check(len(b.log[0][1]) == 14, "base_goal_yields_14d")
    b = new()
    b.observation = None
    b.on_goal(goal(2.9, "world"))
    check(not b.log and b.goal is not None, "no_observation_caches_goal")
    b.on_observation(state(3.3, 1))
    b.last_publish_time = 0.0
    clock.now = 0.6
    b.publish()
    check(len(b.log) == 1 and b.log[0][0] == 3.3, "late_observation_allows_later_publish")
    b = new()
    b.on_ee_state(state(3.1, 0))
    b.on_goal(goal(3.1, "world"))
    check(not b.log and b.goal is None, "disabled_ignores_goal")
    b.on_ee_state(state(3.2, 1))
    b.on_goal(goal(3.2, "world"))
    check(b.log[0][0] == 3.0, "enabled_ee_does_not_refresh_observation")
    b = new()
    b.trajectory_started = True
    b.on_goal(goal(3.0, "world"))
    check(not b.log and b.goal is None, "trajectory_owns_reference")
    b = new("continuous_goal")
    b.on_goal(goal(3.0, "world"))
    b.on_observation(state(3.1, 1))
    check(len(b.log) == 2 and b.log[-1][0] == 3.1, "continuous_refresh")
    return {"scope": "offline_callback_fixture_only", "checks": results, "count": len(results)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=Path)
    parser.add_argument("pose", type=Path)
    args = parser.parse_args()
    print(json.dumps(simulate(args.node, args.pose)))
