"""Strict Whitelisted Online Interface & `propose`/`commit`/`withdraw` Transaction Core for R36-A.

Enforces `docs/plans/R36_JOINT.md` §2:
  - Closed online input whitelist rejecting any disturbance schedule, seed, sample/block ID,
    future target, ground truth, or outcome label at runtime.
  - Pure deterministic `propose` / `commit` / `withdraw` lifecycle with pending non-reissue
    invariant and canonical JSON `snapshot()` / `restore()` rollback semantics.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

ALLOWED_OBS_KEYS = frozenset(
    {
        "tick",
        "sim_t_s",
        "obs_t_s",
        "obs_age_ticks",
        "obs_dropped",
        "mode",
        "epoch",
        "arm_busy",
        "walk_busy",
        "ee_xyz_m",
        "base_xyz_m",
        "base_yaw_rad",
        "obj_xyz_m",
        "obj_vel_ms",
        "pad_contacts",
        "obj_support",
        "feet_mask",
        "loco_settled_steps",
    }
)
ALLOWED_INTENT_KEYS = frozenset(
    {
        "active_slot_b_xy_m",
        "target_version",
        "station_b_yaw_rad",
        "remaining_budget_s",
        "recovery_limit",
    }
)
ALLOWED_PRIOR_KEYS = frozenset(
    {
        "prior_cmd_status",
        "last_proposal_id",
        "last_committed_epoch",
    }
)
FORBIDDEN_LEAKAGE_KEYS = frozenset(
    {
        "disturbances",
        "release_b",
        "nominal_release_Jy_Ns",
        "seed",
        "vision_seed",
        "block_id",
        "candidate_id",
        "sample_id",
        "future_slot_b_xy",
        "slot_shift_tick",
        "slot_shift_xy",
        "ground_truth",
        "outcome",
        "at42",
        "label",
        "fork_tick",
        "fork_k",
        "stratum",
    }
)


def validate_online_dict(raw: dict[str, Any], allowed: frozenset[str], section: str) -> None:
    """Reject unknown or forbidden offline/future/label keys immediately."""
    keys = set(raw.keys())
    leaked = sorted(keys & FORBIDDEN_LEAKAGE_KEYS)
    if leaked:
        raise ValueError(f"FORBIDDEN leakage keys in {section}: {leaked}")
    extra = sorted(keys - allowed)
    if extra:
        raise ValueError(f"Non-whitelisted keys in {section}: {extra}")
    missing = sorted(allowed - keys)
    if missing:
        raise ValueError(f"Missing required whitelisted keys in {section}: {missing}")


@dataclass(frozen=True)
class VisibleObservation:
    tick: int
    sim_t_s: float
    obs_t_s: float
    obs_age_ticks: int
    obs_dropped: bool
    mode: int
    epoch: int
    arm_busy: bool
    walk_busy: bool
    ee_xyz_m: tuple[float, float, float]
    base_xyz_m: tuple[float, float, float]
    base_yaw_rad: float
    obj_xyz_m: tuple[float, float, float]
    obj_vel_ms: tuple[float, float, float]
    pad_contacts: int
    obj_support: int
    feet_mask: int
    loco_settled_steps: int

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> VisibleObservation:
        validate_online_dict(d, ALLOWED_OBS_KEYS, "VisibleObservation")
        return cls(
            tick=int(d["tick"]),
            sim_t_s=float(d["sim_t_s"]),
            obs_t_s=float(d["obs_t_s"]),
            obs_age_ticks=int(d["obs_age_ticks"]),
            obs_dropped=bool(d["obs_dropped"]),
            mode=int(d["mode"]),
            epoch=int(d["epoch"]),
            arm_busy=bool(d["arm_busy"]),
            walk_busy=bool(d["walk_busy"]),
            ee_xyz_m=tuple(float(v) for v in d["ee_xyz_m"]),  # type: ignore[arg-type]
            base_xyz_m=tuple(float(v) for v in d["base_xyz_m"]),  # type: ignore[arg-type]
            base_yaw_rad=float(d["base_yaw_rad"]),
            obj_xyz_m=tuple(float(v) for v in d["obj_xyz_m"]),  # type: ignore[arg-type]
            obj_vel_ms=tuple(float(v) for v in d["obj_vel_ms"]),  # type: ignore[arg-type]
            pad_contacts=int(d["pad_contacts"]),
            obj_support=int(d["obj_support"]),
            feet_mask=int(d["feet_mask"]),
            loco_settled_steps=int(d["loco_settled_steps"]),
        )


@dataclass(frozen=True)
class TaskIntent:
    active_slot_b_xy_m: tuple[float, float]
    target_version: int
    station_b_yaw_rad: float
    remaining_budget_s: float
    recovery_limit: int = 3

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> TaskIntent:
        validate_online_dict(d, ALLOWED_INTENT_KEYS, "TaskIntent")
        return cls(
            active_slot_b_xy_m=(
                float(d["active_slot_b_xy_m"][0]),
                float(d["active_slot_b_xy_m"][1]),
            ),
            target_version=int(d["target_version"]),
            station_b_yaw_rad=float(d["station_b_yaw_rad"]),
            remaining_budget_s=float(d["remaining_budget_s"]),
            recovery_limit=int(d["recovery_limit"]),
        )


@dataclass(frozen=True)
class PriorCommandOutcome:
    prior_cmd_status: str
    last_proposal_id: int | None
    last_committed_epoch: int

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> PriorCommandOutcome:
        validate_online_dict(d, ALLOWED_PRIOR_KEYS, "PriorCommandOutcome")
        status = str(d["prior_cmd_status"])
        if status not in ("none", "accepted", "busy", "cancelled", "withdrawn", "rejected"):
            raise ValueError(f"Invalid prior_cmd_status: {status}")
        return cls(
            prior_cmd_status=status,
            last_proposal_id=None if d["last_proposal_id"] is None else int(d["last_proposal_id"]),
            last_committed_epoch=int(d["last_committed_epoch"]),
        )


@dataclass(frozen=True)
class CandidateProposal:
    """Shared R36 proposal output (existing primitives only, withdrawable ID, expected epoch, pending flag)."""

    policy_id: str
    tick: int
    proposal_id: int | None
    primitive: str  # NOOP | MOVE_ARM | CANCEL | GRIP | RELEASE | WALK | VERIFY_CLAIM
    expected_epoch: int
    params: dict[str, Any]
    decision_point: str
    decision_choice: str
    decision_reason: str
    pending_submission: bool
    next_phase: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def canonical_sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()
