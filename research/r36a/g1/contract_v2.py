"""R36-A G1 Joint Interface Contract v2 (Pure Stdlib, Zero Implementation Dependencies).

Aligned verbatim with `docs/plans/R36_JOINT.md#joint-v2`, `reports/audit_r36/G1_GATE.json`,
and the common supervisor selection seam (`research/r36b/policy.py`).

Design invariants:
- Pure value dataclasses only: NO live controller references, NO plant/XR/evaluator imports,
  NO numpy/torch/ROS dependencies.
- Strict clock separation: proprioception capture time (`proprio_capture_t_s`) is NEVER
  replaced by visual source time (`vision_source_tick`) or visual publish time
  (`vision_last_update_tick`).
- Hard rejection of v1 legacy objects and any privileged/future/label fields.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from typing import Any, Protocol

CONTRACT_VERSION: int = 2
CONTRACT_SCHEMA: str = "rua.r36.selector_contract.v2"

# Shared timing & budget constants locked by G1_GATE.json & R36_JOINT.md#joint-v2
FEEDBACK_HZ: int = 100
PHYSICS_HZ: int = 500
DEADLINE_TICK: int = 4200
FINAL_WINDOW_REL_STEPS_HALF_OPEN: tuple[int, int] = (20900, 21000)
PROPRIO_STALE_GATE_S: float = 0.025
NOMINAL_VISION_LAG_TICKS: int = 3
MAX_EXTRA_WAIT_TICKS: int = 18
MAX_STALE_WAIT_TICKS: int = 8  # Counted INSIDE the same 18-tick window
STABLE_DISTINCT_CONSECUTIVE_SOURCES: int = 6
STABLE_OBJ_SPEED_MAX_MS: float = 0.025
COMMON_MAX_RECOVERIES: int = 3

ALLOWED_ACTIONS: tuple[str, ...] = (
    "H1",
    "WAIT",
    "RELEASE",
    "POLISH",
    "ARM",
    "BASE",
    "HOLD",
)

D2_CONTACT_STATES: tuple[str, ...] = (
    "AIRBORNE",
    "FIRST_TOUCH_OR_UNSETTLED",
    "SUSTAINED_SUPPORT_MOVING",
    "VERTICAL_STALL_ON_TABLE",
)

APPLIED_DESCENT_STATUSES: tuple[str, ...] = (
    "applied",
    "accepted",
    "busy_rejected",
    "withdrawn",
    "unknown",
)

PRIOR_DISPOSITIONS: tuple[str, ...] = (
    "none",
    "sent",
    "accepted",
    "applied",
    "busy",
    "withdrawn",
    "unresolved",
)

FORBIDDEN_LEAKAGE_KEYS: frozenset[str] = frozenset(
    {
        "disturbances",
        "disturbance_script",
        "seed",
        "vision_seed",
        "phase_offset",
        "shift",
        "scenario_id",
        "scenario_key",
        "block_id",
        "template",
        "family",
        "arm_name",
        "future_slot_b_xy",
        "slot_shift_tick",
        "slot_shift_xy",
        "expect_refusal",
        "ground_truth",
        "true_obj_xyz",
        "true_obj_vel",
        "true_obj_support",
        "true_pad_contacts",
        "at42",
        "verified_claim42",
        "physical_success",
        "label",
        "outcome",
        "allocation_table",
        "first_drive_ground_truth",
    }
)

# Machine-readable field table for cross-route exchange with Codex (R36-B G1 / J1)
V2_FIELD_TABLE: tuple[dict[str, Any], ...] = (
    {
        "field": "phase",
        "type": "str",
        "unit": "enum",
        "clock": "task_tick",
        "missing": "required",
        "notes": "Current frozen controller phase (DESCEND_PLACE or VERIFY_TERMINAL for H2 overrides).",
    },
    {
        "field": "row",
        "type": "tuple[float, ...]",
        "unit": "52-float observable feed",
        "clock": "mixed_explicit_cols",
        "missing": "required_len_52",
        "notes": "Sanitized 52d observable feed; row[3]=0.0 (no wall mono_ns), row[46]=0.0 (no rel_event_flags).",
    },
    {
        "field": "goal_xy",
        "type": "tuple[float, float]",
        "unit": "m",
        "clock": "effective_intent",
        "missing": "required",
        "notes": "Currently effective Station B slot (x in (0.39,0.75), y in (0.68,1.26)); future switches withheld.",
    },
    {
        "field": "goal_version",
        "type": "int",
        "unit": "ordinal",
        "clock": "effective_intent",
        "missing": "required_in_{1,2}",
        "notes": "Monotonic effective goal version; change isolates D2 history, wait window, and descent origin.",
    },
    {
        "field": "vision_source_tick",
        "type": "int | None",
        "unit": "100 Hz feedback tick",
        "clock": "vision_source_s",
        "missing": "None_if_unavailable",
        "notes": "True source feedback tick s (0 <= s <= t); total source age is t - s (nominal 3).",
    },
    {
        "field": "vision_last_update_tick",
        "type": "int | None",
        "unit": "100 Hz feedback tick",
        "clock": "vision_publish_u",
        "missing": "None_if_unavailable",
        "notes": "Most recent feedback tick u where a new usable source frame was published; repeat age is t - u (nominal 0).",
    },
    {
        "field": "previous",
        "type": "tuple[int, int, int, str] | None",
        "unit": "(cid, op, epoch, disposition)",
        "clock": "command_ledger",
        "missing": "None_before_first_cmd",
        "notes": "Public disposition of prior command owned by common executor; selector never mutates transactions.",
    },
    {
        "field": "last_observed_active",
        "type": "tuple[int, int, int] | None",
        "unit": "(active_cmd_id, epoch, first_seen_tick)",
        "clock": "proprio_feedback",
        "missing": "None_if_idle",
        "notes": "Observable active command proxy from feed[6]; explicitly marked proxy, never privileged first-drive truth.",
    },
    {
        "field": "remaining_ticks",
        "type": "int",
        "unit": "100 Hz ticks",
        "clock": "task_tick",
        "missing": "required_4200_minus_t",
        "notes": "max(0, 4200 - t); remaining_budget_s = remaining_ticks * 0.01.",
    },
    {
        "field": "sub_iters",
        "type": "int",
        "unit": "count",
        "clock": "controller_state",
        "missing": "required_nonneg",
        "notes": "Frozen controller sub_iters in current phase (0..8 in DESCEND_PLACE).",
    },
    {
        "field": "attempts",
        "type": "int",
        "unit": "count",
        "clock": "controller_state",
        "missing": "required_0_to_3",
        "notes": "Frozen controller recovery_attempts under unified cap 3.",
    },
    {
        "field": "wait_count",
        "type": "int",
        "unit": "count",
        "clock": "d2_wait_window",
        "missing": "required_nonneg",
        "notes": "Committed active H2 WAIT ticks in current placement round (bounded by 18).",
    },
    {
        "field": "stale_wait_count",
        "type": "int",
        "unit": "count",
        "clock": "d2_wait_window",
        "missing": "required_nonneg",
        "notes": "Committed active H2 stale-vision WAIT ticks (cap 8, counted inside same 18-tick window).",
    },
    {
        "field": "first_wait_tick",
        "type": "int | None",
        "unit": "100 Hz feedback tick",
        "clock": "d2_wait_window",
        "missing": "None_before_first_wait",
        "notes": "Tick of first committed active WAIT in this placement round; never reset by drops/skips/withdrawals.",
    },
    {
        "field": "wait_elapsed_ticks",
        "type": "int",
        "unit": "100 Hz ticks",
        "clock": "d2_wait_window",
        "missing": "0_if_no_wait",
        "notes": "tick - first_wait_tick when first_wait_tick is set; hard cutoff at >= 18 even across skipped ticks or busy spans.",
    },
    {
        "field": "available",
        "type": "tuple[str, ...]",
        "unit": "allowed action names",
        "clock": "supervisor_gate",
        "missing": "required_subset_of_ALLOWED_ACTIONS",
        "notes": "Admissible actions supplied by common supervisor; H1 is always admissible.",
    },
    {
        "field": "d2_history",
        "type": "tuple[D2SampleV2, ...]",
        "unit": "causal D2 sample sequence",
        "clock": "selected_feedback_ticks",
        "missing": "empty_outside_D2",
        "notes": "Causal selected D2 frames in current placement round/goal_version/epoch with source tick, EE z, obj pos/vel, support, pad contacts.",
    },
    {
        "field": "last_applied_descent",
        "type": "AppliedDescentRecordV2 | None",
        "unit": "record",
        "clock": "command_ledger",
        "missing": "None_if_no_applied_descent",
        "notes": "Origin EE z and status of last actually accepted/applied DESCEND_PLACE command; rejected/withdrawn/unknown never count as progress.",
    },
    {
        "field": "last_cmd_tick",
        "type": "int",
        "unit": "100 Hz feedback tick",
        "clock": "controller_state",
        "missing": "-100_or_-1_if_none",
        "notes": "Frozen controller last_cmd_tick.",
    },
    {
        "field": "phase_enter_tick",
        "type": "int",
        "unit": "100 Hz feedback tick",
        "clock": "controller_state",
        "missing": "required_nonneg",
        "notes": "Frozen controller phase_enter_tick.",
    },
    {
        "field": "h1_default_action",
        "type": "str | None",
        "unit": "enum",
        "clock": "supervisor_probe",
        "missing": "optional_inferred_if_None",
        "notes": "What frozen H1 chose on this opportunity (RELEASE/POLISH/ARM/BASE/HOLD); purely observable from frozen H1 on same row.",
    },
    {
        "field": "station_b_yaw_rad",
        "type": "float",
        "unit": "rad",
        "clock": "effective_intent",
        "missing": "default_0.0",
        "notes": "Public Station B heading (0.0 for parallel two-station).",
    },
)


@dataclass(frozen=True)
class D2SampleV2:
    """One causal visible D2 observation sample within the current placement round."""

    tick: int
    vision_source_tick: int | None
    vision_last_update_tick: int | None
    vision_usable: bool
    ee_z_m: float
    obj_xyz_m: tuple[float, float, float]
    obj_vel_ms: tuple[float, float, float]
    obj_support_est: int
    pad_contacts_est: int
    last_cmd_tick: int


@dataclass(frozen=True)
class AppliedDescentRecordV2:
    """Observable submission/application record for the last DESCEND_PLACE command."""

    cmd_id: int
    epoch: int
    goal_version: int
    sent_tick: int
    ack_tick: int | None
    start_ee_z_m: float
    target_ref_dz_m: float
    status: str  # One of APPLIED_DESCENT_STATUSES


@dataclass(frozen=True)
class ChoiceViewV2:
    """Immutable, sanitized, implementation-independent selector input view (v2)."""

    phase: str
    row: tuple[float, ...]
    goal_xy: tuple[float, float]
    goal_version: int
    vision_source_tick: int | None
    vision_last_update_tick: int | None
    previous: tuple[int, int, int, str] | None
    last_observed_active: tuple[int, int, int] | None
    remaining_ticks: int
    sub_iters: int
    attempts: int
    wait_count: int
    stale_wait_count: int
    first_wait_tick: int | None
    wait_elapsed_ticks: int
    available: tuple[str, ...]
    d2_history: tuple[D2SampleV2, ...] = ()
    last_applied_descent: AppliedDescentRecordV2 | None = None
    last_cmd_tick: int = -100
    phase_enter_tick: int = 0
    h1_default_action: str | None = None
    station_b_yaw_rad: float = 0.0
    contract_version: int = CONTRACT_VERSION


@dataclass(frozen=True)
class ActionBudgetDiagV2:
    """Per-action feasibility, physical budget, diagnostic claim budget, and rejection reason."""

    action: str
    eligible: bool
    phys_budget_s: float | None
    phys_margin_s: float | None
    claim_budget_s: float | None
    claim_margin_s: float | None
    claim_budget_role: str  # Explicitly "diagnostic_only"
    rejection_reason: str


@dataclass(frozen=True)
class SelectorDiagnosticsV2:
    """Read-only diagnostic trace emitted alongside pure select(view) -> str."""

    action: str
    mode: str  # "H2_full", "H2_D2_only", "H2_D3_only"
    phase: str
    tick: int
    reason: str
    release_class: str  # "none", "inherited_h1_release", "h2_early_stall_release"
    d2_contact_state: str  # One of D2_CONTACT_STATES or "NA"
    distinct_stable_b_sources: int
    vision_total_age_ticks: int | None
    vision_repeat_age_ticks: int | None
    wait_elapsed_ticks: int
    wait_count: int
    stale_wait_count: int
    descent_progress_known: bool
    descent_dz_mm: float | None
    d3_action_diags: tuple[ActionBudgetDiagV2, ...] = ()


class SelectorFn(Protocol):
    """Pure module-level selector function signature (no closures, no default args)."""

    def __call__(self, view: ChoiceViewV2) -> str: ...


def canonical_sha256(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest()


def check_no_forbidden_keys(mapping: dict[str, Any], *, context: str = "input") -> None:
    """Hard-reject any privileged, future, or label keys in dict representations."""
    bad = sorted(k for k in mapping if k in FORBIDDEN_LEAKAGE_KEYS)
    if bad:
        raise ValueError(f"Forbidden leakage key(s) in {context}: {bad}")
    for k, v in mapping.items():
        if isinstance(v, dict):
            check_no_forbidden_keys(v, context=f"{context}.{k}")
        elif isinstance(v, list):
            for idx, item in enumerate(v):
                if isinstance(item, dict):
                    check_no_forbidden_keys(item, context=f"{context}.{k}[{idx}]")


def reject_legacy_v1_object(obj: Any) -> None:
    """Explicitly reject v1 VisibleObservation / R36PolicySession objects from the v2 path."""
    cls_name = type(obj).__name__
    mod_name = getattr(type(obj), "__module__", "")
    if cls_name in {
        "VisibleObservation",
        "TaskIntent",
        "PriorCommandOutcome",
        "R36PolicySession",
    } or ("interface_r36a" in mod_name or "policy_h2" in mod_name):
        raise TypeError(
            f"Legacy v1 object {mod_name}.{cls_name} is forbidden in the R36-G1 v2 common path"
        )


def validate_choice_view_v2(view: Any) -> None:
    """Validate structural, causal, clock, and anti-leakage invariants on ChoiceViewV2."""
    reject_legacy_v1_object(view)
    if not isinstance(view, ChoiceViewV2):
        raise TypeError(f"Expected ChoiceViewV2, got {type(view).__name__}")
    if view.contract_version != CONTRACT_VERSION:
        raise ValueError(
            f"Unsupported contract_version={view.contract_version}; expected {CONTRACT_VERSION}"
        )
    if len(view.row) != 52 or not all(
        isinstance(v, (int, float)) and math.isfinite(v) for v in view.row
    ):
        raise ValueError("row must contain 52 finite numeric values")
    t = int(round(view.row[0]))
    if abs(view.row[0] - t) > 1e-9 or t < 0:
        raise ValueError(f"Invalid feedback tick row[0]={view.row[0]}")
    if view.row[2] > view.row[1] + 1e-9:
        raise ValueError("Proprioception capture time row[2] cannot exceed visible time row[1]")
    if view.goal_version not in (1, 2):
        raise ValueError(f"Invalid goal_version={view.goal_version}")
    gx, gy = view.goal_xy
    if not (0.39 < gx < 0.75 and 0.68 < gy < 1.26):
        raise ValueError(f"goal_xy outside Station B bounds: {view.goal_xy}")
    if view.vision_source_tick is not None:
        if not (isinstance(view.vision_source_tick, int) and 0 <= view.vision_source_tick <= t):
            raise ValueError(
                f"Invalid or future vision_source_tick={view.vision_source_tick} at tick={t}"
            )
    if view.vision_last_update_tick is not None:
        if not (
            isinstance(view.vision_last_update_tick, int) and 0 <= view.vision_last_update_tick <= t
        ):
            raise ValueError(
                f"Invalid or future vision_last_update_tick={view.vision_last_update_tick} at tick={t}"
            )
        if (
            view.vision_source_tick is not None
            and view.vision_source_tick > view.vision_last_update_tick
        ):
            raise ValueError("vision_source_tick cannot exceed vision_last_update_tick")
    if view.remaining_ticks != max(0, DEADLINE_TICK - t):
        raise ValueError(
            f"remaining_ticks={view.remaining_ticks} inconsistent with tick={t} (expected {max(0, DEADLINE_TICK - t)})"
        )
    if not (0 <= view.attempts <= COMMON_MAX_RECOVERIES):
        raise ValueError(f"attempts={view.attempts} outside [0, {COMMON_MAX_RECOVERIES}]")
    if (
        view.sub_iters < 0
        or view.wait_count < 0
        or view.stale_wait_count < 0
        or view.wait_elapsed_ticks < 0
    ):
        raise ValueError("Negative iteration or wait counter")
    if view.stale_wait_count > view.wait_count:
        raise ValueError("stale_wait_count cannot exceed wait_count")
    if view.first_wait_tick is not None:
        if view.first_wait_tick > t:
            raise ValueError("first_wait_tick cannot lie in the future")
        if view.wait_elapsed_ticks != t - view.first_wait_tick:
            raise ValueError("wait_elapsed_ticks must equal tick - first_wait_tick")
    elif view.wait_elapsed_ticks != 0:
        raise ValueError("wait_elapsed_ticks must be 0 when first_wait_tick is None")
    if (
        not view.available
        or "H1" not in view.available
        or any(a not in ALLOWED_ACTIONS for a in view.available)
    ):
        raise ValueError(f"Invalid available actions: {view.available}")
    if view.previous is not None and view.previous[3] not in PRIOR_DISPOSITIONS:
        raise ValueError(f"Unknown prior disposition: {view.previous[3]}")
    if view.last_applied_descent is not None:
        rec = view.last_applied_descent
        if rec.status not in APPLIED_DESCENT_STATUSES:
            raise ValueError(f"Unknown descent status: {rec.status}")
        if rec.sent_tick > t:
            raise ValueError("last_applied_descent.sent_tick cannot lie in the future")
    for s in view.d2_history:
        if s.tick > t:
            raise ValueError("Future sample in d2_history")
        if s.vision_source_tick is not None and s.vision_source_tick > s.tick:
            raise ValueError("Future vision_source_tick in d2_history")


def choice_view_to_dict(view: ChoiceViewV2) -> dict[str, Any]:
    """Serialize ChoiceViewV2 deterministically for fixture exchange."""
    validate_choice_view_v2(view)
    return asdict(view)


def choice_view_from_dict(data: dict[str, Any]) -> ChoiceViewV2:
    """Deserialize and strictly validate ChoiceViewV2 from JSON dict (rejecting leakage keys)."""
    check_no_forbidden_keys(data, context="ChoiceViewV2")
    d2_hist = tuple(
        D2SampleV2(
            tick=int(item["tick"]),
            vision_source_tick=None
            if item["vision_source_tick"] is None
            else int(item["vision_source_tick"]),
            vision_last_update_tick=(
                None
                if item["vision_last_update_tick"] is None
                else int(item["vision_last_update_tick"])
            ),
            vision_usable=bool(item["vision_usable"]),
            ee_z_m=float(item["ee_z_m"]),
            obj_xyz_m=tuple(float(v) for v in item["obj_xyz_m"]),
            obj_vel_ms=tuple(float(v) for v in item["obj_vel_ms"]),
            obj_support_est=int(item["obj_support_est"]),
            pad_contacts_est=int(item["pad_contacts_est"]),
            last_cmd_tick=int(item["last_cmd_tick"]),
        )
        for item in data.get("d2_history", ())
    )
    lad_raw = data.get("last_applied_descent")
    lad = (
        None
        if lad_raw is None
        else AppliedDescentRecordV2(
            cmd_id=int(lad_raw["cmd_id"]),
            epoch=int(lad_raw["epoch"]),
            goal_version=int(lad_raw["goal_version"]),
            sent_tick=int(lad_raw["sent_tick"]),
            ack_tick=None if lad_raw["ack_tick"] is None else int(lad_raw["ack_tick"]),
            start_ee_z_m=float(lad_raw["start_ee_z_m"]),
            target_ref_dz_m=float(lad_raw["target_ref_dz_m"]),
            status=str(lad_raw["status"]),
        )
    )
    prev_raw = data.get("previous")
    prev = (
        None
        if prev_raw is None
        else (int(prev_raw[0]), int(prev_raw[1]), int(prev_raw[2]), str(prev_raw[3]))
    )
    loa_raw = data.get("last_observed_active")
    loa = None if loa_raw is None else (int(loa_raw[0]), int(loa_raw[1]), int(loa_raw[2]))
    view = ChoiceViewV2(
        phase=str(data["phase"]),
        row=tuple(float(v) for v in data["row"]),
        goal_xy=(float(data["goal_xy"][0]), float(data["goal_xy"][1])),
        goal_version=int(data["goal_version"]),
        vision_source_tick=(
            None if data.get("vision_source_tick") is None else int(data["vision_source_tick"])
        ),
        vision_last_update_tick=(
            None
            if data.get("vision_last_update_tick") is None
            else int(data["vision_last_update_tick"])
        ),
        previous=prev,
        last_observed_active=loa,
        remaining_ticks=int(data["remaining_ticks"]),
        sub_iters=int(data["sub_iters"]),
        attempts=int(data["attempts"]),
        wait_count=int(data["wait_count"]),
        stale_wait_count=int(data["stale_wait_count"]),
        first_wait_tick=(
            None if data.get("first_wait_tick") is None else int(data["first_wait_tick"])
        ),
        wait_elapsed_ticks=int(data["wait_elapsed_ticks"]),
        available=tuple(str(a) for a in data["available"]),
        d2_history=d2_hist,
        last_applied_descent=lad,
        last_cmd_tick=int(data.get("last_cmd_tick", -100)),
        phase_enter_tick=int(data.get("phase_enter_tick", 0)),
        h1_default_action=(
            None if data.get("h1_default_action") is None else str(data["h1_default_action"])
        ),
        station_b_yaw_rad=float(data.get("station_b_yaw_rad", 0.0)),
        contract_version=int(data.get("contract_version", CONTRACT_VERSION)),
    )
    validate_choice_view_v2(view)
    return view
