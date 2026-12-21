"""Conditional Sys0 skill contracts. Public evidence only, no native transport or truth."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Skill:
    frame: str
    target: str
    gates: tuple[str, ...]
    effect: str
    timeout_s: float | None
    load: str = "empty"
    freshness_s: float = 0.1
    invariant: str = "single owner, native safety, four supported feet in WBC"
    cancel: str = "stop on lost authority or safety, terminate simulation independently"
    next_requires: str = "all six facts present and true, live gates rechecked"


SKILLS = {
    "stand": Skill(
        "world / IMU and TCP",
        "HOME to WBC, no base command",
        ("A", "B"),
        "B within envelope for four wall seconds",
        210,
    ),
    "open_gripper": Skill(
        "pad inner faces",
        "0.081048 m",
        ("A", "B", "D"),
        "both encoders settle within aperture tolerance for 0.15 sim s",
        2.2,
    ),
    "close_gripper": Skill(
        "pad inner faces",
        "0.007048 m",
        ("A", "B", "D"),
        "both encoders settle within aperture tolerance for 0.15 sim s",
        2.2,
    ),
    "reach": Skill(
        "world TCP",
        "qualified bounded pose and orientation",
        ("A", "B", "C", "E", "F"),
        "valid tracking and pose persistence",
        None,
    ),
    "grasp": Skill(
        "TCP / object",
        "known object contact",
        tuple("ABCDEF"),
        "dual sustained contact and bounded slip",
        None,
        "contact",
    ),
    "lift": Skill(
        "world TCP",
        "at least 0.020 m object rise",
        tuple("ABCDEF"),
        "supported grasp and table separation",
        None,
        "loaded",
    ),
    "maintain_pose": Skill(
        "world task anchor",
        "current valid WBC reference",
        tuple("ABCDEF") + ("W",),
        "bounded absolute pose and object slip for 1 s",
        None,
        "loaded",
    ),
    "place": Skill(
        "world / support",
        "qualified station goal",
        tuple("ABCDEF") + ("W",),
        "supported after release and stable for 1 s",
        None,
        "loaded",
    ),
    "retract": Skill(
        "world TCP",
        "qualified clearance path",
        tuple("ABCDEF"),
        "unloaded separation, object stable",
        None,
    ),
}
FACTS = (
    "accepted",
    "consumed",
    "completed",
    "effect_verified",
    "effect_persistent",
    "ready_for_next",
)


def admitted(name, gates, age, load):
    spec = SKILLS[name]
    return (
        spec.timeout_s is not None
        and load == spec.load
        and 0 <= age <= spec.freshness_s
        and all(gates.get(g) == "PASS" for g in spec.gates)
    )


def evidence(*facts):
    if len(facts) != 5:
        raise ValueError("five separate observations required")
    return dict(zip(FACTS, (*facts, all(x is True for x in facts)), strict=True))
