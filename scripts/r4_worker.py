"""System-Python worker. Load pinned pure functions only. No middleware, node or simulator."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import math
import sys
from array import array
from pathlib import Path
from types import SimpleNamespace as Box

ROOT = Path(__file__).resolve().parents[1]
WS = ROOT.parent / "wbc_mujoco_minimal"
CONFIG = json.loads((ROOT / "configs/experiments/E003-R4.json").read_text())


def load():
    for path, expected in CONFIG["planner"].items():
        if hashlib.sha256((WS / path).read_bytes()).hexdigest() != expected:
            raise RuntimeError(path)
    base = WS / "install/lib/python3.12/site-packages/go2_x5_planning"
    spec = importlib.util.spec_from_file_location("r4_installed", base / "ee_trajectory.py")
    pure = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = pure
    spec.loader.exec_module(pure)
    path = base / "ee_trajectory_node.py"
    methods = {
        "on_trajectory_json",
        "_arm_trajectory",
        "on_ee_state",
        "on_observation",
        "base_state",
        "has_goal",
        "_send",
        "_message",
        "publish_trajectory",
        "publish",
    }
    (cls,) = [
        n
        for n in ast.parse(path.read_text()).body
        if isinstance(n, ast.ClassDef) and n.name == "EETrajectoryManager"
    ]
    body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    if {n.name for n in body} != methods:
        raise ValueError("manager methods")

    # Strip node construction, imports, subscriptions, timers and external I/O.
    def vector(value):
        return Box(value=array("f", value).tolist())

    clock = Box(now=0.0)
    scope = dict(
        math=math,
        time=Box(monotonic=lambda: clock.now),
        Pose=pure.Pose,
        TaskTrajectory=pure.TaskTrajectory,
        MpcState=vector,
        MpcInput=vector,
        MpcTargetTrajectories=Box,
    )
    exec(compile(ast.Module(body, []), str(path), "exec"), scope)
    return pure, type("Offline", (), {k: scope[k] for k in methods}), clock


def rr(r):
    return dict(
        version=1,
        ee=dict(
            frame="world",
            waypoints=[dict(time=i / 20, position=r[:3], quaternion_xyzw=r[3:]) for i in range(51)],
        ),
    )


def run(x, arm):
    pure, manager, clock = load()
    m = manager()
    windows = []
    history = []
    logs = []
    binds = []
    preview = []

    def emit(msg):
        windows.append(
            dict(
                t=msg.time_trajectory,
                p=[v.value for v in msg.state_trajectory],
                u=[v.value for v in msg.input_trajectory],
            )
        )

    def path():
        t, p, b = m.trajectory.window(
            m.bound_start, max(m.trajectory.total_duration, m.sample_dt), m.sample_dt
        )
        if b is not None:
            raise ValueError("unexpected base")
        preview.append(dict(t=t, p=[v.as_state() for v in p]))

    m.__dict__.update(
        mode="marker",
        marker_mode=True,
        marker_requires_move=True,
        reference_enabled=True,
        trajectory_started=False,
        trajectory_source=None,
        trajectory=None,
        bound_start=None,
        goal=None,
        base_goal=None,
        target_has_base=False,
        last_publish_time=x["last_marker"],
        observation=None,
        ee_state=None,
        ee_time=None,
        input_dim=12,
        window_horizon=2.0,
        sample_dt=0.05,
        target_pub=Box(publish=emit),
        publish_planned_path=path,
        get_logger=lambda: Box(info=logs.append, warning=logs.append, error=logs.append),
    )

    def state(tag):
        history.append(
            dict(
                event=tag,
                virtual=clock.now,
                started=m.trajectory_started,
                mode=m.mode,
                source=m.trajectory_source is not None,
                bound=m.bound_start,
                deadline=m.trajectory.end_time if m.bound_start is not None else None,
                goal=m.has_goal(),
                base=m.target_has_base,
                enabled=m.reference_enabled,
                marker_requires_move=m.marker_requires_move,
                count=len(windows),
                last_emit=m.last_publish_time,
            )
        )

    def feed(tick):
        for key, f in [("ee", m.on_ee_state), ("obs", m.on_observation)]:
            t, v, mode = tick[key]
            f(Box(time=t, state=Box(value=v), mode=mode))

    feed(x["initial"])
    clock.now = x["send"]
    state("before")
    req = x["request"] if arm in ("M0", "guard") else rr(x["r"]) if arm != "N" else None
    if req is not None:
        m.on_trajectory_json(Box(data=json.dumps(req, allow_nan=False)))
        source = m.trajectory_source
        bind = source.bind

        def record(measured, base, stamp):
            # Only allowed intervention. Leave every waypoint and the manager untouched.
            use_r = arm in ("RR-keep", "guard") and req == rr(x["r"]) and x["declared_rr"]
            start = pure.Pose.from_state(x["r"]) if use_r else measured
            trajectory = bind(start, base, stamp)
            ee = trajectory.ee
            binds.append(
                dict(
                    t=stamp,
                    source="R" if use_r else "M",
                    before=measured.as_state(),
                    after=ee.start_pose.as_state(),
                    base=base.as_state(),
                    path_start=ee.path_start,
                    at=ee.pose_at(stamp, ee.path_start).as_state(),
                    right=ee.pose_at(math.nextafter(stamp, math.inf), ee.path_start).as_state(),
                    waypoints=[[v.time, v.pose.as_state()] for v in ee.waypoints],
                )
            )
            return trajectory

        source.bind = record
    state("dispatch")
    for tick in x["ticks"]:
        feed(tick)
        clock.now = tick["receipt"]
        m.publish()
        state("tick")
    return dict(
        request=req,
        states=history,
        binds=binds,
        preview=preview,
        windows=windows,
        logs=logs,
        interpolation="linear_shortest_slerp",
        python=sys.version,
        modules=[pure.__file__],
        middleware="rclpy" in sys.modules,
    )


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin), sys.argv[1]), allow_nan=False))
