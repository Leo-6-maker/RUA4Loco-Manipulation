"""Task descriptions. A plan can finish without meeting its task goal."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Task:
    plan: tuple[str, ...]
    goal: str
    mobile: bool = False


TASKS = {
    "reach": Task(("observe", "reach"), "reach"),
    "pick": Task(("observe", "reach", "grasp", "lift"), "lift"),
    "mobile_pick": Task(("observe", "approach_object", "reach", "grasp", "lift"), "lift", True),
    "pick_place": Task(("observe", "reach", "grasp", "lift", "place", "retract"), "place"),
}
