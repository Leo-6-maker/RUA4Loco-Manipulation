"""Import reviewed definitions from pinned local blobs, never an old runner or bootstrap."""

import ast
import builtins
import math
import sys
from types import ModuleType, SimpleNamespace

import numpy as np
from r10_campaign import PINS, R6, SRC, digest, index, read, require

# No package initialization, local imports inside numerical methods resolve here only.
MEMBERS = {
    "so3": "_unit rot6d_to_matrix rotation_matrix_to_rot6d rot6d_rows_to_matrix rotation_matrix_to_rot6d_rows quat_to_matrix _matrix_to_quat_one matrix_to_quat quat_slerp geodesic_angle",
    "eval_contract": "matrix10",
    "fusion_trajectory_adapter": "ATOM_DT_S MAX_TRANSLATION_SPEED_M_S MAX_ANGULAR_SPEED_RAD_S MAX_FINGER_SPEED_M_S MAX_TRANSLATION_ACCELERATION_M_S2 MAX_ANGULAR_ACCELERATION_RAD_S2 MECHANICAL_TRAVEL_M WORKING_CLOSED_M WORKING_OPEN_M _poses _geometry",
    "task_learning_grasp_v1": "need FiftyMsProgram Teacher",
    "mobile_continuous_teacher_v2": "VERSION DT TRANSLATION_SPEED ANGULAR_SPEED TRANSLATION_TAU ANGULAR_TAU bounded_velocity advance_filters rotation_vector rotation_increment ContinuousTeacher",
    "mobile_grasp_budget_v3": "VERSION STAGE_SECONDS MAX_TASK_SECONDS MAX_QUERIES grasp_raise BudgetTeacher StageClock",
    "base_intent": "DT _world_waypoints eef_document",
    "mobile_wbc_reference_v1": "DT START document",
    "task_clock": "actual_source_age",
    "target_reference": "DT ATOM_TICKS deadline require_live_window require_install_clock",
    "native_receiver": "reference_expired bind_packet",
}


def load():
    require(digest(index(SRC)) == PINS, "historical blobs changed")
    values = dict(np=np, math=math)
    modules = {}

    def resolve(name, globals=None, locals=None, fromlist=(), level=0):
        if name.startswith("numpy."):
            return builtins.__import__(name, globals, locals, fromlist, level)
        if not fromlist or name not in {
            "go2arx5_vla.trajectory.so3",
            "scripts.pi0292.eval_contract",
            "fusion_trajectory_adapter",
        }:
            raise ImportError(name)
        return modules[name.split(".")[-1]]

    for key, names in MEMBERS.items():
        source = SRC / (key + ".py")
        module = ModuleType(key)
        module.__dict__.update(values)
        module.__dict__["__builtins__"] = dict(vars(builtins), __import__=resolve)
        wanted = names.split()
        selected = []
        for node in ast.parse(source.read_bytes()).body:
            if isinstance(node, ast.FunctionDef | ast.ClassDef):
                name = node.name
            elif (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            ):
                name = node.targets[0].id
            else:
                continue
            if name in wanted:
                selected.append(node)
        code = compile(ast.Module(body=selected, type_ignores=[]), str(source), "exec")
        exec(code, module.__dict__)
        values.update({k: vars(module)[k] for k in wanted})
        modules[key] = module
    from r10_read import prefix

    planner = prefix.installed(read(R6 / "provider.json"))
    require("rclpy" not in sys.modules, "offline only")
    return SimpleNamespace(**values, planner=planner)


def matrix(a, state):
    m = np.eye(4)
    m[:3, 3] = state[:3]
    m[:3, :3] = a.quat_to_matrix(np.asarray(state[3:]))
    return m


def pose(a, m):
    return np.r_[m[:3, 3], a.matrix_to_quat(m[:3, :3])].tolist()


def bound(a, doc, actual, now, previous=0):
    planner = a.planner
    ee = planner.Pose.from_state(actual)
    default = planner.TaskTrajectory.from_dict(doc).bind(ee, None, now)
    legacy, _, _ = a.bind_packet(
        doc,
        episode="offline",
        sequence=previous,
        now=now,
        trajectory_type=planner.TaskTrajectory,
        ee=ee,
        base=None,
    )
    return default, legacy


def paired(a, doc, actual, epoch):
    current, old = bound(a, doc, actual, epoch)
    metrics = {}
    for name, path in [("default", current), ("legacy", old)]:
        times, ee, _ = path.window(epoch, 2.0, 0.05)
        xyz = np.asarray([p.position for p in ee])
        distance = np.linalg.norm(xyz - actual[:3], axis=1)
        rotations = a.quat_to_matrix(np.array([p.quaternion_xyzw for p in ee]))
        theta = a.geodesic_angle(rotations, matrix(a, actual)[:3, :3])
        fail = np.flatnonzero(distance > 0.01)
        metrics[name] = dict(
            first_jump_mm=1000.0 * math.dist(*xyz[:2]),
            max_jump_mm=float(1000 * np.linalg.norm(np.diff(xyz, axis=0), axis=1).max()),
            max_mm=float(distance.max() * 1000),
            first_out_s=times[fail[0]] - epoch if fail.size else None,
            max_angle_rad=float(theta.max()),
            first_angle_rad=float(theta[0]),
            times=times,
            states=[p.as_state() for p in ee],
            distance_m=distance.tolist(),
            angle_rad=theta.tolist(),
        )
    return metrics


def packet(a, action, source=1.0, sequence=1):
    doc = a.document(action, mode="M_FREE")
    doc["_pi0294"] = dict(
        source_mpc_s=source, ttl_s=0.4, sequence=sequence, episode="offline", operation="install"
    )
    return doc
