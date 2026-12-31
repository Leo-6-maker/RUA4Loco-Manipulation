"""Public contracts for a single episode, independent of the controller transport."""

from dataclasses import dataclass, field
from enum import StrEnum
from math import isclose, isfinite
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FailureCode(StrEnum):
    UNKNOWN_SKILL = "unknown_skill"
    INVALID_ARGUMENT = "invalid_argument"
    UNSUPPORTED = "unsupported_capability"
    TARGET_NOT_FOUND = "target_not_found"
    TARGET_UNREACHABLE = "target_unreachable"
    TARGET_MOVED = "target_moved"
    BASE_MISALIGNED = "base_misaligned"
    IK_FAILED = "ik_failed"
    GRASP_FAILED = "grasp_failed"
    OBJECT_SLIPPED = "object_slipped"
    COLLISION = "collision"
    TIMEOUT = "timeout"
    SAFETY_STOP = "safety_stop"
    BACKEND_ERROR = "backend_error"
    BUDGET = "episode_budget"
    CANCELLED = "cancelled"
    EFFECT_MISSING = "effect_missing"
    STALE_OBSERVATION = "stale_observation"
    GAIT_UNSETTLED = "gait_unsettled"
    UNRECOVERABLE_FAULT = "unrecoverable_fault"


class SkillStatus(StrEnum):
    REJECTED = "rejected"
    FAILED = "failed"
    COMPLETED = "completed"
    VERIFIED = "verified"


@dataclass(frozen=True)
class Pose:
    """World +x forward, +y left, +z up, metres. Quaternion xyzw, unit length."""

    x: float
    y: float = 0.0
    z: float = 0.0
    xyzw: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)

    def __post_init__(self):
        if not all(map(isfinite, (self.x, self.y, self.z, *self.xyzw))):
            raise ValueError("Pose components must be finite")
        if len(self.xyzw) != 4 or not isclose(sum(q * q for q in self.xyzw), 1.0, abs_tol=1e-6):
            raise ValueError("Expected a unit xyzw quaternion")

    @property
    def xyz(self) -> tuple[float, float, float]:
        return self.x, self.y, self.z


@dataclass(frozen=True)
class ObjectState:
    pose: Pose
    held: bool
    support_mask: int = 1
    speed: float = 0.0


@dataclass(frozen=True)
class RobotState:
    base: Pose
    ee: Pose
    gripper_width: float
    safety_stop: bool = False
    feet_mask: int = 15
    loco_settled_steps: int = 100
    base_speed_xy: float = 0.0
    walk_busy: bool = False
    tilt_deg: float = 0.0


@dataclass(frozen=True)
class Observation:
    timestamp: float
    robot: RobotState
    objects: dict[str, ObjectState]
    place_target: Pose
    obs_timestamp: float | None = None

    @property
    def obs_age_s(self) -> float:
        if self.obs_timestamp is None:
            return 0.0
        return max(0.0, self.timestamp - self.obs_timestamp)


@dataclass(frozen=True)
class BackendCapabilities:
    skills: frozenset[str]
    dt: float
    reach_m: float
    base_limit_m: float

    def __post_init__(self):
        if not all(isfinite(x) and x > 0 for x in (self.dt, self.reach_m, self.base_limit_m)):
            raise ValueError("Backend timing and workspace bounds must be finite and positive")


@dataclass(frozen=True)
class SkillRequest:
    request_id: str
    skill_name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    timeout_s: float = 0.5


@dataclass(frozen=True)
class Command:
    request: SkillRequest
    goal: Pose | None = None


@dataclass(frozen=True)
class Step:
    completed: bool = False
    failure: FailureCode | None = None


@dataclass(frozen=True)
class SkillResult:
    request_id: str
    status: SkillStatus
    accepted: bool
    execution_completed: bool
    effect_verified: bool | None
    failure_code: FailureCode | None
    duration_s: float
    evidence: dict[str, Any]
    retryable: bool

    @property
    def verified(self) -> bool:
        """Physical effect contract. The historical .ok also accepts mere completion."""
        return (
            self.status == SkillStatus.VERIFIED
            and self.accepted
            and self.execution_completed
            and self.effect_verified is True
            and self.failure_code is None
        )

    @property
    def ok(self) -> bool:
        return self.status in (SkillStatus.COMPLETED, SkillStatus.VERIFIED)


@dataclass(frozen=True)
class ExecutionEvent:
    timestamp: float
    kind: str
    data: dict[str, Any]


@dataclass(frozen=True)
class EpisodeResult:
    task_success: bool
    agent_reported_success: bool
    false_success_events: int
    skill_calls: int
    retries: int
    replans: int
    simulation_s: float
    wall_s: float
    failure_codes: list[FailureCode]
    termination: str


class HarnessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)
    precondition_check: bool = True
    execution_monitor: bool = True
    outcome_verification: bool = True
    local_recovery: bool = True
    structured_feedback: bool = True
    # R32/R33 explicit 5-primitive execution-harness controls (backward-compatible defaults)
    active_cancel: bool = True
    fault_diagnosis: bool = True
    arm_replan: bool = True
    base_reposition: bool = True
    max_obs_age_s: float | None = None
    require_gait_settle: bool = False
    min_settled_steps: int = Field(default=55, ge=0, le=2000)
    max_retries: int = Field(default=2, ge=0, le=10)
    max_replans: int = Field(default=1, ge=0, le=10)
    max_calls: int = Field(default=24, ge=1, le=1000)
    max_sim_s: float = Field(default=5.0, gt=0, le=600)
