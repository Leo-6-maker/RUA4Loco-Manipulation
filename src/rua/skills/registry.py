from collections.abc import Callable
from dataclasses import dataclass, replace
from math import cos, dist, sin

from pydantic import BaseModel, ConfigDict, Field

from rua.core.types import BackendCapabilities, Observation, Pose


class Args(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Target(Args):
    object_id: str = Field(min_length=1, max_length=64)


class Approach(Target):
    target_distance: float = Field(default=0.35, gt=0, le=1.0)


class Lift(Target):
    height: float = Field(default=0.12, gt=0, le=0.35)


class Move(Args):
    x: float
    y: float = 0.0
    yaw: float = 0.0


def planar_goal(o: Observation, a: Move) -> Pose:
    return Pose(a.x, a.y, 0.0, (0.0, 0.0, sin(a.yaw / 2), cos(a.yaw / 2)))


@dataclass(frozen=True)
class Skill:
    schema: type[Args]
    goal: Callable[[Observation, Args], Pose | None]


def target(o: Observation, a: Target) -> Pose:
    return o.objects[a.object_id].pose


def approach(o: Observation, a: Approach) -> Pose:
    return Pose(target(o, a).x - a.target_distance)


def lift(o: Observation, a: Lift) -> Pose:
    obj = target(o, a)
    return replace(obj, z=obj.z + a.height)


def home(o: Observation, _: Args) -> Pose:
    return Pose(o.robot.base.x + 0.12, 0, 0.30)


REGISTRY = {
    "observe": Skill(Args, lambda o, a: None),
    "move_base": Skill(Move, planar_goal),
    "approach_object": Skill(Approach, approach),
    "reach": Skill(Target, target),
    "grasp": Skill(Target, target),
    "lift": Skill(Lift, lift),
    "place": Skill(Target, lambda o, a: o.place_target),
    "retract": Skill(Args, home),
}


def reachable(base: Pose, goal: Pose, caps: BackendCapabilities) -> bool:
    return dist(base.xyz, goal.xyz) <= caps.reach_m
