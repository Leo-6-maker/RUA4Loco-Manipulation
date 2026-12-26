"""Step-Indexed Anonymous-First 2 ms Physical Scoring Engine v2 for SYS0-R35-A (A1.2 Revision).

Preserves G0-locked `research/r35a/scoring35a.py` untouched. Reads immutable plant artifacts
strictly by actual integer physical step numbers (`states.bin` col 0) rather than row counts.

Key v2 hardening over G0 `scoring35a.py`:
  1. Explicit step-clock integrity validation: detects missing frames (step gaps), duplicate steps,
     out-of-order steps, claim window exceeding recorded tail, and residual frames after early stop.
  2. Split safety evaluation using exact `first_safety_failure_step` separating pre-42 s (`< origin+21000`)
     from the 42-44 s protective tail (`[origin+21000, origin+22000)`).
  3. Exact step-indexed windows:
       - Strict 42.0 s final window: exact step set `[origin + 20900, origin + 21000)`.
       - Strict 44.0 s tail window: exact step set `[origin + 21900, origin + 22000)`.
       - Claim window at claim tick t: exact step set `[origin + 5*t - 100, origin + 5*t)`.
     Never substitutes the last available 100 rows when truncated; missing windows report `"NA"` while
     keeping denominator intact.
  4. Active recovery ordered milestone verification:
       close_cmd -> first_dual_pad -> dual_pad_lift_580 -> reopen_cmd -> pad_detach -> qual_window,
     explicitly flagging unintended mid-air/post-grasp slip (`pad == 0` before any `reopen_cmd`).
  5. Explicit audit of `tick == 4200` active task commands and first post-deadline applied command.
  6. Component-wise HOLD target-angle (`latch_q`) and target-velocity (`0.0`) check against `ticks.bin`,
     separate actual joint motion extrema, and unrounded 3D drift/support/pad/feet/speed extrema for
     both 42 s and 44 s windows (explicitly scoped as Table-B supported HOLD, NOT B suspended-carry).
"""

from __future__ import annotations

import csv
import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

STRICT_DEADLINE_TICKS = 4200
STRICT_DEADLINE_REL_STEPS = 21000  # [20900, 21000) -> 42.000 s
EXTENDED_OBS_REL_STEPS = 22000  # [21900, 22000) -> 44.000 s
QUAL_WIN_LEN = 100  # 200 ms continuous stability
XY_TOL_MM = 15.0  # inclusive (<= 15.0 mm)
OBJ_SPD_TOL_MS = 0.015  # strict (< 0.015 m/s)
LIFT_Z_MIN_M = 0.580  # inclusive (>= 0.580 m)

# DEV-calibrated locked thresholds (PROTOCOL.md)
RETRACT_EE_Z_MIN_M = 0.600
RETRACT_EE_OBJ_MIN_M = 0.085
RETRACT_CONSEC_STEPS = 50
SETTLE_BASE_SPD_MAX_MS = 0.015
SETTLE_ARM_DQ_MAX_RADS = 0.100
SETTLE_CONSEC_STEPS = 100

ACTIVE_TASK_EVENTS = frozenset({"submit", "walk", "grip"})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class StepIntegrity:
    total_rows: int
    first_step: int | None
    last_step: int | None
    all_integer_steps: bool
    missing_gap_count: int
    first_gap: tuple[int, int] | None
    duplicate_step_count: int
    first_duplicate_step: int | None
    out_of_order_count: int
    first_out_of_order: tuple[int, int] | None
    contiguous: bool


@dataclass(frozen=True)
class HoldTicksAudit:
    ticks_present: bool
    hold_tick_count: int
    latch_q_from_states: tuple[float, ...] | None
    target_q_max_abs_err: float | None
    target_q_per_joint_max_err: tuple[float, ...] | None
    target_dq_max_abs_err: float | None
    target_q_exact_zero: bool | None
    target_dq_exact_zero: bool | None


@dataclass(frozen=True)
class AnonymousPhysicsV2:
    states_all: np.ndarray  # (N, 64) float64
    steps: np.ndarray  # (N,) int64
    step_to_idx: dict[int, int]
    duplicate_steps: frozenset[int]
    integrity: StepIntegrity
    origin_k: int
    origin_reached: bool
    stop_markers: list[tuple[int | None, str]]
    first_stop_marker_step: int | None
    residual_steps_after_stop: int
    hold_k: int | None
    hold_120_end_k: int | None
    post_deadline_walk_stop_k: int | None
    events: list[dict[str, Any]]
    states_sha256: str
    states_phys_sha256: str
    hold_ticks: HoldTicksAudit


