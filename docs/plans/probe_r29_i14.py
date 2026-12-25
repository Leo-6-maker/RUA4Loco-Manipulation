"""Read-only R29 callback-order probe on the exact R21 source pair.

Uses the existing reviewed hashes. No ROS, physical actuator, timer or publisher.
The recorder captures constructed payloads, not transport delivery or policy use.
"""

import argparse
import ast
import json
import math
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace as Box

from probe_r21_goal import NODE, POSE, source


def callbacks(node, pose):
    poses = source(pose, POSE)
    manager = source(node, NODE)
    helpers = {
        "quaternion",
        "number",
        "vector",
        "multiply",
        "rotate",
        "conjugate",
        "yaw_pitch_roll_quaternion",
    }
    selected = {
        "_pose",
        "on_goal",
        "on_base_goal",
        "on_ee_state",
        "on_observation",
        "has_goal",
        "publish_goal",
        "_message",
        "_send",
        "base_state",
    }
    body = [n for n in poses.body if isinstance(n, ast.FunctionDef) and n.name in helpers]
    body.append(next(n for n in poses.body if isinstance(n, ast.ClassDef) and n.name == "Pose"))
    cls = next(
        n for n in manager.body if isinstance(n, ast.ClassDef) and n.name == "EETrajectoryManager"
    )
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in selected]
    if len(methods) != len(selected) or len(body) != len(helpers) + 1:
        raise ValueError("Incomplete callback selection")
    namespace = {
        "__name__": __name__,
        "math": math,
        "dataclass": dataclass,
        "MpcState": Box,
        "MpcInput": Box,
        "MpcTargetTrajectories": Box,
        "time": Box(monotonic=lambda: 0.0),
    }
    code = "from __future__ import annotations\n" + ast.unparse(
        ast.Module(body=body, type_ignores=[])
    )
    code += "\nclass Fixture:\n" + "\n".join(
        "    " + line for n in methods for line in ast.unparse(n).splitlines()
    )
    exec(compile(code, "<pinned-r29-callbacks>", "exec"), namespace)
    return namespace["Fixture"], namespace["Pose"]


def state(t, enabled=1):
    return Box(time=t, mode=enabled, state=Box(value=[0.300, 0.0, 0.2, 0.0, 0.0, 0.0, 1.0]))


def observation(t):
    return Box(time=t, state=Box(value=[0.020, 0.0, 0.0, 0.0, 0.0, 0.0]))


def goal(x, z):
    return Box(
        header=Box(stamp=3.0, frame_id="world"),
        pose=Box(position=Box(x=x, y=0.0, z=z), orientation=Box(x=0.0, y=0.0, z=0.0, w=1.0)),
    )


def run(node, pose):
    cls, pose_type = callbacks(node, pose)

    def new(mode="marker"):
        obj = cls()
        obj.log = []

        def record(m):
            v = m.state_trajectory[0].value
            obj.log.append(
                [
                    m.time_trajectory[0],
                    len(v),
                    round(1000 * v[0], 6),
                    round(1000 * v[7], 6) if len(v) == 14 else None,
                ]
            )

        obj.target_pub = Box(publish=record)
        obj.mode = mode
        obj.reference_enabled = True
        obj.trajectory_started = False
        obj.input_dim = 12
        obj.goal = obj.base_goal = None
        obj.observation = observation(3.0)
        obj.on_ee_state(state(3.0))
        return obj

    cases = {}
    for cached in (False, True):
        for first in ("ee", "mount"):
            obj = new()
            if cached:
                obj.goal = pose_type.from_state([0.298, 0.0, 0.2, 0.0, 0.0, 0.0, 1.0])
                obj.base_goal = pose_type.from_state([0.021, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0])
            calls = {
                "ee": (obj.on_goal, goal(0.305, 0.2)),
                "mount": (obj.on_base_goal, goal(0.020, 0.0)),
            }
            for part in (first, "ee" if first == "mount" else "mount"):
                func, arg = calls[part]
                func(arg)
            cases[("cached" if cached else "empty") + "_" + first + "_first"] = obj.log
    obj = new()
    obj.on_base_goal(goal(0.020, 0.0))
    cases["single_measured_mount_only"] = obj.log
    obj = new("continuous_goal")
    obj.on_base_goal(goal(0.020, 0.0))
    obj.on_goal(goal(0.305, 0.2))
    obj.on_observation(observation(2.9))
    cases["older_observation_injected"] = obj.log
    obj = new()
    obj.on_ee_state(state(3.1, 0))
    obj.on_ee_state(state(3.2))
    obj.on_goal(goal(0.305, 0.2))
    cases["reenable_before_fresh_observation"] = obj.log
    return {
        "scope": "historical_callbacks_only",
        "columns": ["payload_time_s", "dim", "ee_x_mm", "mount_x_mm"],
        "cases": cases,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("node", type=Path)
    cli.add_argument("pose", type=Path)
    args = cli.parse_args()
    print(json.dumps(run(args.node, args.pose), indent=2, allow_nan=False))
