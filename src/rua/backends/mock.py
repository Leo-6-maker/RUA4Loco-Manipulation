"""Deterministic discrete fixture. No rigid bodies, contact solver or real robot."""

from dataclasses import dataclass, replace
from enum import StrEnum
from math import dist
from random import Random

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


class Fault(StrEnum):
    NONE = "none"
    UNREACHABLE = "target_unreachable"
    FIRST = "first_grasp_failure"
    PERSISTENT = "persistent_grasp_failure"
    MOVED = "target_displacement"
    SLIP = "object_slip"
    TIMEOUT = "timeout"
    ERROR = "backend_failure"
    STOP = "safety_stop"


@dataclass(frozen=True)
class Truth:
    cube: Pose
    ee: Pose
    attached: bool
    destination: Pose


class MockBackend:
    identity = "mock-v1"
    capabilities = BackendCapabilities(
        frozenset(
            (
                "observe",
                "move_base",
                "approach_object",
                "reach",
                "grasp",
                "lift",
                "place",
                "retract",
            )
        ),
        dt=0.05,
        reach_m=0.56,
        base_limit_m=1.5,
    )
    rest_z = 0.025

    def __init__(self, *, mobile: bool = False, fault: Fault = Fault.NONE):
        self.mobile = mobile
        self.fault = Fault(fault)
        self.reset(0)

    def reset(self, seed: int) -> Observation:
        x = (0.95 if self.mobile else 0.34) + Random(seed).uniform(-0.03, 0.03)
        if self.fault == Fault.UNREACHABLE:
            x = 3.0
        self.base = Pose(0.0)
        self.ee = Pose(0.12, 0, 0.30)
        self.cube = Pose(x, 0, self.rest_z)
        self.destination = Pose(x, 0.22, self.rest_z)
        self.attached = False
        self.width = 0.08
        self.ticks = 0
        self.grasps = 0
        self.used = False
        self.stopped = False
        self.closed = False
        self.pending: Command | None = None
        return self.observe()

    def observe(self) -> Observation:
        robot = RobotState(self.base, self.ee, self.width, self.stopped)
        return Observation(
            self.ticks * self.capabilities.dt,
            robot,
            {"red_cube": ObjectState(self.cube, self.attached)},
            self.destination,
        )

    def ground_truth(self) -> Truth:
        """Evaluator-only snapshot, never passed to the agent or harness."""
        return Truth(self.cube, self.ee, self.attached, self.destination)

    def start(self, command: Command) -> F | None:
        if self.closed or self.pending is not None:
            return F.BACKEND_ERROR
        if self.stopped:
            return F.SAFETY_STOP
        name = command.request.skill_name
        goal = command.goal
        if name not in self.capabilities.skills:
            return F.UNSUPPORTED
        if name != "observe" and goal is None:
            return F.INVALID_ARGUMENT
        if name in ("move_base", "approach_object"):
            if abs(goal.x) > self.capabilities.base_limit_m:
                return F.TARGET_UNREACHABLE
        elif goal and dist(self.base.xyz, goal.xyz) > self.capabilities.reach_m:
            return F.TARGET_UNREACHABLE
        self.pending = command
        self.phase = 0
        return None

    def step(self) -> Step:
        if self.closed or not self.pending:
            raise RuntimeError("No pending command")
        self.ticks += 1
        self.phase += 1
        name = self.pending.request.skill_name
        if self.fault == Fault.STOP and self.ticks >= 2:
            self.stopped = True
        if self.stopped:
            self.cancel()
            return Step(failure=F.SAFETY_STOP)
        if self.fault == Fault.ERROR and self.ticks == 2:
            self.cancel()
            return Step(failure=F.BACKEND_ERROR)
        if self.fault == Fault.TIMEOUT and name == "reach":
            return Step()
        if not self.used and self.phase == 2:
            if self.fault == Fault.MOVED and name == "reach":
                self.cube = replace(self.cube, y=0.16)
                self.used = True
            elif self.fault == Fault.SLIP and name == "lift" and self.attached:
                self.attached = False
                self.cube = replace(self.cube, z=self.rest_z)
                self.width = 0.08
                self.used = True
        if self.phase < 3:
            return Step()
        self.apply(self.pending)
        self.cancel()
        return Step(completed=True)

    def apply(self, command: Command) -> None:
        goal = command.goal
        name = command.request.skill_name
        if name in ("move_base", "approach_object"):
            self.ee = replace(self.ee, x=self.ee.x + goal.x - self.base.x)
            self.base = goal
        elif name in ("reach", "retract", "lift", "place"):
            self.ee = goal
        elif name == "grasp":
            self.grasps += 1
            miss = self.fault == Fault.PERSISTENT or (
                self.fault == Fault.FIRST and self.grasps == 1
            )
            self.attached = not miss and dist(self.ee.xyz, self.cube.xyz) < 0.015
            self.width = 0.05 if self.attached else 0.0
        if self.attached:
            self.cube = self.ee
        if name == "place":
            self.attached = False
            self.width = 0.08

    def cancel(self) -> None:
        self.pending = None

    def shutdown(self) -> None:
        self.cancel()
        self.closed = True
