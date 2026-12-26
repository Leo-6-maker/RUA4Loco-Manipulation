"""Causal Step-Indexed Anonymous-First 2 ms Physical Scoring Engine v3 for SYS0-R35-A.

Strictly preserves G0-locked `scoring35a.py` and A1 `scoring35a_v2.py` untouched.

Hardening over v2 (closing all 4 CPU counterexamples in `reports/audit_r35/FOLLOWUP_PROBES.md`):
  1. Full-trajectory step integrity (`integrity_ok`): every step from `origin_k` through end must be
     finite, exact integer, unique, strictly contiguous (`diff == 1`), with finite physical cols 0..62.
     Even a gap outside `[20900, 21000)` invalidates `integrity_ok`, `at42`, and `full_acceptance_42`,
     while raw `phys_at_42` is still reported separately.
  2. Same-frame simultaneous suspended lift witness: a single frame must simultaneously satisfy
     `pad == 3` AND `obj_support == 0` AND `obj_z >= 0.580 m`.
     - For `at42`: lift witness must occur strictly BEFORE `origin + 20900`.
     - For `claim_verified_at_claim` at claim tick `t`: lift witness must occur strictly BEFORE
       `origin + 5 * t - 100`, with safety OK up to `origin + 5 * t` (NEVER uses post-claim evidence!).
  3. Strict active-recovery causal chain (`ARM` / `BASE` / `orig_B1` when `fork_tick` is provided):
       close_cmd (tick >= fork_tick, grip < 0.015)
         <= first_dual_pad (pad == 3)
         <= suspended_lift_580 (SAME FRAME: pad == 3 & sup == 0 & obj_z >= 0.580)
         <  reopen_cmd (grip >= 0.025)
         <= pad_detach (pad == 0)
         <  first_qual_win_end (100 consecutive qualified frames < deadline_k)
     with ZERO `unintended_slip_k` before `reopen_cmd`. Accidental slip that falls into the slot may
     set `phys_at_42 = True` but NEVER `active_recovery_chain_complete_42`, `verified_claim42`, or
     `full_acceptance_42`. `HOLD` branches do not require an active recovery chain.
  4. Separate `ee_dz_world_min_mm / max_mm / final_mm` (signed world Z change) alongside `ee_drift_3d_max_mm`
     in HOLD audit statistics.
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
QUAL_WIN_LEN = 100
XY_TOL_MM = 15.0
OBJ_SPD_TOL_MS = 0.015
LIFT_Z_MIN_M = 0.580

RETRACT_EE_Z_MIN_M = 0.600
RETRACT_EE_OBJ_MIN_M = 0.085
RETRACT_CONSEC_STEPS = 50
SETTLE_BASE_SPD_MAX_MS = 0.015
SETTLE_ARM_DQ_MAX_RADS = 0.100
SETTLE_CONSEC_STEPS = 100

ACTIVE_TASK_EVENTS = frozenset({"submit", "walk", "grip"})
ACTIVE_RECOVERY_BRANCHES = frozenset({"ARM", "BASE", "orig_B1"})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class StepIntegrityV3:
    total_rows: int
    first_step: int | None
    last_step: int | None
    all_integer_steps: bool
    all_finite_phys: bool
    missing_gap_count: int
    first_gap: tuple[int, int] | None
    duplicate_step_count: int
    first_duplicate_step: int | None
    out_of_order_count: int
    first_out_of_order: tuple[int, int] | None
    contiguous: bool


@dataclass(frozen=True)
class HoldTicksAuditV3:
    ticks_present: bool
    hold_tick_count: int
    latch_q_from_states: tuple[float, ...] | None
    target_q_max_abs_err: float | None
    target_q_per_joint_max_err: tuple[float, ...] | None
    target_dq_max_abs_err: float | None
    target_q_exact_zero: bool | None
    target_dq_exact_zero: bool | None


@dataclass(frozen=True)
class AnonymousPhysicsV3:
    states_all: np.ndarray
    steps: np.ndarray
    step_to_idx: dict[int, int]
    duplicate_steps: frozenset[int]
    integrity: StepIntegrityV3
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
    hold_ticks: HoldTicksAuditV3


def _check_integrity(
    states_all: np.ndarray,
) -> tuple[np.ndarray, dict[int, int], frozenset[int], StepIntegrityV3]:
    n = int(len(states_all))
    if n == 0:
        return (
            np.zeros(0, dtype=np.int64),
            {},
            frozenset(),
            StepIntegrityV3(0, None, None, True, True, 0, None, 0, None, 0, None, True),
        )
    col0 = states_all[:, 0]
    all_finite_phys = bool(np.all(np.isfinite(states_all[:, :63])))
    all_int = bool(np.all(np.isfinite(col0)) and np.all(np.floor(col0) == col0))
    steps = np.rint(np.nan_to_num(col0, nan=-1.0)).astype(np.int64)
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

    contiguous = bool(
        all_int and all_finite_phys and len(gap_idx) == 0 and len(ooo_idx) == 0 and len(dups) == 0
    )
    integ = StepIntegrityV3(
        total_rows=n,
        first_step=int(steps[0]),
        last_step=int(steps[-1]),
        all_integer_steps=all_int,
        all_finite_phys=all_finite_phys,
        missing_gap_count=int(len(gap_idx)),
        first_gap=first_gap,
        duplicate_step_count=int(len(dups)),
        first_duplicate_step=first_dup,
        out_of_order_count=int(len(ooo_idx)),
        first_out_of_order=first_ooo,
        contiguous=contiguous,
    )
    return steps, seen, frozenset(dups), integ


def extract_anonymous_physics_v3(run_dir: Path) -> AnonymousPhysicsV3:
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

    steps, step_to_idx, dup_steps, integrity = _check_integrity(states_all)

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

    hold_ticks = HoldTicksAuditV3(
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
                hold_ticks = HoldTicksAuditV3(
                    ticks_present=True,
                    hold_tick_count=int(len(hold_t)),
                    latch_q_from_states=tuple(float(v) for v in latch_q),
                    target_q_max_abs_err=max_q,
                    target_q_per_joint_max_err=tuple(float(v) for v in per_j_q),
                    target_dq_max_abs_err=max_dq,
                    target_q_exact_zero=(max_q == 0.0),
                    target_dq_exact_zero=(max_dq == 0.0),
                )

    return AnonymousPhysicsV3(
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
    phys: AnonymousPhysicsV3, start_step: int, end_step_exclusive: int
) -> tuple[np.ndarray | None, str]:
    if not phys.origin_reached:
        return None, "no_origin"
    if start_step < phys.origin_k or end_step_exclusive <= start_step:
        return None, "invalid_range"
    if not phys.integrity.all_integer_steps:
        return None, "non_integer_steps"
    if not phys.integrity.all_finite_phys:
        return None, "non_finite_values"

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
    phys: AnonymousPhysicsV3, start_step: int, end_step_exclusive: int
) -> tuple[np.ndarray, np.ndarray]:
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


def _suspended_lift_mask(rows: np.ndarray) -> np.ndarray:
    """Same-frame simultaneous witness: dual pad contact AND zero support AND z >= 0.580 m."""
    if len(rows) == 0:
        return np.zeros(0, dtype=bool)
    return (rows[:, 59] == 3) & (rows[:, 61] == 0) & (rows[:, 51] >= LIFT_Z_MIN_M)


def _first_consec_step_run(
    steps: np.ndarray, mask: np.ndarray, run_len: int, min_start_step: int
) -> int | None:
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
    phys: AnonymousPhysicsV3, hold_k: int, end_step_exclusive: int, safety_ok_win: bool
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
            "ee_dz_world_min_mm": None,
            "ee_dz_world_max_mm": None,
            "ee_dz_world_final_mm": None,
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
    ee_d = rows[:, 15:18] - rows[0, 15:18]
    ee_3d = float(np.max(np.linalg.norm(ee_d, axis=1)) * 1000.0)
    ee_dz = ee_d[:, 2] * 1000.0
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
        "ee_dz_world_min_mm": float(np.min(ee_dz)),
        "ee_dz_world_max_mm": float(np.max(ee_dz)),
        "ee_dz_world_final_mm": float(ee_dz[-1]),
        "base_drift_3d_max_mm": base_3d,
        "base_spd_max_ms": base_spd,
        "actual_arm_q_max_drift_rad": arm_q_drift,
        "actual_arm_dq_max_abs_rads": arm_dq_abs,
        "actual_arm_dq_max_l2_rads": arm_dq_l2,
        "max_tilt_deg": max_tilt,
    }


def score_r35a_episode_v3(
    phys: AnonymousPhysicsV3,
    *,
    target_slot_xy: list[float] | np.ndarray,
    layout: str,
    report: dict[str, Any],
    fork_tick: int | None = None,
    branch: str = "orig_B1",
    score_deadline_steps: int = STRICT_DEADLINE_REL_STEPS,
) -> dict[str, Any]:
    """Causal step-indexed independent scorer v3 (preserves v1/v2 untouched)."""
    slot = np.asarray(target_slot_xy, dtype=np.float64)
    origin_k = phys.origin_k
    deadline_k = origin_k + score_deadline_steps
    win42_start_k = deadline_k - QUAL_WIN_LEN
    tail_end_k = origin_k + EXTENDED_OBS_REL_STEPS
    fork_k = None if fork_tick is None else int(origin_k + 5 * fork_tick)

    if not phys.origin_reached or phys.integrity.total_rows == 0:
        return {
            "origin_step": origin_k,
            "origin_reached": False,
            "integrity_ok": False,
            "integrity_reason": "no_origin",
            "step_contiguous": phys.integrity.contiguous,
            "safety_stop": bool(phys.stop_markers or report.get("safety_stop_seen", False)),
            "safety_ok_before_42": False,
            "safety_ok_tail_42_44": False,
            "safety_ok_full": False,
            "phys_at_42": False,
            "at42_window_status": "NA:no_origin",
            "at42": False,
            "pre_claim_evidence_ok": False,
            "claim_window_status": "NA:no_origin",
            "verified_claim42": False,
            "full_acceptance_42": False,
            "false_claim": bool(report.get("claimed_success", False)),
            "late_claim": False,
            "terminal_reason": "pre_origin_stop",
            "evidence_sha256": phys.states_phys_sha256,
        }

    # Check full-trajectory integrity from origin_k onward (catches gaps even OUTSIDE scoring windows!)
    post_rows, post_steps = _rows_in_step_range(phys, origin_k, 10**12)
    post42_rows, post42_steps = _rows_in_step_range(phys, origin_k, deadline_k)
    tail_rows, _ = _rows_in_step_range(phys, deadline_k, tail_end_k)

    integrity_reasons: list[str] = []
    if not phys.integrity.all_integer_steps:
        integrity_reasons.append("non_integer_steps")
    if not phys.integrity.all_finite_phys:
        integrity_reasons.append("non_finite_phys")
    if phys.integrity.missing_gap_count > 0:
        integrity_reasons.append(f"missing_gap:{phys.integrity.first_gap}")
    if phys.integrity.duplicate_step_count > 0:
        integrity_reasons.append(f"duplicate_step:{phys.integrity.first_duplicate_step}")
    if phys.integrity.out_of_order_count > 0:
        integrity_reasons.append(f"out_of_order:{phys.integrity.first_out_of_order}")
    if phys.residual_steps_after_stop > 0:
        integrity_reasons.append(f"residual_after_stop:{phys.residual_steps_after_stop}")
    integrity_ok = len(integrity_reasons) == 0
    integrity_reason = "ok" if integrity_ok else ";".join(integrity_reasons)

    # Physical safety violation step detection
    def _viol_mask(rows: np.ndarray) -> np.ndarray:
        if len(rows) == 0:
            return np.zeros(0, dtype=bool)
        return (
            (~np.all(np.isfinite(rows[:, :63]), axis=1))
            | (rows[:, 5] > 0.5)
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

    def _safety_ok_until(end_excl_step: int) -> bool:
        if first_safety_failure_step is not None and first_safety_failure_step < end_excl_step:
            return False
        if (unplaced_end_stop or report_stop_seen) and phys.first_stop_marker_step is None:
            if phys.integrity.last_step is None or phys.integrity.last_step < end_excl_step:
                return False
        return True

    safety_ok_before_42 = _safety_ok_until(deadline_k)
    v_tail = _viol_mask(tail_rows)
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
    safety_ok_tail_42_44 = bool((not stop_in_tail) and (not np.any(v_tail)))
    safety_ok_full = bool((not safety_stop) and (not np.any(v_all)))

    # Same-frame simultaneous suspended lift witness steps (pad==3 & sup==0 & z>=0.580)
    lift_mask_all = _suspended_lift_mask(post_rows)
    lift_steps_all = post_steps[lift_mask_all]
    first_suspended_lift_k = int(lift_steps_all[0]) if len(lift_steps_all) > 0 else None
    lift_before_42_window = bool(
        first_suspended_lift_k is not None and first_suspended_lift_k < win42_start_k
    )

    # Exact 42 s final window [origin + 20900, origin + 21000)
    w42_rows, w42_status = _extract_exact_step_window(phys, win42_start_k, deadline_k)
    missing_window_42 = w42_rows is None
    if w42_rows is None:
        at42_window_status = f"NA:{w42_status}"
        phys_at_42 = False
        streak42 = 0
        end42_xy_mm = (
            float(np.linalg.norm(post_rows[-1, 49:51] - slot) * 1000.0)
            if len(post_rows) > 0
            else math.nan
        )
        end42_sup = int(round(post_rows[-1, 61])) if len(post_rows) > 0 else -1
        end42_pad = int(round(post_rows[-1, 59])) if len(post_rows) > 0 else -1
        end42_spd = float(np.linalg.norm(post_rows[-1, 56:59])) if len(post_rows) > 0 else math.nan
    else:
        q42, xy42, spd42 = _frame_qual_mask(w42_rows, slot)
        phys_at_42 = bool(len(q42) == QUAL_WIN_LEN and np.all(q42))
        at42_window_status = (
            "PASS"
            if (phys_at_42 and integrity_ok)
            else ("NA:integrity_failed" if not integrity_ok else "FAIL")
        )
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

    # Strict 42 s physical delivery requires full integrity + same-frame suspended lift BEFORE 42 s window + phys_at_42 + pre-42 safety!
    at42 = bool(integrity_ok and lift_before_42_window and phys_at_42 and safety_ok_before_42)

    # Exact 44 s tail window
    w44_rows, w44_status = _extract_exact_step_window(phys, tail_end_k - QUAL_WIN_LEN, tail_end_k)
    if w44_rows is None:
        at44_window_status = f"NA:{w44_status}"
        at44: bool | None = None
    else:
        q44, _, _ = _frame_qual_mask(w44_rows, slot)
        at44 = bool(integrity_ok and lift_before_42_window and np.all(q44) and safety_ok_full)
        at44_window_status = "PASS" if at44 else "FAIL"

    # Active recovery ordered causal chain (when fork_tick provided on active branch)
    active_recovery_required = bool(fork_k is not None and branch in ACTIVE_RECOVERY_BRANCHES)
    close_cmd_k: int | None = None
    first_dual_pad_k: int | None = None
    suspended_lift_580_k: int | None = None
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
        close_ev = [
            e
            for e in phys.events
            if e["event"] == "grip" and e["tick"] >= fork_tick and e["grip"] < 0.015
        ]
        if close_ev:
            close_cmd_k = int(close_ev[0]["step"])

        pf_start = close_cmd_k if close_cmd_k is not None else fork_k
        pf_mask = post_steps >= pf_start
        pf_rows = post_rows[pf_mask]
        pf_steps = post_steps[pf_mask]
        dual_idx = np.where(pf_rows[:, 59] == 3)[0]
        if len(dual_idx) > 0:
            first_dual_pad_k = int(pf_steps[dual_idx[0]])

            # Same-frame simultaneous suspended lift after first_dual_pad_k and before deadline_k
            held_mask = (
                (post_steps >= first_dual_pad_k)
                & (post_steps < deadline_k)
                & (post_rows[:, 59] == 3)
            )
            if np.any(held_mask):
                regrasp_max_held_z = float(np.max(post_rows[held_mask, 51]))

            susp_mask = (
                (post_steps >= first_dual_pad_k)
                & (post_steps < deadline_k)
                & _suspended_lift_mask(post_rows)
            )
            if np.any(susp_mask):
                suspended_lift_580_k = int(post_steps[np.where(susp_mask)[0][0]])

            # Active gripper open command strictly AFTER suspended_lift_580_k (or first_dual_pad_k)
            min_open_k = (
                suspended_lift_580_k if suspended_lift_580_k is not None else first_dual_pad_k
            )
            open_ev = [
                e
                for e in phys.events
                if e["event"] == "grip" and e["step"] > min_open_k and e["grip"] >= 0.025
            ]
            if open_ev:
                reopen_cmd_k = int(open_ev[0]["step"])

            # Detect accidental slip (pad == 0 >= 20 steps after dual-pad contact, BEFORE reopen_cmd!)
            slip_hi = reopen_cmd_k if reopen_cmd_k is not None else 10**12
            slip_mask = (
                (post_steps >= first_dual_pad_k + 20)
                & (post_steps < slip_hi)
                & (post_rows[:, 59] == 0)
            )
            if np.any(slip_mask):
                unintended_slip_k = int(post_steps[np.where(slip_mask)[0][0]])

            if reopen_cmd_k is not None:
                det_mask = (post_steps >= reopen_cmd_k) & (post_rows[:, 59] == 0)
                if np.any(det_mask):
                    pad_detach_k = int(post_steps[np.where(det_mask)[0][0]])
                    first_qual_win_end_k = _first_consec_step_run(
                        post_steps, post_qual_all, QUAL_WIN_LEN, pad_detach_k
                    )
                    ee_obj = np.linalg.norm(post_rows[:, 15:18] - post_rows[:, 49:52], axis=1)
                    ret_mask = (
                        (post_rows[:, 17] >= RETRACT_EE_Z_MIN_M)
                        & (ee_obj >= RETRACT_EE_OBJ_MIN_M)
                        & (post_rows[:, 59] == 0)
                    )
                    retract_done_k = _first_consec_step_run(
                        post_steps, ret_mask, RETRACT_CONSEC_STEPS, pad_detach_k
                    )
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
        min_s = (first_suspended_lift_k + 1) if first_suspended_lift_k is not None else origin_k
        first_qual_win_end_k = _first_consec_step_run(
            post_steps, post_qual_all, QUAL_WIN_LEN, min_s
        )
        ee_obj = np.linalg.norm(post_rows[:, 15:18] - post_rows[:, 49:52], axis=1)
        ret_mask = (
            (post_rows[:, 17] >= RETRACT_EE_Z_MIN_M)
            & (ee_obj >= RETRACT_EE_OBJ_MIN_M)
            & (post_rows[:, 59] == 0)
        )
        retract_done_k = _first_consec_step_run(post_steps, ret_mask, RETRACT_CONSEC_STEPS, min_s)
        base_dxy = (
            np.linalg.norm(np.diff(post_rows[:, 8:10], axis=0), axis=1) / 0.002
            if len(post_rows) > 1
            else np.zeros(0)
        )
        base_spd = np.concatenate([[0.0], base_dxy]) if len(post_rows) > 0 else np.zeros(0)
        arm_dq = np.linalg.norm(post_rows[:, 33:39], axis=1)
        wb_mask = (
            (post_rows[:, 4] == 15)
            & (base_spd < SETTLE_BASE_SPD_MAX_MS)
            & (arm_dq < SETTLE_ARM_DQ_MAX_RADS)
            & (post_spd_all < OBJ_SPD_TOL_MS)
            & (~loco_mask)
        )
        whole_body_settled_k = _first_consec_step_run(
            post_steps, wb_mask, SETTLE_CONSEC_STEPS, min_s
        )

    active_recovery_chain_complete_42 = bool(
        at42
        and close_cmd_k is not None
        and first_dual_pad_k is not None
        and suspended_lift_580_k is not None
        and reopen_cmd_k is not None
        and pad_detach_k is not None
        and first_qual_win_end_k is not None
        and close_cmd_k <= first_dual_pad_k <= suspended_lift_580_k < reopen_cmd_k <= pad_detach_k
        and first_qual_win_end_k < deadline_k
        and unintended_slip_k is None
    )

    # Strictly causal pre-claim evidence evaluation (NEVER uses evidence after 5*claim_tick!)
    claimed = bool(report.get("claimed_success", False))
    aborted = bool(report.get("aborted", False))
    claim_tick = int(report.get("done_tick", -1)) if claimed else -1
    on_time_claim = bool(claimed and 0 <= claim_tick <= STRICT_DEADLINE_TICKS)
    claim_window_status = "NOT_CLAIMED"
    pre_claim_evidence_ok = False
    lift_before_claim_window = False

    if claimed:
        if claim_tick < 0:
            claim_window_status = "NA:negative_claim_tick"
        else:
            c_end_k = origin_k + 5 * claim_tick
            c_start_k = c_end_k - QUAL_WIN_LEN
            wc_rows, wc_status = _extract_exact_step_window(phys, c_start_k, c_end_k)
            if wc_rows is None:
                claim_window_status = f"NA:{wc_status}"
            elif not integrity_ok:
                claim_window_status = "NA:integrity_failed"
            else:
                qc, _, _ = _frame_qual_mask(wc_rows, slot)
                lift_before_claim_window = bool(
                    first_suspended_lift_k is not None and first_suspended_lift_k < c_start_k
                )
                chain_before_claim = True
                if active_recovery_required:
                    chain_before_claim = bool(
                        active_recovery_chain_complete_42
                        and pad_detach_k is not None
                        and pad_detach_k <= c_start_k
                        and first_qual_win_end_k is not None
                        and first_qual_win_end_k < c_end_k
                    )
                pre_claim_evidence_ok = bool(
                    integrity_ok
                    and lift_before_claim_window
                    and np.all(qc)
                    and _safety_ok_until(c_end_k)
                    and chain_before_claim
                )
                claim_window_status = "PASS" if pre_claim_evidence_ok else "FAIL"

    full_acceptance_42 = bool(
        integrity_ok
        and at42
        and on_time_claim
        and pre_claim_evidence_ok
        and (active_recovery_chain_complete_42 if active_recovery_required else True)
    )
    verified_claim42 = full_acceptance_42
    false_claim = bool(claimed and not pre_claim_evidence_ok)
    late_claim = bool(claimed and claim_tick > STRICT_DEADLINE_TICKS and pre_claim_evidence_ok)

    # Tick-4200 and post-deadline command audit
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

    # HOLD window audit (with signed world Z!)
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

    task_path_m = _path_len(post42_rows[:, 8:10])
    if fork_k is not None:
        pf42_rows, _ = _rows_in_step_range(phys, fork_k, deadline_k)
        post_fork_path_m = _path_len(pf42_rows[:, 8:10])
    else:
        post_fork_path_m = 0.0
    tail_path_rows, _ = _rows_in_step_range(phys, deadline_k - 1, tail_end_k)
    tail_42_44_path_m = _path_len(tail_path_rows[:, 8:10]) if len(tail_path_rows) > 1 else 0.0
    min_clear_m = _min_table_clearance_m(post_rows[:, 8:10], layout)

    # Crisp causal terminal classification
    if safety_stop:
        terminal_reason = f"safety_stop:{';'.join(t for _, t in phys.stop_markers) or 'plant_stop'}"
    elif not safety_ok_full:
        terminal_reason = "indep_phys_violation"
    elif not integrity_ok:
        terminal_reason = f"integrity_failed:{integrity_reason}"
    elif active_recovery_required and unintended_slip_k is not None and phys_at_42:
        terminal_reason = "slip_unplanned_placement"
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
    elif full_acceptance_42:
        terminal_reason = "verified_delivery_42"
    elif at42 and late_claim:
        terminal_reason = "late_claim_after_42"
    elif at42 and active_recovery_required and not active_recovery_chain_complete_42:
        terminal_reason = "unplanned_or_incomplete_recovery_chain"
    elif at42:
        terminal_reason = "physical_only_unclaimed_42"
    else:
        terminal_reason = "timeout_42"

    return {
        "origin_step": origin_k,
        "origin_reached": True,
        "integrity_ok": integrity_ok,
        "integrity_reason": integrity_reason,
        "step_contiguous": phys.integrity.contiguous,
        "missing_gap_count": phys.integrity.missing_gap_count,
        "duplicate_step_count": phys.integrity.duplicate_step_count,
        "out_of_order_count": phys.integrity.out_of_order_count,
        "residual_steps_after_stop": phys.residual_steps_after_stop,
        "safety_stop": safety_stop,
        "safety_ok_before_42": safety_ok_before_42,
        "safety_ok_tail_42_44": safety_ok_tail_42_44,
        "safety_ok_full": safety_ok_full,
        "first_suspended_lift_k": first_suspended_lift_k,
        "lift_before_42_window": lift_before_42_window,
        "lift_before_claim_window": lift_before_claim_window,
        "phys_at_42": phys_at_42,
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
        "pre_claim_evidence_ok": pre_claim_evidence_ok,
        "verified_claim42": verified_claim42,
        "full_acceptance_42": full_acceptance_42,
        "false_claim": false_claim,
        "late_claim": late_claim,
        "active_recovery_required": active_recovery_required,
        "close_cmd_k": close_cmd_k,
        "first_dual_pad_k": first_dual_pad_k,
        "suspended_lift_580_k": suspended_lift_580_k,
        "regrasp_max_held_z": None if math.isnan(regrasp_max_held_z) else regrasp_max_held_z,
        "reopen_cmd_k": reopen_cmd_k,
        "pad_detach_k": pad_detach_k,
        "unintended_slip_k": unintended_slip_k,
        "first_qual_win_end_k": first_qual_win_end_k,
        "active_recovery_chain_complete_42": active_recovery_chain_complete_42,
        "retract_done_k": retract_done_k,
        "retract_done_42": bool(retract_done_k is not None and retract_done_k < deadline_k),
        "whole_body_settled_k": whole_body_settled_k,
        "whole_body_settled_42": bool(
            whole_body_settled_k is not None and whole_body_settled_k < deadline_k
        ),
        "tick4200_active_cmds": len(t4200_active),
        "post4200_active_cmds": len(gt4200_active),
        "post_deadline_blocked_cmds": len(blocked_cmds),
        "post_deadline_walk_stop_k": phys.post_deadline_walk_stop_k,
        "first_post_deadline_applied_step": first_post_deadline_applied_step,
        "hold_k": phys.hold_k,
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