def _check_step_integrity(
    col0: np.ndarray,
) -> tuple[np.ndarray, dict[int, int], frozenset[int], StepIntegrity]:
    n = int(len(col0))
    if n == 0:
        return (
            np.zeros(0, dtype=np.int64),
            {},
            frozenset(),
            StepIntegrity(0, None, None, True, 0, None, 0, None, 0, None, True),
        )
    all_int = bool(np.all(np.isfinite(col0)) and np.all(np.floor(col0) == col0))
    steps = np.rint(col0).astype(np.int64)
    diffs = np.diff(steps)

    gap_idx = np.where(diffs > 1)[0]
    first_gap = (int(steps[gap_idx[0]]), int(steps[gap_idx[0] + 1])) if len(gap_idx) > 0 else None

    ooo_idx = np.where(diffs < 0)[0]
    first_ooo = (int(steps[ooo_idx[0]]), int(steps[ooo_idx[0] + 1])) if len(ooo_idx) > 0 else None

    seen: dict[int, int] = {}
    dups: set[int] = set()
    first_dup: int | None = None
    for idx, s in enumerate(steps.tolist()):
        if s in seen:
            dups.add(s)
            if first_dup is None:
                first_dup = s
        else:
            seen[s] = idx

    contiguous = bool(all_int and len(gap_idx) == 0 and len(ooo_idx) == 0 and len(dups) == 0)
    integ = StepIntegrity(
        total_rows=n,
        first_step=int(steps[0]),
        last_step=int(steps[-1]),
        all_integer_steps=all_int,
        missing_gap_count=int(len(gap_idx)),
        first_gap=first_gap,
        duplicate_step_count=int(len(dups)),
        first_duplicate_step=first_dup,
        out_of_order_count=int(len(ooo_idx)),
        first_out_of_order=first_ooo,
        contiguous=contiguous,
    )
    return steps, seen, frozenset(dups), integ


def extract_anonymous_physics_v2(run_dir: Path) -> AnonymousPhysicsV2:
    """Parse strictly anonymous plant logs without reading scenario/policy/report."""
    states_path = run_dir / "states.bin"
    markers_path = run_dir / "markers.csv"
    events_path = run_dir / "events.csv"
    ticks_path = run_dir / "ticks.bin"

    raw = np.fromfile(states_path, dtype=np.float64)
    if raw.size == 0 or raw.size % 64 != 0:
        raise ValueError(f"Malformed states.bin in {run_dir}: {raw.size} doubles")
    states_all = raw.reshape(-1, 64)
    states_sha = sha256_file(states_path)
    phys_sha = hashlib.sha256(np.ascontiguousarray(states_all[:, :63]).tobytes()).hexdigest()

    steps, step_to_idx, dup_steps, integrity = _check_step_integrity(states_all[:, 0])

    origin_k = 0
    origin_reached = False
    stop_markers: list[tuple[int | None, str]] = []
    hold_k: int | None = None
    hold_120_end_k: int | None = None
    post_deadline_walk_stop_k: int | None = None

    for line in markers_path.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split(",")
        if not parts:
            continue
        if parts[0] == "END":
            reason = parts[2] if len(parts) >= 3 else ""
            if reason not in ("", "OK", "ok", "simulation_end", "hold_done"):
                tag = f"END:{reason}"
                if all(t != tag for _, t in stop_markers):
                    stop_markers.append((None, tag))
            continue
        if len(parts) >= 3 and parts[0].lstrip("-").isdigit():
            k_val, ev = int(parts[0]), parts[2]
            if ev == "origin":
                origin_k = k_val
                origin_reached = True
            elif ev == "HOLD" and hold_k is None:
                hold_k = k_val
            elif ev == "HOLD_120_END" and hold_120_end_k is None:
                hold_120_end_k = k_val
            elif ev == "post_deadline_walk_stop" and post_deadline_walk_stop_k is None:
                post_deadline_walk_stop_k = k_val
            elif ev.startswith("SAFETY_STOP"):
                stop_markers.append((k_val, ev))

    stop_steps = [k for k, _ in stop_markers if k is not None]
    first_stop_marker_step = min(stop_steps) if stop_steps else None
    residual_steps_after_stop = (
        int(np.sum(steps > first_stop_marker_step)) if first_stop_marker_step is not None else 0
    )

    events: list[dict[str, Any]] = []
    if events_path.exists():
        with events_path.open(encoding="utf-8", newline="") as ef:
            for row in csv.DictReader(ef):
                events.append(
                    {
                        "tick": int(row["tick"]),
                        "step": int(row["step"]),
                        "sim_time": float(row["sim_time"]),
                        "event": row["event"],
                        "id": int(row["id"]),
                        "epoch": int(row["epoch"]),
                        "dx": float(row["dx"]),
                        "dy": float(row["dy"]),
                        "dz": float(row["dz"]),
                        "dur": float(row["dur"]),
                        "grip": float(row["grip"]),
                    }
                )

    # Component-wise HOLD target-angle & target-velocity verification against ticks.bin
    hold_ticks = HoldTicksAudit(
        ticks_present=ticks_path.exists(),
        hold_tick_count=0,
        latch_q_from_states=None,
        target_q_max_abs_err=None,
        target_q_per_joint_max_err=None,
        target_dq_max_abs_err=None,
        target_q_exact_zero=None,
        target_dq_exact_zero=None,
    )
    if ticks_path.exists() and hold_k is not None and hold_k in step_to_idx:
        latch_q = states_all[step_to_idx[hold_k], 27:33]
        traw = np.fromfile(ticks_path, dtype=np.float64)
        if traw.size > 0 and traw.size % 24 == 0:
            tmat = traw.reshape(-1, 24)
            hold_t = tmat[tmat[:, 0] >= hold_k]
            if len(hold_t) > 0:
                per_j_q = np.max(np.abs(hold_t[:, 12:18] - latch_q), axis=0)
                max_q = float(np.max(per_j_q))
                max_dq = float(np.max(np.abs(hold_t[:, 18:24])))
                hold_ticks = HoldTicksAudit(
                    ticks_present=True,
                    hold_tick_count=int(len(hold_t)),
                    latch_q_from_states=tuple(float(v) for v in latch_q),
                    target_q_max_abs_err=max_q,
                    target_q_per_joint_max_err=tuple(float(v) for v in per_j_q),
                    target_dq_max_abs_err=max_dq,
                    target_q_exact_zero=(max_q == 0.0),
                    target_dq_exact_zero=(max_dq == 0.0),
                )

    return AnonymousPhysicsV2(
        states_all=states_all,
        steps=steps,
        step_to_idx=step_to_idx,
        duplicate_steps=dup_steps,
        integrity=integrity,
        origin_k=origin_k,
        origin_reached=origin_reached,
        stop_markers=stop_markers,
        first_stop_marker_step=first_stop_marker_step,
        residual_steps_after_stop=residual_steps_after_stop,
        hold_k=hold_k,
        hold_120_end_k=hold_120_end_k,
        post_deadline_walk_stop_k=post_deadline_walk_stop_k,
        events=events,
        states_sha256=states_sha,
        states_phys_sha256=phys_sha,
        hold_ticks=hold_ticks,
    )


