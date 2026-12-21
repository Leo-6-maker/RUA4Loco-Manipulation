"""Bounded recovery decisions from public geometry, motion, skill history and budget only."""

from dataclasses import dataclass
from math import dist

from rua.core.types import Observation
from rua.harness.motion import Motion


@dataclass(frozen=True)
class PublicState:
    gap: float
    goal_error: float
    speed: float | None
    held: bool
    height: float
    stopped: bool

    @classmethod
    def from_observation(cls, o: Observation, motion: Motion):
        cube = o.objects["red_cube"]
        if motion.point != cube.pose.xyz or motion.time != o.timestamp:
            raise ValueError("stale motion")
        return cls(
            dist(cube.pose.xyz, o.robot.ee.xyz),
            dist(cube.pose.xyz, o.place_target.xyz),
            motion.speed,
            cube.held,
            cube.pose.z,
            o.robot.safety_stop,
        )


def choose(state: PublicState, goal: str, waits: int, remaining: int):
    """Return a short repair prefix, followed by the goal. Re-evaluate after observation."""
    if state.stopped or state.height < 0.18 or remaining <= 0:
        return ()
    if not state.held and (state.speed is None or state.speed > 0.025):
        return ("observe",) if waits < 2 and remaining >= 2 else ()
    if goal == "reach":
        plan = ("reach",)
    elif goal in ("grasp", "lift", "place", "retract"):
        if state.held:
            if goal not in ("lift", "place"):
                return ()
            plan = (goal,)
        else:
            prefix = () if state.gap <= 0.010 else ("reach",)
            sequence = ("grasp", "lift", "place", "retract")
            plan = prefix + sequence[: sequence.index(goal) + 1]
    else:
        return ()
    return plan if len(plan) <= remaining else ()


def release_alert(state):
    return state.held or state.goal_error > 0.012 or state.speed is None or state.speed > 0.025
