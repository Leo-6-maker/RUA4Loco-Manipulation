"""E002 planar carrier, yaw/pitch arm and frictional two-finger grasp."""

from math import acos, atan2, cos, dist, hypot, isfinite, sin
from pathlib import Path
from random import Random

import mujoco as mj
import numpy as np

from rua.core.types import (
    BackendCapabilities,
    Command,
    ObjectState,
    Observation,
    Pose,
    RobotState,
    Step,
)
from rua.core.types import FailureCode as F

MODEL = Path("assets/mujoco/mobile.xml")
FAULTS = (
    "none",
    "first_grasp_failure",
    "persistent_grasp_failure",
    "target_displacement",
    "object_slip",
)
DEST = Pose(0.94, 0.14, 0.23)
SKILLS = ("observe", "move_base", "approach_object", "reach", "grasp", "lift", "place", "retract")


def inverse(base, xyz):
    """World TCP xyz to five joint positions, elbow down relative to upper link."""
    dx, dy, z = xyz[0] - base[0], xyz[1] - base[1], xyz[2] - 0.18
    r = hypot(dx, dy)
    c = (r * r + z * z - 0.29**2 - 0.26**2) / (2 * 0.29 * 0.26)
    if not -1 < c < 1 or dx < 0.065:
        raise ValueError("Outside arm workspace")
    b = -acos(c)
    a = atan2(z, r) - atan2(0.26 * sin(b), 0.29 + 0.26 * cos(b))
    yaw = atan2(dy, dx)
    return yaw, a, b, -a - b, -yaw


