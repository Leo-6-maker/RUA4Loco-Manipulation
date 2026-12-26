"""Independent Anonymous-First 2 ms Physical Scoring Engine for SYS0-R35-A.

Architecture invariant (NEXT.md & docs/plans/R35A_AGY.md):
  1. `extract_anonymous_physics(run_dir)` reads ONLY immutable plant artifacts
     (`states.bin`, `markers.csv`, `events.csv`, `ticks.bin`) with ZERO knowledge of policy,
     branch, arm, expected label, or agent_report.json.
  2. `score_r35a_episode(...)` joins anonymous physics with the public target slot, fork metadata,
     and agent_report.json to evaluate BOTH:
       - Strict 42.0 s physical endpoint (`rel_step 20900..20999`, 100 consecutive frames),
       - Verified on-time closed-loop claim (`claimed_success`, `0 <= claim_tick <= 4200`, verified effect),
       - Post-fork re-grasp dual-pad lift (>= 0.580 m), re-open, first qualified window, retract,
         and whole-body settle (thresholds locked from disjoint R34 DEV runs, NEVER target states!),
       - Extended 44.0 s protective observation tail (`rel_step 21000..21999`) & HOLD 120-step vs tail split.
"""

from __future__ import annotations

import csv
import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

# DEV-calibrated locked thresholds (from disjoint R34 DEV seed (3, -10), see PROTOCOL.md):
STRICT_DEADLINE_TICKS = 4200
STRICT_DEADLINE_REL_STEPS = 21000  # 42.000 s at 500 Hz (window 20900..20999)
EXTENDED_OBS_REL_STEPS = 22000  # 44.000 s at 500 Hz (window 21900..21999)
QUAL_WIN_LEN = 100  # 200 ms continuous stability
XY_TOL_MM = 15.0  # inclusive (<= 15.0 mm)
OBJ_SPD_TOL_MS = 0.015  # strict (< 0.015 m/s)
LIFT_Z_MIN_M = 0.580  # inclusive (>= 0.580 m)

# Retract threshold (DEV DONE min ee_z=0.619 m, min ||ee-obj||=0.104 m)
RETRACT_EE_Z_MIN_M = 0.600
RETRACT_EE_OBJ_MIN_M = 0.085
RETRACT_CONSEC_STEPS = 50  # 0.100 s continuous

# Whole-body settle threshold (DEV DONE max base_spd=0.0004 m/s, max arm_dq=0.0567 rad/s)
SETTLE_BASE_SPD_MAX_MS = 0.015
SETTLE_ARM_DQ_MAX_RADS = 0.100
SETTLE_CONSEC_STEPS = 100  # 0.200 s continuous


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class AnonymousPhysics:
    states_all: np.ndarray  # shape (N, 64), float64
    post: np.ndarray  # rows where k >= origin_k
    origin_k: int
    origin_reached: bool
    stop_markers: list[str]
    hold_k: int | None
    hold_120_end_k: int | None
    post_deadline_walk_stop_k: int | None
    events: list[dict[str, Any]]
    states_sha256: str
    states_phys_sha256: str
    ticks_hold_u_verified: bool | None


def extract_anonymous_physics(run_dir: Path) -> AnonymousPhysics:
    """Parse strictly anonymous physical logs without reading scenario/policy/report."""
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

    origin_k = 0
    origin_reached = False
    stop_markers: list[str] = []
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
                if tag not in stop_markers:
                    stop_markers.append(tag)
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
                stop_markers.append(ev)

    post = states_all[states_all[:, 0] >= origin_k] if origin_reached else states_all[:0]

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
                        "grip": float(row["grip"]),
                    }
                )

    # Verify ticks.bin records actual hold_u (dq == 0.0 during mode == 3 HOLD) when ticks.bin exists
    ticks_hold_u_verified: bool | None = None
    if ticks_path.exists() and hold_k is not None:
        traw = np.fromfile(ticks_path, dtype=np.float64)
        if traw.size > 0 and traw.size % 24 == 0:
            tmat = traw.reshape(-1, 24)
            hold_t = tmat[tmat[:, 0] >= hold_k]
            if len(hold_t) > 0:
                ticks_hold_u_verified = bool(np.max(np.abs(hold_t[:, 18:24])) < 1e-12)

    return AnonymousPhysics(
        states_all=states_all,
        post=post,
        origin_k=origin_k,
        origin_reached=origin_reached,
        stop_markers=stop_markers,
        hold_k=hold_k,
        hold_120_end_k=hold_120_end_k,
        post_deadline_walk_stop_k=post_deadline_walk_stop_k,
        events=events,
        states_sha256=states_sha,
        states_phys_sha256=phys_sha,
        ticks_hold_u_verified=ticks_hold_u_verified,
    )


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


