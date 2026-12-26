"""All decisions in this module use only public observations."""

from math import atan2, cos, dist, hypot, isfinite, remainder, sin, tau

from rua.core.types import BackendCapabilities, Command, Observation, Pose
from rua.core.types import FailureCode as F
from rua.skills.registry import reachable

MANIPULATION_SKILLS = frozenset({"reach", "grasp", "lift", "place"})


def check_freshness(o: Observation, max_age_s: float) -> F | None:
    """Reject stale/frozen observations whose sensor timestamp lags plant time."""
    if (
        not isfinite(o.timestamp)
        or (
            o.obs_timestamp is not None
            and (not isfinite(o.obs_timestamp) or o.obs_timestamp > o.timestamp + 1e-9)
        )
        or o.obs_age_s > max_age_s
    ):
        return F.STALE_OBSERVATION
    return None


def check_gait_settled(o: Observation, min_settled_steps: int = 55) -> F | None:
    """Require 4-foot settled standing stance before launching manipulation skills."""
    r = o.robot
    if r.walk_busy or r.feet_mask != 15 or r.loco_settled_steps < min_settled_steps:
        return F.GAIT_UNSETTLED
    return None


def heading(pose: Pose) -> float:
    x, y, z, w = pose.xyzw
    return atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def arbitrate_base_vs_arm(
    base: Pose,
    target: Pose,
    *,
    safe_dy: float = 0.095,
    safe_dx: tuple[float, float] = (0.375, 0.445),
) -> bool:
    """Return True when target lies outside safe stationary arm envelope and requires base reposition."""
    yaw = heading(base)
    x, y = target.x - base.x, target.y - base.y
    dx = cos(yaw) * x + sin(yaw) * y
    dy = abs(cos(yaw) * y - sin(yaw) * x)
    return dy > safe_dy or dx < safe_dx[0] or dx > safe_dx[1]


def diagnose_mobile_fault(
    o: Observation,
    object_id: str,
    *,
    safe_dy: float = 0.095,
    safe_dx: tuple[float, float] = (0.375, 0.445),
) -> F:
    """Classify a loco-manipulation fault using only public observations."""
    obj = o.objects.get(object_id)
    if obj is None:
        return F.TARGET_NOT_FOUND
    if (obj.support_mask & 2) != 0:
        return F.UNRECOVERABLE_FAULT
    if not obj.held and arbitrate_base_vs_arm(
        o.robot.base, obj.pose, safe_dy=safe_dy, safe_dx=safe_dx
    ):
        return F.BASE_MISALIGNED
    if not obj.held:
        return F.OBJECT_SLIPPED
    return F.EFFECT_MISSING


def precondition(cmd: Command, o: Observation, caps: BackendCapabilities) -> F | None:
    name = cmd.request.skill_name
    if name in ("move_base", "approach_object"):
        if hypot(cmd.goal.x, cmd.goal.y) > caps.base_limit_m:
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
        ok = (
            dist(o.robot.base.xyz[:2], cmd.goal.xyz[:2]) < 0.01
            and abs(remainder(heading(o.robot.base) - heading(cmd.goal), tau)) <= 0.06
        )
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