def _extract_exact_step_window(
    phys: AnonymousPhysicsV2, start_step: int, end_step_exclusive: int
) -> tuple[np.ndarray | None, str]:
    """Return exact contiguous rows for every integer step in [start_step, end_step_exclusive).

    Rejects missing gaps, duplicate steps, out-of-order steps, pre-origin start, or truncation.
    NEVER substitutes the last available rows.
    """
    if not phys.origin_reached:
        return None, "no_origin"
    if start_step < phys.origin_k or end_step_exclusive <= start_step:
        return None, "invalid_range"
    if not phys.integrity.all_integer_steps:
        return None, "non_integer_steps"

    idxs: list[int] = []
    prev_idx = -1
    for s in range(start_step, end_step_exclusive):
        if s in phys.duplicate_steps:
            return None, "duplicate_step"
        idx = phys.step_to_idx.get(s)
        if idx is None:
            if phys.integrity.last_step is None or s > phys.integrity.last_step:
                return None, "truncated"
            return None, "missing_frame_gap"
        if idx <= prev_idx:
            return None, "out_of_order_step"
        idxs.append(idx)
        prev_idx = idx
    return phys.states_all[idxs], "ok"


def _rows_in_step_range(
    phys: AnonymousPhysicsV2, start_step: int, end_step_exclusive: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return rows and integer steps with start_step <= step < end_step_exclusive in recorded order."""
    mask = (phys.steps >= start_step) & (phys.steps < end_step_exclusive)
    return phys.states_all[mask], phys.steps[mask]


def _frame_qual_mask(
    rows: np.ndarray, slot_xy: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    sup_b = (rows[:, 61].astype(np.int64) & 4) != 0
    pad_zero = rows[:, 59] == 0
    xy_mm = np.linalg.norm(rows[:, 49:51] - slot_xy, axis=1) * 1000.0
    spd = np.linalg.norm(rows[:, 56:59], axis=1)
    qual = sup_b & pad_zero & (xy_mm <= XY_TOL_MM) & (spd < OBJ_SPD_TOL_MS)
    return qual, xy_mm, spd


def _first_consec_step_run(
    steps: np.ndarray, mask: np.ndarray, run_len: int, min_start_step: int
) -> int | None:
    """Return the END physical step (inclusive) of the first contiguous 1-step run of >= run_len True frames."""
    if len(steps) < run_len:
        return None
    consec = 0
    prev_s: int | None = None
    for s, ok in zip(steps.tolist(), mask.tolist(), strict=True):
        if s < min_start_step:
            consec = 0
            prev_s = s
            continue
        if ok:
            if prev_s is not None and s == prev_s + 1 and consec > 0:
                consec += 1
            else:
                consec = 1
            if consec >= run_len:
                return s
        else:
            consec = 0
        prev_s = s
    return None


def _path_len(xy: np.ndarray) -> float:
    if len(xy) <= 1:
        return 0.0
    return float(np.sum(np.linalg.norm(np.diff(xy, axis=0), axis=1)))


def _min_table_clearance_m(base_xy: np.ndarray, layout: str) -> float:
    if len(base_xy) == 0:
        return math.nan
    if layout == "l_station_90deg":
        d_a = np.where(
            (base_xy[:, 1] >= -0.38) & (base_xy[:, 1] <= 0.24), 0.390 - base_xy[:, 0], 1.0
        )
        d_b = np.where(
            (base_xy[:, 0] >= -0.46) & (base_xy[:, 0] <= 0.16), 0.640 - base_xy[:, 1], 1.0
        )
        return float(np.min(np.minimum(d_a, d_b)))
    return float(np.min(0.390 - base_xy[:, 0]))


def _compute_hold_window_stats(
    phys: AnonymousPhysicsV2, hold_k: int, end_step_exclusive: int, safety_ok_win: bool
) -> dict[str, Any]:
    rows, status = _extract_exact_step_window(phys, hold_k, end_step_exclusive)
    if rows is None:
        return {
            "status": f"NA:{status}",
            "stable": None,
            "n_steps": 0,
            "all_table_b_sup": None,
            "all_pad_zero": None,
            "all_four_feet": None,
            "obj_drift_3d_max_mm": None,
            "obj_drift_xy_max_mm": None,
            "obj_drift_z_max_mm": None,
            "obj_spd_max_ms": None,
            "ee_drift_3d_max_mm": None,
            "base_drift_3d_max_mm": None,
            "base_spd_max_ms": None,
            "actual_arm_q_max_drift_rad": None,
            "actual_arm_dq_max_abs_rads": None,
            "actual_arm_dq_max_l2_rads": None,
            "max_tilt_deg": None,
        }
    all_sup = bool(np.all((rows[:, 61].astype(np.int64) & 4) != 0))
    all_pad0 = bool(np.all(rows[:, 59] == 0))
    all_feet = bool(np.all(rows[:, 4] == 15))
    obj_d = rows[:, 49:52] - rows[0, 49:52]
    obj_3d = float(np.max(np.linalg.norm(obj_d, axis=1)) * 1000.0)
    obj_xy = float(np.max(np.linalg.norm(obj_d[:, :2], axis=1)) * 1000.0)
    obj_z = float(np.max(np.abs(obj_d[:, 2])) * 1000.0)
    obj_spd = float(np.max(np.linalg.norm(rows[:, 56:59], axis=1)))
    ee_3d = float(np.max(np.linalg.norm(rows[:, 15:18] - rows[0, 15:18], axis=1)) * 1000.0)
    base_3d = float(np.max(np.linalg.norm(rows[:, 8:11] - rows[0, 8:11], axis=1)) * 1000.0)
    base_spd = (
        float(np.max(np.linalg.norm(np.diff(rows[:, 8:10], axis=0), axis=1) / 0.002))
        if len(rows) > 1
        else 0.0
    )
    latch_q = rows[0, 27:33]
    arm_q_drift = float(np.max(np.abs(rows[:, 27:33] - latch_q)))
    arm_dq_abs = float(np.max(np.abs(rows[:, 33:39])))
    arm_dq_l2 = float(np.max(np.linalg.norm(rows[:, 33:39], axis=1)))
    max_tilt = float(np.max(rows[:, 62]))
    stable = bool(all_sup and all_pad0 and all_feet and safety_ok_win)
    return {
        "status": "PASS" if stable else "FAIL",
        "stable": stable,
        "n_steps": int(len(rows)),
        "all_table_b_sup": all_sup,
        "all_pad_zero": all_pad0,
        "all_four_feet": all_feet,
        "obj_drift_3d_max_mm": obj_3d,
        "obj_drift_xy_max_mm": obj_xy,
        "obj_drift_z_max_mm": obj_z,
        "obj_spd_max_ms": obj_spd,
        "ee_drift_3d_max_mm": ee_3d,
        "base_drift_3d_max_mm": base_3d,
        "base_spd_max_ms": base_spd,
        "actual_arm_q_max_drift_rad": arm_q_drift,
        "actual_arm_dq_max_abs_rads": arm_dq_abs,
        "actual_arm_dq_max_l2_rads": arm_dq_l2,
        "max_tilt_deg": max_tilt,
    }


def score_r35a_episode_v2(
    phys: AnonymousPhysicsV2,
    *,
    target_slot_xy: list[float] | np.ndarray,
    layout: str,
    report: dict[str, Any],
    fork_tick: int | None = None,
    branch: str = "orig_B1",
    score_deadline_steps: int = STRICT_DEADLINE_REL_STEPS,
) -> dict[str, Any]:
    """Step-indexed independent physical scorer v2 (never mutates/overwrites G0 scoring35a.py)."""
    slot = np.asarray(target_slot_xy, dtype=np.float64)
    origin_k = phys.origin_k
    deadline_k = origin_k + score_deadline_steps
    tail_end_k = origin_k + EXTENDED_OBS_REL_STEPS
    fork_k = None if fork_tick is None else int(origin_k + 5 * fork_tick)

    if not phys.origin_reached or phys.integrity.total_rows == 0:
        return {
            "origin_step": origin_k,
            "origin_reached": False,
            "step_contiguous": phys.integrity.contiguous,
            "missing_gap_count": phys.integrity.missing_gap_count,
            "duplicate_step_count": phys.integrity.duplicate_step_count,
            "out_of_order_count": phys.integrity.out_of_order_count,
            "residual_steps_after_stop": phys.residual_steps_after_stop,
            "safety_stop": bool(phys.stop_markers or report.get("safety_stop_seen", False)),
            "safety_ok_before_42": False,
            "safety_ok_tail_42_44": False,
            "safety_ok_full": False,
            "at42_window_status": "NA:no_origin",
            "at42": False,
            "at44_window_status": "NA:no_origin",
            "at44": None,
            "claimed_success": bool(report.get("claimed_success", False)),
            "claim_tick": int(report.get("done_tick", -1)),
            "claim_window_status": "NA:no_origin",
            "verified_claim42": False,
            "false_claim": bool(report.get("claimed_success", False)),
            "late_claim": False,
            "terminal_reason": "pre_origin_stop",
            "evidence_sha256": phys.states_phys_sha256,
        }

    post_rows, post_steps = _rows_in_step_range(phys, origin_k, 10**12)
    post42_rows, post42_steps = _rows_in_step_range(phys, origin_k, deadline_k)
    tail_rows, tail_steps = _rows_in_step_range(phys, deadline_k, tail_end_k)

    # Physical violation step detection across all post-origin steps
    def _viol_mask(rows: np.ndarray) -> np.ndarray:
        if len(rows) == 0:
            return np.zeros(0, dtype=bool)
        return (
            (rows[:, 5] > 0.5)
            | (rows[:, 6] > 0.5)
            | (rows[:, 62] > 28.0)
            | (rows[:, 10] <= 0.16)
            | (rows[:, 10] >= 0.50)
            | (rows[:, 63] > 100.0)
        )

    v_all = _viol_mask(post_rows)
    first_phys_viol_step = int(post_steps[np.where(v_all)[0][0]]) if np.any(v_all) else None

    cand_fail_steps = [
        s for s in (phys.first_stop_marker_step, first_phys_viol_step) if s is not None
    ]
    first_safety_failure_step = min(cand_fail_steps) if cand_fail_steps else None

    unplaced_end_stop = any(k is None for k, _ in phys.stop_markers)
    report_stop_seen = bool(report.get("safety_stop_seen", False))
    safety_stop = bool(phys.stop_markers) or report_stop_seen

    v_42 = _viol_mask(post42_rows)
    v_tail = _viol_mask(tail_rows)

    stop_before_42 = bool(
        (phys.first_stop_marker_step is not None and phys.first_stop_marker_step < deadline_k)
        or (
            (unplaced_end_stop or report_stop_seen)
            and phys.first_stop_marker_step is None
            and (phys.integrity.last_step is None or phys.integrity.last_step < deadline_k)
        )
    )
    stop_in_tail = bool(
        (
            phys.first_stop_marker_step is not None
            and deadline_k <= phys.first_stop_marker_step < tail_end_k
        )
        or (
            (unplaced_end_stop or report_stop_seen)
            and phys.first_stop_marker_step is None
            and phys.integrity.last_step is not None
            and deadline_k <= phys.integrity.last_step < tail_end_k
        )
    )

    safety_ok_before_42 = bool((not stop_before_42) and (not np.any(v_42)))
    safety_ok_tail_42_44 = bool((not stop_in_tail) and (not np.any(v_tail)))
    safety_ok_full = bool((not safety_stop) and (not np.any(v_all)))

    # Global ever_held & ever_lifted strictly before 42.0 s (step < deadline_k)
    ever_held_42 = bool(len(post42_rows) > 0 and np.any(post42_rows[:, 59] == 3))
    ever_lifted_42 = bool(
        len(post42_rows) > 0 and float(np.max(post42_rows[:, 51])) >= LIFT_Z_MIN_M
    )

    # Exact step-indexed 42.0 s final window: [origin + 20900, origin + 21000)
    w42_rows, w42_status = _extract_exact_step_window(phys, deadline_k - QUAL_WIN_LEN, deadline_k)
    missing_window_42 = w42_rows is None
    if w42_rows is None:
        at42_window_status = f"NA:{w42_status}"
        at42_phys_window = False
        streak42 = 0
        last_xy = (
            float(np.linalg.norm(post_rows[-1, 49:51] - slot) * 1000.0)
            if len(post_rows) > 0
            else math.nan
        )
        end42_xy_mm = last_xy
        end42_sup = int(round(post_rows[-1, 61])) if len(post_rows) > 0 else -1
        end42_pad = int(round(post_rows[-1, 59])) if len(post_rows) > 0 else -1
        end42_spd = float(np.linalg.norm(post_rows[-1, 56:59])) if len(post_rows) > 0 else math.nan
    else:
        q42, xy42, spd42 = _frame_qual_mask(w42_rows, slot)
        at42_phys_window = bool(len(q42) == QUAL_WIN_LEN and np.all(q42))
        at42_window_status = "PASS" if at42_phys_window else "FAIL"
        streak42 = 0
        for v in q42[::-1]:
            if v:
                streak42 += 1
            else:
                break
        end42_xy_mm = float(xy42[-1])
        end42_sup = int(round(w42_rows[-1, 61]))
        end42_pad = int(round(w42_rows[-1, 59]))
        end42_spd = float(spd42[-1])

    at42 = bool(ever_held_42 and ever_lifted_42 and at42_phys_window and safety_ok_before_42)

    # Exact step-indexed 44.0 s tail window: [origin + 21900, origin + 22000)
    w44_rows, w44_status = _extract_exact_step_window(phys, tail_end_k - QUAL_WIN_LEN, tail_end_k)
    if w44_rows is None:
        at44_window_status = f"NA:{w44_status}"
        at44: bool | None = None
    else:
        q44, _, _ = _frame_qual_mask(w44_rows, slot)
        at44 = bool(ever_held_42 and ever_lifted_42 and np.all(q44) and safety_ok_full)
        at44_window_status = "PASS" if at44 else "FAIL"

    # Exact step-indexed claim window: [origin + 5*t - 100, origin + 5*t)
    claimed = bool(report.get("claimed_success", False))
    aborted = bool(report.get("aborted", False))
    claim_tick = int(report.get("done_tick", -1)) if claimed else -1
    on_time_claim = bool(claimed and 0 <= claim_tick <= STRICT_DEADLINE_TICKS)
    claim_window_status = "NOT_CLAIMED"
    claim_verified_at_claim = False
    if claimed:
        if claim_tick < 0:
            claim_window_status = "NA:negative_claim_tick"
        else:
            c_end_k = origin_k + 5 * claim_tick
            wc_rows, wc_status = _extract_exact_step_window(phys, c_end_k - QUAL_WIN_LEN, c_end_k)
            if wc_rows is None:
                claim_window_status = f"NA:{wc_status}"
                claim_verified_at_claim = False
            else:
                qc, _, _ = _frame_qual_mask(wc_rows, slot)
                safety_at_c = safety_ok_before_42 if on_time_claim else safety_ok_full
                claim_verified_at_claim = bool(
                    ever_held_42 and ever_lifted_42 and np.all(qc) and safety_at_c
                )
                claim_window_status = "PASS" if claim_verified_at_claim else "FAIL"

    verified_claim42 = bool(on_time_claim and at42 and claim_verified_at_claim)
    false_claim = bool(claimed and not claim_verified_at_claim)
    late_claim = bool(claimed and claim_tick > STRICT_DEADLINE_TICKS and claim_verified_at_claim)
    unreported_delivery = bool(at42 and not verified_claim42)

    # Tick-4200 and post-deadline active command audit
    t4200_active = [
        e
        for e in phys.events
        if e["tick"] == STRICT_DEADLINE_TICKS and e["event"] in ACTIVE_TASK_EVENTS
    ]
    gt4200_active = [
        e
        for e in phys.events
        if e["tick"] > STRICT_DEADLINE_TICKS and e["event"] in ACTIVE_TASK_EVENTS
    ]
    blocked_cmds = [e for e in phys.events if e["event"] == "post_deadline_blocked"]
    post_deadline_applied_steps: list[int] = [e["step"] for e in t4200_active + gt4200_active]
    if phys.post_deadline_walk_stop_k is not None:
        post_deadline_applied_steps.append(phys.post_deadline_walk_stop_k)
    first_post_deadline_applied_step = (
        min(post_deadline_applied_steps) if post_deadline_applied_steps else None
    )

    # Active recovery ordered milestone chain (close_cmd -> first_dual_pad -> lift_580 -> reopen_cmd -> pad_detach -> qual_window)
    close_cmd_k: int | None = None
    first_dual_pad_k: int | None = None
    lift_580_k: int | None = None
    regrasp_max_held_z = math.nan
    reopen_cmd_k: int | None = None
    pad_detach_k: int | None = None
    unintended_slip_k: int | None = None
    first_qual_win_end_k: int | None = None
    retract_done_k: int | None = None
    whole_body_settled_k: int | None = None

    post_qual_all, _, post_spd_all = _frame_qual_mask(post_rows, slot)
    loco_mask = (post_rows[:, 7].astype(np.int64) & 8) != 0

    if fork_k is not None and fork_tick is not None:
        # 1. Close grasp command at or after fork_tick
        close_ev = [
            e
            for e in phys.events
            if e["event"] == "grip" and e["tick"] >= fork_tick and e["grip"] < 0.015
        ]
        if close_ev:
            close_cmd_k = int(close_ev[0]["step"])

        # 2. First dual-pad contact at or after fork_k
        pf_mask = post_steps >= fork_k
        pf_rows = post_rows[pf_mask]
        pf_steps = post_steps[pf_mask]
        dual_idx = np.where(pf_rows[:, 59] == 3)[0]
        if len(dual_idx) > 0:
            first_dual_pad_k = int(pf_steps[dual_idx[0]])

            # 3. Dual-pad lift >= 0.580 m before 42 s
            held_mask = (
                (post_steps >= first_dual_pad_k)
                & (post_steps < deadline_k)
                & (post_rows[:, 59] == 3)
            )
            if np.any(held_mask):
                held_rows = post_rows[held_mask]
                held_steps = post_steps[held_mask]
                regrasp_max_held_z = float(np.max(held_rows[:, 51]))
                lifted_idx = np.where(held_rows[:, 51] >= LIFT_Z_MIN_M)[0]
                if len(lifted_idx) > 0:
                    lift_580_k = int(held_steps[lifted_idx[0]])

            # 4. Explicit gripper reopen command after dual-pad contact / lift
            min_open_k = lift_580_k if lift_580_k is not None else first_dual_pad_k
            open_ev = [
                e
                for e in phys.events
                if e["event"] == "grip" and e["step"] > min_open_k and e["grip"] >= 0.025
            ]
            if open_ev:
                reopen_cmd_k = int(open_ev[0]["step"])

            # Check accidental slip (pad == 0 >= 20 steps after dual-pad contact, BEFORE reopen_cmd!)
            slip_hi = reopen_cmd_k if reopen_cmd_k is not None else 10**12
            slip_mask = (
                (post_steps >= first_dual_pad_k + 20)
                & (post_steps < slip_hi)
                & (post_rows[:, 59] == 0)
            )
            if np.any(slip_mask):
                unintended_slip_k = int(post_steps[np.where(slip_mask)[0][0]])

            # 5. Intentional pad detachment strictly after reopen_cmd_k
            if reopen_cmd_k is not None:
                det_mask = (post_steps >= reopen_cmd_k) & (post_rows[:, 59] == 0)
                if np.any(det_mask):
                    pad_detach_k = int(post_steps[np.where(det_mask)[0][0]])

                    # 6. First continuous 100-step qualified placement window after pad_detach_k
                    first_qual_win_end_k = _first_consec_step_run(
                        post_steps, post_qual_all, QUAL_WIN_LEN, pad_detach_k
                    )
                    # 7. Independent retract check
                    ee_obj = np.linalg.norm(post_rows[:, 15:18] - post_rows[:, 49:52], axis=1)
                    ret_mask = (
                        (post_rows[:, 17] >= RETRACT_EE_Z_MIN_M)
                        & (ee_obj >= RETRACT_EE_OBJ_MIN_M)
                        & (post_rows[:, 59] == 0)
                    )
                    retract_done_k = _first_consec_step_run(
                        post_steps, ret_mask, RETRACT_CONSEC_STEPS, pad_detach_k
                    )
                    # 8. Independent whole-body settle check
                    base_dxy = (
                        np.linalg.norm(np.diff(post_rows[:, 8:10], axis=0), axis=1) / 0.002
                        if len(post_rows) > 1
                        else np.zeros(0)
                    )
                    base_spd = (
                        np.concatenate([[0.0], base_dxy]) if len(post_rows) > 0 else np.zeros(0)
                    )
                    arm_dq = np.linalg.norm(post_rows[:, 33:39], axis=1)
                    wb_mask = (
                        (post_rows[:, 4] == 15)
                        & (base_spd < SETTLE_BASE_SPD_MAX_MS)
                        & (arm_dq < SETTLE_ARM_DQ_MAX_RADS)
                        & (post_spd_all < OBJ_SPD_TOL_MS)
                        & (~loco_mask)
                    )
                    whole_body_settled_k = _first_consec_step_run(
                        post_steps, wb_mask, SETTLE_CONSEC_STEPS, pad_detach_k
                    )
    else:
        held_idx = np.where(post42_rows[:, 59] == 3)[0]
        min_s = int(post42_steps[held_idx[-1]]) + 1 if len(held_idx) > 0 else origin_k
        first_qual_win_end_k = _first_consec_step_run(
            post_steps, post_qual_all, QUAL_WIN_LEN, min_s
        )

    active_recovery_chain_complete_42 = bool(
        at42
        and close_cmd_k is not None
        and first_dual_pad_k is not None
        and lift_580_k is not None
        and reopen_cmd_k is not None
        and pad_detach_k is not None
        and first_qual_win_end_k is not None
        and close_cmd_k <= first_dual_pad_k <= lift_580_k < reopen_cmd_k <= pad_detach_k
        and first_qual_win_end_k < deadline_k
        and unintended_slip_k is None
    )

    # Rigorous HOLD audit (Table-B supported non-carrying HOLD; NEVER B suspended-carry!)
    hold_120_stats = None
    hold_42_stats = None
    hold_44_stats = None
    if phys.hold_k is not None:
        hold_120_stats = _compute_hold_window_stats(
            phys, phys.hold_k, phys.hold_k + 120, safety_ok_before_42
        )
        hold_42_stats = _compute_hold_window_stats(
            phys, phys.hold_k, deadline_k, safety_ok_before_42
        )
        hold_44_stats = _compute_hold_window_stats(phys, phys.hold_k, tail_end_k, safety_ok_full)

    # Path lengths (unrounded float64!)
    task_path_m = _path_len(post42_rows[:, 8:10])
    if fork_k is not None:
        pf42_rows, _ = _rows_in_step_range(phys, fork_k, deadline_k)
        post_fork_path_m = _path_len(pf42_rows[:, 8:10])
    else:
        post_fork_path_m = 0.0
    tail_path_rows, _ = _rows_in_step_range(phys, deadline_k - 1, tail_end_k)
    tail_42_44_path_m = _path_len(tail_path_rows[:, 8:10]) if len(tail_path_rows) > 1 else 0.0
    min_clear_m = _min_table_clearance_m(post_rows[:, 8:10], layout)

    post_fork_walk_cmds = (
        sum(1 for e in phys.events if e["event"] == "walk" and e["tick"] >= fork_tick)
        if fork_tick is not None
        else 0
    )

    # Terminal classification
    if safety_stop:
        terminal_reason = f"safety_stop:{';'.join(t for _, t in phys.stop_markers) or 'plant_stop'}"
    elif not safety_ok_full:
        terminal_reason = "indep_phys_violation"
    elif false_claim:
        terminal_reason = "false_claim"
    elif aborted and phys.hold_k is not None:
        if missing_window_42:
            terminal_reason = "hold_truncated_120"
        elif (
            hold_42_stats is not None
            and hold_42_stats["stable"]
            and (hold_44_stats is None or hold_44_stats["stable"] in (True, None))
        ):
            terminal_reason = "hold_extended_stable"
        else:
            terminal_reason = "hold_extended_unstable"
    elif missing_window_42:
        terminal_reason = "missing_window_42"
    elif verified_claim42:
        terminal_reason = "verified_delivery_42"
    elif at42 and late_claim:
        terminal_reason = "late_claim_after_42"
    elif at42:
        terminal_reason = "physical_only_unclaimed_42"
    else:
        terminal_reason = "timeout_42"

    def _dt_s(a: int | None, b: int | None) -> float | None:
        if a is None or b is None:
            return None
        return (b - a) * 0.002

    return {
        "origin_step": origin_k,
        "origin_reached": True,
        "first_recorded_step": phys.integrity.first_step,
        "last_recorded_step": phys.integrity.last_step,
        "step_contiguous": phys.integrity.contiguous,
        "missing_gap_count": phys.integrity.missing_gap_count,
        "duplicate_step_count": phys.integrity.duplicate_step_count,
        "out_of_order_count": phys.integrity.out_of_order_count,
        "first_stop_marker_step": phys.first_stop_marker_step,
        "first_phys_viol_step": first_phys_viol_step,
        "first_safety_failure_step": first_safety_failure_step,
        "residual_steps_after_stop": phys.residual_steps_after_stop,
        "safety_stop": safety_stop,
        "safety_ok_before_42": safety_ok_before_42,
        "safety_ok_tail_42_44": safety_ok_tail_42_44,
        "safety_ok_full": safety_ok_full,
        "ever_held_42": ever_held_42,
        "ever_lifted_42": ever_lifted_42,
        "missing_window_42": missing_window_42,
        "at42_window_status": at42_window_status,
        "at42": at42,
        "streak42": streak42,
        "at44_window_status": at44_window_status,
        "at44": at44,
        "end42_xy_err_mm": end42_xy_mm,
        "end42_sup": end42_sup,
        "end42_pad": end42_pad,
        "end42_obj_spd": end42_spd,
        "claimed_success": claimed,
        "aborted": aborted,
        "claim_tick": claim_tick,
        "on_time_claim": on_time_claim,
        "claim_window_status": claim_window_status,
        "claim_verified_at_claim": claim_verified_at_claim,
        "verified_claim42": verified_claim42,
        "false_claim": false_claim,
        "late_claim": late_claim,
        "unreported_delivery": unreported_delivery,
        "tick4200_active_cmds": len(t4200_active),
        "first_tick4200_active_event": t4200_active[0]["event"] if t4200_active else "",
        "post4200_active_cmds": len(gt4200_active),
        "first_post4200_active_tick": gt4200_active[0]["tick"] if gt4200_active else None,
        "post_deadline_blocked_cmds": len(blocked_cmds),
        "post_deadline_walk_stop_k": phys.post_deadline_walk_stop_k,
        "first_post_deadline_applied_step": first_post_deadline_applied_step,
        "close_cmd_k": close_cmd_k,
        "first_dual_pad_k": first_dual_pad_k,
        "lift_580_k": lift_580_k,
        "regrasp_dual_pad_lift_580": lift_580_k is not None,
        "regrasp_max_held_z": None if math.isnan(regrasp_max_held_z) else regrasp_max_held_z,
        "reopen_cmd_k": reopen_cmd_k,
        "pad_detach_k": pad_detach_k,
        "unintended_slip_k": unintended_slip_k,
        "first_qual_win_end_k": first_qual_win_end_k,
        "retract_done_k": retract_done_k,
        "whole_body_settled_k": whole_body_settled_k,
        "active_recovery_chain_complete_42": active_recovery_chain_complete_42,
        "dt_fork_to_close_cmd_s": _dt_s(fork_k, close_cmd_k),
        "dt_fork_to_first_dual_pad_s": _dt_s(fork_k, first_dual_pad_k),
        "dt_close_cmd_to_dual_pad_s": _dt_s(close_cmd_k, first_dual_pad_k),
        "dt_fork_to_lift_580_s": _dt_s(fork_k, lift_580_k),
        "dt_fork_to_reopen_cmd_s": _dt_s(fork_k, reopen_cmd_k),
        "dt_fork_to_pad_detach_s": _dt_s(fork_k, pad_detach_k),
        "dt_fork_to_first_qual_win_s": _dt_s(fork_k, first_qual_win_end_k),
        "dt_fork_to_retract_s": _dt_s(fork_k, retract_done_k),
        "dt_fork_to_settle_s": _dt_s(fork_k, whole_body_settled_k),
        "post_fork_walk_cmds": post_fork_walk_cmds,
        "hold_k": phys.hold_k,
        "hold_120_end_k": phys.hold_120_end_k,
        "hold_context": "table_b_supported_non_carrying_not_b_suspended_hold"
        if phys.hold_k is not None
        else "",
        "hold_ticks": phys.hold_ticks,
        "hold_120": hold_120_stats,
        "hold_42": hold_42_stats,
        "hold_44": hold_44_stats,
        "task_path_m": task_path_m,
        "post_fork_path_m": post_fork_path_m,
        "tail_42_44_path_m": tail_42_44_path_m,
        "min_table_clearance_m": min_clear_m,
        "terminal_reason": terminal_reason,
        "evidence_sha256": phys.states_phys_sha256,
        "states_sha256": phys.states_sha256,
    }
