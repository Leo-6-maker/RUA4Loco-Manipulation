"""All decisions in this module use only public observations."""

from math import dist

from rua.core.types import BackendCapabilities, Command, Observation
from rua.core.types import FailureCode as F
from rua.skills.registry import reachable


def precondition(cmd: Command, o: Observation, caps: BackendCapabilities) -> F | None:
    name = cmd.request.skill_name
    if name in ("move_base", "approach_object"):
        if abs(cmd.goal.x) > caps.base_limit_m:
            return F.TARGET_UNREACHABLE
    elif cmd.goal and not reachable(o.robot.base, cmd.goal, caps):
        return F.TARGET_UNREACHABLE
    if name == "grasp" and dist(o.robot.ee.xyz, cmd.goal.xyz) > 0.015:
        return F.BASE_MISALIGNED
    if name in ("lift", "place") and not o.objects[cmd.request.arguments["object_id"]].held:
        return F.GRASP_FAILED
    return None


def monitor(cmd: Command, o: Observation) -> F | None:
    name = cmd.request.skill_name
    if name in ("reach", "grasp", "lift"):
        obj = o.objects.get(cmd.request.arguments["object_id"])
        if not obj:
            return F.TARGET_NOT_FOUND
        if name == "lift" and not obj.held:
            return F.OBJECT_SLIPPED
        if name in ("reach", "grasp") and dist(obj.pose.xyz, cmd.goal.xyz) > 0.02:
            return F.TARGET_MOVED
    return None


def verify(cmd: Command, o: Observation) -> F | None:
    name = cmd.request.skill_name
    if name == "observe":
        return None
    if name in ("move_base", "approach_object"):
        ok = dist(o.robot.base.xyz, cmd.goal.xyz) < 0.01
    elif name == "retract":
        ok = dist(o.robot.ee.xyz, cmd.goal.xyz) < 0.01
    else:
        obj = o.objects.get(cmd.request.arguments["object_id"])
        if obj is None:
            return F.TARGET_NOT_FOUND
        if name == "reach":
            if dist(obj.pose.xyz, cmd.goal.xyz) > 0.02:
                return F.TARGET_MOVED
            ok = dist(obj.pose.xyz, o.robot.ee.xyz) < 0.015
        elif name == "grasp":
            return (
                None if obj.held and dist(obj.pose.xyz, o.robot.ee.xyz) < 0.015 else F.GRASP_FAILED
            )
        elif name == "lift":
            if not obj.held:
                return F.OBJECT_SLIPPED
            ok = dist(obj.pose.xyz, cmd.goal.xyz) < 0.015
        else:
            ok = not obj.held and dist(obj.pose.xyz, o.place_target.xyz) < 0.015
    return None if ok else F.EFFECT_MISSING