def _path_len(xy: np.ndarray) -> float:
    if len(xy) <= 1:
        return 0.0
    return float(np.sum(np.linalg.norm(np.diff(xy, axis=0), axis=1)))


def _first_consec_run(
    mask: np.ndarray, run_len: int, start_idx: int = 0, end_exclusive: int | None = None
) -> int | None:
    """Return the END index (inclusive, relative to mask) of the first run of >= run_len True values starting >= start_idx."""
    hi = len(mask) if end_exclusive is None else min(len(mask), end_exclusive)
    if start_idx >= hi or (hi - start_idx) < run_len:
        return None
    sub = mask[start_idx:hi].astype(np.int64)
    cs = np.cumsum(np.insert(sub, 0, 0))
    wins = (cs[run_len:] - cs[:-run_len]) == run_len
    hits = np.where(wins)[0]
    if len(hits) == 0:
        return None
    return int(start_idx + hits[0] + run_len - 1)


def _frame_qual_mask(
    post: np.ndarray, slot_xy: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    sup_b = (post[:, 61].astype(np.int64) & 4) != 0
    pad_zero = post[:, 59] == 0
    xy_mm = np.linalg.norm(post[:, 49:51] - slot_xy, axis=1) * 1000.0
    spd = np.linalg.norm(post[:, 56:59], axis=1)
    qual = sup_b & pad_zero & (xy_mm <= XY_TOL_MM) & (spd < OBJ_SPD_TOL_MS)
    return qual, xy_mm, spd


def score_r35a_episode(
    phys: AnonymousPhysics,
    *,
    target_slot_xy: list[float] | np.ndarray,
    layout: str,
    report: dict[str, Any],
    fork_tick: int | None = None,
    branch: str = "orig_B1",
    score_deadline_steps: int = STRICT_DEADLINE_REL_STEPS,
) -> dict[str, Any]:
    """Independently score anonymous physics against public slot, fork metadata, and agent report."""
    slot = np.asarray(target_slot_xy, dtype=np.float64)
    post = phys.post
    n_post = int(len(post))
    fork_rel = None if fork_tick is None else int(fork_tick * 5)
    fork_k = None if fork_rel is None else int(phys.origin_k + fork_rel)

    if not phys.origin_reached or n_post == 0:
        return {
            "origin_step": phys.origin_k,
            "origin_reached": False,
            "n_post_steps": 0,
            "safety_stop": bool(phys.stop_markers or report.get("safety_stop_seen", False)),
            "stop_reason": ";".join(phys.stop_markers),
            "indep_phys_violation": True,
            "safety_ok": False,
            "missing_window_42": True,
            "at42": False,
            "streak42": 0,
            "at44": None,
            "claimed_success": bool(report.get("claimed_success", False)),
            "claim_tick": int(report.get("done_tick", -1)),
            "verified_claim42": False,
            "claim_verified_at_claim": False,
            "late_claim": False,
            "false_claim": bool(report.get("claimed_success", False)),
            "unreported_delivery": False,
            "terminal_reason": f"pre_origin_stop:{';'.join(phys.stop_markers) or 'no_origin'}",
            "task_path_m": 0.0,
            "post_fork_path_m": 0.0,
            "tail_42_44_path_m": 0.0,
            "min_table_clearance_m": math.nan,
            "evidence_sha256": phys.states_phys_sha256,
        }

    # Slice up to strict 42 s (0..20999) for strict deadline metrics, and full post for safety & 44 s tail
    post42 = post[: min(n_post, score_deadline_steps)]
    n_post42 = len(post42)

    # Independent physical safety checks across ENTIRE episode (including 42-44 s protective tail!)
    self_col_steps = int(np.sum(post[:, 5] > 0.5))
    table_col_steps = int(np.sum(post[:, 6] > 0.5))
    max_tilt_deg = float(np.max(post[:, 62]))
    min_base_z = float(np.min(post[:, 10]))
    max_base_z = float(np.max(post[:, 10]))
    max_solve_ms = float(np.max(post[:, 63]))
    loco_mask = (post[:, 7].astype(np.int64) & 8) != 0
    manip_mask = ~loco_mask
    manip_foot_loss_steps = int(np.sum(post[manip_mask, 4] != 15)) if np.any(manip_mask) else 0

    safety_stop = bool(phys.stop_markers) or bool(report.get("safety_stop_seen", False))
    indep_phys_violation = bool(
        self_col_steps > 0
        or table_col_steps > 0
        or max_tilt_deg > 28.0
        or min_base_z <= 0.16
        or max_base_z >= 0.50
        or max_solve_ms > 100.0
    )
    safety_ok = (not safety_stop) and (not indep_phys_violation)

    # Safety up to strict 42.0 s separately (in case a stop happened ONLY during 42..44 s tail!)
    self_col_42 = int(np.sum(post42[:, 5] > 0.5))
    table_col_42 = int(np.sum(post42[:, 6] > 0.5))
    stop_before_42 = any((m.startswith("SAFETY_STOP") and True) for m in phys.stop_markers) and (
        n_post < score_deadline_steps
    )
    safety_ok_42 = (
        (not stop_before_42)
        and (not safety_stop or n_post >= score_deadline_steps)
        and self_col_42 == 0
        and table_col_42 == 0
        and float(np.max(post42[:, 62])) <= 28.0
        and float(np.min(post42[:, 10])) > 0.16
        and float(np.max(post42[:, 10])) < 0.50
        and float(np.max(post42[:, 63])) <= 100.0
    )

    # Global ever_held & ever_lifted within 42 s
    ever_held_42 = bool(np.any(post42[:, 59] == 3))
    ever_lifted_42 = bool(float(np.max(post42[:, 51])) >= LIFT_Z_MIN_M)

    # Per-frame qualification across full post
    qual_all, xy_mm_all, spd_all = _frame_qual_mask(post, slot)

    # Strict 42.0 s window: rel_step 20900..20999 (exact 100 frames)
    missing_window_42 = n_post < score_deadline_steps
    if missing_window_42:
        at42_phys_window = False
        streak42 = 0
        end42_xy_mm = float(xy_mm_all[-1])
        end42_sup = int(round(post[-1, 61]))
        end42_pad = int(round(post[-1, 59]))
        end42_spd = float(spd_all[-1])
    else:
        w42 = qual_all[score_deadline_steps - QUAL_WIN_LEN : score_deadline_steps]
        at42_phys_window = bool(len(w42) == QUAL_WIN_LEN and np.all(w42))
        streak42 = 0
        for v in w42[::-1]:
            if v:
                streak42 += 1
            else:
                break
        end42_xy_mm = float(xy_mm_all[score_deadline_steps - 1])
        end42_sup = int(round(post[score_deadline_steps - 1, 61]))
        end42_pad = int(round(post[score_deadline_steps - 1, 59]))
        end42_spd = float(spd_all[score_deadline_steps - 1])

    # Strict 42 s physical delivery requires full safety_ok_42, ever_held, ever_lifted, AND 20900..20999 window!
    at42 = bool(ever_held_42 and ever_lifted_42 and at42_phys_window and safety_ok_42)

    # Extended 44.0 s window (if present: rel_step 21900..21999)
    has_44_window = n_post >= EXTENDED_OBS_REL_STEPS
    at44: bool | None = None
    if has_44_window:
        w44 = qual_all[EXTENDED_OBS_REL_STEPS - QUAL_WIN_LEN : EXTENDED_OBS_REL_STEPS]
        at44 = bool(ever_held_42 and ever_lifted_42 and np.all(w44) and safety_ok)

    # Agent claim evaluation (strictly separate from at42!)
    claimed = bool(report.get("claimed_success", False))
    aborted = bool(report.get("aborted", False))
    claim_tick = int(report.get("done_tick", -1)) if claimed else -1
    on_time_claim = bool(claimed and 0 <= claim_tick <= STRICT_DEADLINE_TICKS)

    # Verify physical placement at claim_tick itself (100 frames ending at claim_rel_step)
    claim_verified_at_claim = False
    if claimed and claim_tick >= 0:
        c_rel = min(n_post, claim_tick * 5)
        if c_rel >= QUAL_WIN_LEN:
            wc = qual_all[c_rel - QUAL_WIN_LEN : c_rel]
            claim_verified_at_claim = bool(
                ever_held_42
                and ever_lifted_42
                and np.all(wc)
                and (safety_ok_42 if on_time_claim else safety_ok)
            )

    verified_claim42 = bool(on_time_claim and at42 and claim_verified_at_claim)
    false_claim = bool(claimed and not claim_verified_at_claim)
    late_claim = bool(claimed and claim_tick > STRICT_DEADLINE_TICKS and claim_verified_at_claim)
    unreported_delivery = bool(at42 and not verified_claim42)

    # Post-fork recovery kinematics, phase durations, retract, and whole-body settle
    post_fork_walk_cmds = (
        sum(
            1
            for e in phys.events
            if e["event"] == "walk" and fork_tick is not None and e["tick"] >= fork_tick
        )
        if fork_tick is not None
        else 0
    )
    post_deadline_blocked_cmds = sum(
        1 for e in phys.events if e["event"] == "post_deadline_blocked"
    )
    hybrid_walk_after_arm = bool(branch == "ARM" and post_fork_walk_cmds > 0)
    pure_arm_only = bool(branch == "ARM" and post_fork_walk_cmds == 0)

    # Re-grasp detection after fork_rel (or after last earlier release if fork_rel == 0)
    regrasp_first_close_rel: int | None = None
    regrasp_dual_pad_lift_580 = False
    regrasp_max_held_z = math.nan
    regrasp_reopen_rel: int | None = None
    first_qual_win_end_rel: int | None = None
    retract_done_rel: int | None = None
    whole_body_settled_rel: int | None = None

    if fork_rel is not None and fork_rel < n_post:
        pf = post[fork_rel:]
        close_hits = np.where(pf[:, 59] == 3)[0]
        if len(close_hits) > 0:
            regrasp_first_close_rel = int(fork_rel + close_hits[0])
            held_after = post[regrasp_first_close_rel : min(n_post, score_deadline_steps)]
            dual_pad_rows = held_after[held_after[:, 59] == 3]
            if len(dual_pad_rows) > 0:
                regrasp_max_held_z = float(np.max(dual_pad_rows[:, 51]))
                regrasp_dual_pad_lift_580 = bool(regrasp_max_held_z >= LIFT_Z_MIN_M)
            # First step after close where pad_contacts == 0 (cube released after re-grasp!)
            # Require at least 20 steps (40 ms) after close so transient bounce isn't misread
            reopen_start = min(n_post, regrasp_first_close_rel + 20)
            reopen_hits = np.where(post[reopen_start:, 59] == 0)[0]
            if len(reopen_hits) > 0:
                # Specifically check after grip opened or cube left pads following lift
                # Prefer first pad==0 after max lift or grip>=0.025
                grip_open_hits = np.where(
                    (post[reopen_start:, 59] == 0) & (post[reopen_start:, 45] >= 0.025)
                )[0]
                if len(grip_open_hits) > 0:
                    regrasp_reopen_rel = int(reopen_start + grip_open_hits[0])
                else:
                    regrasp_reopen_rel = int(reopen_start + reopen_hits[0])
                first_qual_win_end_rel = _first_consec_run(
                    qual_all, QUAL_WIN_LEN, start_idx=regrasp_reopen_rel
                )
                # Retracted: ee_z >= 0.600 & ||ee - obj||_3D >= 0.085 & pad == 0 for 50 consecutive steps
                ee_obj_dist = np.linalg.norm(post[:, 15:18] - post[:, 49:52], axis=1)
                ret_mask = (
                    (post[:, 17] >= RETRACT_EE_Z_MIN_M)
                    & (ee_obj_dist >= RETRACT_EE_OBJ_MIN_M)
                    & (post[:, 59] == 0)
                )
                retract_done_rel = _first_consec_run(
                    ret_mask, RETRACT_CONSEC_STEPS, start_idx=regrasp_reopen_rel
                )
                # Whole-body settled: feet==15, base_spd<0.015, arm_dq<0.10, obj_spd<0.015, !loco for 100 steps
                base_dxy = np.linalg.norm(np.diff(post[:, 8:10], axis=0), axis=1) / 0.002
                base_spd = np.concatenate([[0.0], base_dxy])
                arm_dq = np.linalg.norm(post[:, 33:39], axis=1)
                wb_mask = (
                    (post[:, 4] == 15)
                    & (base_spd < SETTLE_BASE_SPD_MAX_MS)
                    & (arm_dq < SETTLE_ARM_DQ_MAX_RADS)
                    & (spd_all < OBJ_SPD_TOL_MS)
                    & (~loco_mask)
                )
                whole_body_settled_rel = _first_consec_run(
                    wb_mask, SETTLE_CONSEC_STEPS, start_idx=regrasp_reopen_rel
                )
    else:
        # No fork_rel specified (e.g., general historical regression check like D34_F3_s1_B1 / F7_s0_B1):
        # Find first 100-frame qualified window strictly after last held frame before 42 s!
        held_idx = np.where(post42[:, 59] == 3)[0]
        last_held = int(held_idx[-1]) if len(held_idx) > 0 else 0
        first_qual_win_end_rel = _first_consec_run(qual_all, QUAL_WIN_LEN, start_idx=last_held + 1)

    # Active recovery also verifies post-fork re-grasp dual-pad lift + reopen + window when fork_rel given
    active_regrasp_verified_42 = bool(
        at42
        and regrasp_dual_pad_lift_580
        and regrasp_reopen_rel is not None
        and first_qual_win_end_rel is not None
        and first_qual_win_end_rel < score_deadline_steps
    )

    # HOLD stability audit (120-step historical window vs extended 42 s & 44 s tails!)
    hold_rel = None if phys.hold_k is None else max(0, phys.hold_k - phys.origin_k)
    hold_120_stable: bool | None = None
    hold_to_42_stable: bool | None = None
    hold_to_44_stable: bool | None = None
    hold_natural_at42: bool | None = None
    hold_obj_drift_mm: float | None = None
    hold_ee_drift_mm: float | None = None
    if hold_rel is not None and hold_rel < n_post:
        h120 = post[hold_rel : min(n_post, hold_rel + 120)]
        hold_120_stable = bool(
            len(h120) >= 120
            and np.all((h120[:, 61].astype(np.int64) & 4) != 0)
            and np.all(h120[:, 59] == 0)
            and np.all(h120[:, 4] == 15)
            and safety_ok
        )
        if not missing_window_42:
            h42 = post[hold_rel:score_deadline_steps]
            hold_to_42_stable = bool(
                len(h42) > 0
                and np.all((h42[:, 61].astype(np.int64) & 4) != 0)
                and np.all(h42[:, 59] == 0)
                and np.all(h42[:, 4] == 15)
                and safety_ok_42
            )
            hold_natural_at42 = bool(at42_phys_window and safety_ok_42)
            hold_obj_drift_mm = round(
                float(np.max(np.linalg.norm(h42[:, 49:51] - h42[0, 49:51], axis=1)) * 1000.0), 3
            )
            hold_ee_drift_mm = round(
                float(np.max(np.linalg.norm(h42[:, 15:18] - h42[0, 15:18], axis=1)) * 1000.0), 3
            )
        if has_44_window:
            h44 = post[hold_rel:EXTENDED_OBS_REL_STEPS]
            hold_to_44_stable = bool(
                len(h44) > 0
                and np.all((h44[:, 61].astype(np.int64) & 4) != 0)
                and np.all(h44[:, 59] == 0)
                and np.all(h44[:, 4] == 15)
                and safety_ok
            )

    # Path lengths & table clearance (task_path_m strictly capped at 42.0 s!)
    task_path_m = _path_len(post42[:, 8:10])
    post_fork_path_m = (
        _path_len(post42[fork_rel:, 8:10])
        if (fork_rel is not None and fork_rel < n_post42)
        else 0.0
    )
    tail_42_44_path_m = (
        _path_len(post[score_deadline_steps - 1 : min(n_post, EXTENDED_OBS_REL_STEPS), 8:10])
        if n_post > score_deadline_steps
        else 0.0
    )
    min_clear_m = _min_table_clearance_m(post[:, 8:10], layout)

    # Phase timing breakdowns (seconds)
    def _dt(a: int | None, b: int | None) -> float | None:
        if a is None or b is None:
            return None
        return round((b - a) * 0.002, 3)

    dt_fork_to_close_s = _dt(fork_rel, regrasp_first_close_rel)
    dt_close_to_win_s = _dt(regrasp_first_close_rel, first_qual_win_end_rel)
    dt_win_to_retract_s = _dt(first_qual_win_end_rel, retract_done_rel)
    claim_rel = claim_tick * 5 if claimed and claim_tick >= 0 else None
    dt_win_to_claim_s = _dt(first_qual_win_end_rel, claim_rel)

    # Crisp terminal_reason classification (preserving every distinct failure / HOLD mode!)
    if safety_stop:
        terminal_reason = f"safety_stop:{';'.join(phys.stop_markers) or 'plant_stop'}"
    elif indep_phys_violation:
        terminal_reason = "indep_phys_violation"
    elif false_claim:
        terminal_reason = "false_claim"
    elif aborted and phys.hold_k is not None:
        if missing_window_42:
            terminal_reason = "hold_truncated_120"
        elif hold_to_42_stable and (hold_to_44_stable is None or hold_to_44_stable):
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

    return {
        "origin_step": phys.origin_k,
        "origin_reached": True,
        "n_post_steps": n_post,
        "fork_tick": fork_tick,
        "fork_k": fork_k,
        "safety_stop": safety_stop,
        "stop_reason": ";".join(phys.stop_markers),
        "indep_phys_violation": indep_phys_violation,
        "safety_ok": safety_ok,
        "safety_ok_42": safety_ok_42,
        "self_col_steps": self_col_steps,
        "table_col_steps": table_col_steps,
        "manip_foot_loss_steps": manip_foot_loss_steps,
        "max_tilt_deg": round(max_tilt_deg, 3),
        "max_solve_ms": round(max_solve_ms, 3),
        "missing_window_42": missing_window_42,
        "ever_held_42": ever_held_42,
        "ever_lifted_42": ever_lifted_42,
        "at42": at42,
        "streak42": streak42,
        "at44": at44,
        "end42_xy_err_mm": round(end42_xy_mm, 3),
        "end42_sup": end42_sup,
        "end42_pad": end42_pad,
        "end42_obj_spd": round(end42_spd, 5),
        "claimed_success": claimed,
        "aborted": aborted,
        "claim_tick": claim_tick,
        "on_time_claim": on_time_claim,
        "late_claim": late_claim,
        "claim_verified_at_claim": claim_verified_at_claim,
        "verified_claim42": verified_claim42,
        "false_claim": false_claim,
        "unreported_delivery": unreported_delivery,
        "regrasp_first_close_k": None
        if regrasp_first_close_rel is None
        else int(phys.origin_k + regrasp_first_close_rel),
        "regrasp_dual_pad_lift_580": regrasp_dual_pad_lift_580,
        "regrasp_max_held_z": None
        if math.isnan(regrasp_max_held_z)
        else round(regrasp_max_held_z, 4),
        "regrasp_reopen_k": None
        if regrasp_reopen_rel is None
        else int(phys.origin_k + regrasp_reopen_rel),
        "first_qual_win_end_k": None
        if first_qual_win_end_rel is None
        else int(phys.origin_k + first_qual_win_end_rel),
        "first_qual_win_end_s": None
        if first_qual_win_end_rel is None
        else round(first_qual_win_end_rel * 0.002, 3),
        "active_regrasp_verified_42": active_regrasp_verified_42,
        "retract_done_s": None if retract_done_rel is None else round(retract_done_rel * 0.002, 3),
        "whole_body_settled_s": None
        if whole_body_settled_rel is None
        else round(whole_body_settled_rel * 0.002, 3),
        "dt_fork_to_close_s": dt_fork_to_close_s,
        "dt_close_to_win_s": dt_close_to_win_s,
        "dt_win_to_retract_s": dt_win_to_retract_s,
        "dt_win_to_claim_s": dt_win_to_claim_s,
        "post_fork_walk_cmds": post_fork_walk_cmds,
        "post_deadline_blocked_cmds": post_deadline_blocked_cmds,
        "hybrid_walk_after_arm": hybrid_walk_after_arm,
        "pure_arm_only": pure_arm_only,
        "hold_k": phys.hold_k,
        "hold_120_end_k": phys.hold_120_end_k,
        "hold_120_stable": hold_120_stable,
        "hold_to_42_stable": hold_to_42_stable,
        "hold_to_44_stable": hold_to_44_stable,
        "hold_natural_at42": hold_natural_at42,
        "hold_obj_drift_mm": hold_obj_drift_mm,
        "hold_ee_drift_mm": hold_ee_drift_mm,
        "ticks_hold_u_verified": phys.ticks_hold_u_verified,
        "task_path_m": round(task_path_m, 4),
        "post_fork_path_m": round(post_fork_path_m, 4),
        "tail_42_44_path_m": round(tail_42_44_path_m, 4),
        "min_table_clearance_m": round(min_clear_m, 4),
        "terminal_reason": terminal_reason,
        "evidence_sha256": phys.states_phys_sha256,
        "states_sha256": phys.states_sha256,
    }