class MobileBackend:
    identity = "mujoco-mobile-v1"
    capabilities = BackendCapabilities(frozenset(SKILLS), 0.02, 0.67, 0.72)

    def __init__(self, seed=42, fault="none", target=None, base=0.05):
        if fault not in FAULTS or not 0 <= base <= 0.62:
            raise ValueError("Invalid initial state")
        self.model = mj.MjModel.from_xml_path(str(MODEL))
        self.data = mj.MjData(self.model)
        self.fault = fault
        self.target = target
        self.base_x = base
        self.pads = {self.model.geom(n).id for n in ("jaw_l", "jaw_r")}
        self.box = self.model.geom("payload").id
        self.reset(seed)

    def reset(self, seed):
        rng = Random(seed)
        x, y = (
            self.target
            if self.target is not None
            else (rng.uniform(0.91, 0.97), rng.uniform(-0.125, -0.055))
        )
        if not (0.84 <= x <= 1.025 and -0.22 <= y <= 0.025):
            raise ValueError("Target outside pick area")
        self.closed = False
        self.stopped = False
        self.used = False
        self.grasps = 0
        self.pending = None
        self.trace = []
        self.goal = None
        d = self.data
        mj.mj_resetData(self.model, d)
        d.qpos[:2] = [self.base_x, 0]
        d.qpos[2:7] = inverse(d.qpos[:2], [self.base_x + 0.24, 0, 0.37])
        d.ctrl[:] = d.qpos[:9]
        d.qpos[9:12] = [x, y, 0.2301]
        mj.mj_step(self.model, d, nstep=150)
        d.time = 0.0
        mj.mj_forward(self.model, d)
        return self.observe()

    def contacts(self):
        pairs = self.data.contact.geom
        return {int(i) for pair in pairs if self.box in pair for i in pair if i in self.pads}

    def observe(self):
        d = self.data
        ee = Pose(*map(float, d.site("tcp").xpos))
        x, y = map(float, d.qpos[:2])
        w, xq, yq, zq = map(float, d.qpos[12:16])
        cube = Pose(*map(float, d.qpos[9:12]), (xq, yq, zq, w))
        width = float(0.096 - d.qpos[7:9].sum())
        held = len(self.contacts()) == 2 and 0.048 < width < 0.066 and dist(ee.xyz, cube.xyz) < 0.03
        return Observation(
            d.time,
            RobotState(Pose(x, y), ee, width, self.stopped),
            {"red_cube": ObjectState(cube, held)},
            DEST,
        )

    def start(self, cmd: Command):
        if self.closed or self.pending:
            return F.BACKEND_ERROR
        if self.stopped:
            return F.SAFETY_STOP
        name = cmd.request.skill_name
        if name not in SKILLS:
            return F.UNSUPPORTED
        self.trace = []
        self.goal = cmd.goal
        ob = self.observe()
        pt = ob.robot.ee.xyz
        held = ob.objects["red_cube"].held
        goal = cmd.goal.xyz if cmd.goal else pt
        ctrl = self.data.ctrl.copy()
        base = ctrl[:2].copy()
        self.tick = 0

        def segment(ticks, end):
            nonlocal ctrl
            for k in range(1, ticks + 1):
                u = k / ticks
                self.trace.append(ctrl + (end - ctrl) * (u * u * (3 - 2 * u)))
            ctrl = end

        def wait(n):
            self.trace.extend([ctrl.copy()] * n)

        def arm(n, point, opening=None):
            end = ctrl.copy()
            end[2:7] = inverse(base, point)
            if opening is not None:
                end[7:] = opening
            segment(n, end)

        def fingers(n, position):
            end = ctrl.copy()
            end[7:] = position
            segment(n, end)

        try:
            if name == "observe":
                wait(10)
            elif name in ("approach_object", "move_base"):
                if held or pt[2] < 0.29:
                    return F.BASE_MISALIGNED
                end = ctrl.copy()
                end[:2] = goal[:2]
                if not (0 <= goal[0] <= 0.72 and abs(goal[1]) <= 0.22):
                    return F.TARGET_UNREACHABLE
                segment(max(20, int(dist(base, goal[:2]) * 110)), end)
                wait(16)
            elif name == "reach":
                if held:
                    return F.BASE_MISALIGNED
                if pt[2] < 0.31:
                    fingers(10, 0.0)
                    arm(22, (*pt[:2], 0.35))
                arm(36, (*goal[:2], 0.35), 0.0)
                wait(5)
                arm(26, goal)
                wait(9)
            elif name == "grasp":
                self.grasps += 1
                miss = (
                    self.fault == "persistent_grasp_failure"
                    or self.fault == "first_grasp_failure"
                    and self.grasps == 1
                )
                fingers(16, 0.012 if miss else 0.027)
                wait(10)
            elif name == "lift":
                if not held:
                    return F.GRASP_FAILED
                arm(38, goal)
                if self.fault == "object_slip" and not self.used:
                    for row in self.trace[16:]:
                        row[7:] = 0
                    self.used = True
                wait(14)
            elif name == "place":
                if not held:
                    return F.GRASP_FAILED
                if pt[2] < 0.32:
                    arm(26, (*pt[:2], 0.35))
                arm(48, (*goal[:2], 0.35))
                wait(5)
                arm(30, (*goal[:2], 0.232))
                wait(8)
                fingers(12, 0.0)
                wait(16)
            elif name == "retract":
                if held:
                    return F.BASE_MISALIGNED
                fingers(8, 0.0)
                arm(24, (*pt[:2], 0.36))
                arm(37, goal)
                wait(10)
        except ValueError:
            return F.TARGET_UNREACHABLE
        low, high = self.model.jnt_range[:9].T
        if any(not np.isfinite(v).all() or (v < low).any() or (v > high).any() for v in self.trace):
            return F.TARGET_UNREACHABLE
        self.pending = cmd
        return None

    def step(self):
        if self.pending is None or self.closed:
            raise RuntimeError("No active command")
        d = self.data
        d.ctrl[:] = self.trace[self.tick]
        self.tick += 1
        if (
            self.fault == "target_displacement"
            and not self.used
            and self.pending.request.skill_name == "reach"
            and self.tick == 4
        ):
            d.qvel[10] = 1.15
            self.used = True
        mj.mj_step(self.model, d, nstep=10)
        mj.mj_forward(self.model, d)
        if (
            not np.isfinite(d.qpos).all()
            or not isfinite(d.time)
            or np.max(np.abs(d.qvel)) > 18
            or d.qpos[11] < 0.16
            or any(self.pads.intersection(pair) and self.box not in pair for pair in d.contact.geom)
        ):
            self.stopped = True
            self.cancel()
            return Step(failure=F.SAFETY_STOP)
        done = self.tick >= len(self.trace)
        if done:
            self.pending = None
        return Step(completed=done)

    def cancel(self):
        self.pending = None
        self.data.ctrl[:7] = self.data.qpos[:7]

    def shutdown(self):
        self.cancel()
        self.closed = True
