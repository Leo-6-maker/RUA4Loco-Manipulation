"""Independent Causal Scorer v4 for R35-A2-CF (Strictly Separating Claim-Time vs. Terminal 42 s,
Action-Bound Active Recovery Chain, Event-Clock Integrity, and Deadline Compliance).

Preserves untouched `scoring35a_v2.py` and `scoring35a_v3.py`, running all three side-by-side
so every cell exposes v2, v3, and v4 verdicts plus explicit difference reasons.

Fixes EVERY probe in `reports/audit_r35/A2_PROBES.md` §2:
  1. `control`: valid active recovery + credible claim + at42 -> `final_credible_delivery_42 = True`.
  2. `after_claim`: identical prefix `<= claim_k`, destabilized at 19000 -> `claim_time_credible = True`
     and `false_claim_at_claim_time = False` (strictly causal!), while `at42 = False` and
     `final_credible_delivery_42 = False`.
  3. `missing_ARM` / `missing_orig_H1`: `active_recovery_required` is bound to `initial_action`
     (`"ARM"` / `"BASE"`), NOT branch string name! Missing post-fork chain fails both claim-time
     credibility and `final_credible_delivery_42` on BOTH `ARM` and in-domain `orig_H1`!
  4. `missing_HOLD`: `initial_action == "HOLD"` / refusal CANNOT claim active recovery delivery
     (`action_allows_delivery_success = False`, `final_credible_delivery_42 = False`).
  5. `at_boundary`: accepted active command (`submit`/`grip`/`walk`) at `tick >= 4200` (or
     `step >= origin + 21000`) sets `deadline_compliance_ok = False` and rejects
     `final_credible_delivery_42` while still reporting raw `at42` separately!
  6. `wrong_clock`: any event whose `step != origin + 5 * tick` or non-monotonic clock sets
     `event_clock_consistent = False` and rejects compliance & acceptance (no pre-fork lift borrowing!).
"""

from __future__ import annotations

import csv
import hashlib
import sys
from pathlib import Path
from typing import Any

import numpy as np

R35A_DIR = Path(__file__).resolve().parents[1]
if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from scoring35a_v2 import extract_anonymous_physics_v2, score_r35a_episode_v2  # noqa: E402
from scoring35a_v3 import extract_anonymous_physics_v3, score_r35a_episode_v3  # noqa: E402

TABLE_A_BOUNDS = (0.37, 0.77, -0.38, 0.24)
TABLE_B_BOUNDS = (0.37, 0.77, 0.66, 1.28)
DEADLINE_TICK = 4200
DEADLINE_REL_STEP = 21000
WIN_42_START = 20900
WIN_42_END = 21000
WIN_LEN = 100
XY_TOL_MM = 15.0
SPD_TOL_MS = 0.015
LIFT_Z_MIN = 0.580


def compute_walk_4199_first_rl_rel_step(phase: int, shift: int, origin_step: int) -> int:
    """Theoretical first RL velocity update rel_step for a WALK arriving at tick 4199 (SYS0_R35_A2_REVIEW.md)."""
    d = 2300 + int(shift) + 2 * 4199
    d_prime = d + 1
    while d_prime % 4 != (int(phase) % 4):
        d_prime += 1
    return (5 * d_prime) // 2 - int(origin_step)


def extract_anonymous_physics_v4(run_dir: Path) -> dict[str, Any]:
    """Read raw physical trajectory, markers, and events anonymously (ZERO strategy/label inputs)."""
    states_p = run_dir / "states.bin"
    markers_p = run_dir / "markers.csv"
    events_p = run_dir / "events.csv"

    raw_bytes = states_p.read_bytes()
    if len(raw_bytes) == 0 or (len(raw_bytes) % (64 * 8)) != 0:
        raise ValueError(f"Corrupt states.bin size={len(raw_bytes)} in {run_dir}")
    states = np.frombuffer(raw_bytes, dtype="<f8").reshape(-1, 64).copy()
    steps = states[:, 0]
    steps_int = np.rint(steps).astype(np.int64)
    steps_integer_exact = bool(np.all(np.abs(steps - steps_int) < 1e-9))
    steps_strictly_increasing = bool(len(steps_int) <= 1 or np.all(np.diff(steps_int) > 0))
    steps_contiguous = bool(len(steps_int) <= 1 or np.all(np.diff(steps_int) == 1))
    all_finite = bool(np.all(np.isfinite(states[:, :63])))

    markers: list[dict[str, Any]] = []
    origin_step: int | None = None
    safety_stops: list[dict[str, Any]] = []
    boundary_4199_markers: list[int] = []
    prior_arm_cont_markers: list[int] = []
    post_deadline_walk_stop_markers: list[int] = []
    hold_120_end_step: int | None = None

    if markers_p.is_file():
        for ln in markers_p.read_text(encoding="utf-8").splitlines()[1:]:
            parts = ln.split(",")
            if len(parts) < 3:
                continue
            k_str, t_str, ev = parts[0].strip(), parts[1].strip(), parts[2].strip()
            if not k_str.lstrip("-").isdigit():
                continue
            kv = int(k_str)
            tv = float(t_str) if t_str else float("nan")
            markers.append({"step": kv, "sim_time": tv, "event": ev})
            if ev == "origin" and origin_step is None:
                origin_step = kv
            elif ev.startswith("SAFETY_STOP"):
                safety_stops.append({"step": kv, "sim_time": tv, "event": ev})
            elif ev == "boundary_4199_active_cmd":
                boundary_4199_markers.append(kv)
            elif ev == "prior_arm_motion_continuation":
                prior_arm_cont_markers.append(kv)
            elif ev == "post_deadline_walk_stop":
                post_deadline_walk_stop_markers.append(kv)
            elif ev == "HOLD_120_END" and hold_120_end_step is None:
                hold_120_end_step = kv

    events: list[dict[str, Any]] = []
    if events_p.is_file():
        with events_p.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                dur_key = "dur" if "dur" in r else ("dur_s" if "dur_s" in r else None)
                events.append(
                    {
                        "tick": int(r["tick"]),
                        "step": int(r["step"]),
                        "sim_time": float(r["sim_time"]),
                        "event": str(r["event"]),
                        "id": int(r["id"]),
                        "epoch": int(r["epoch"]),
                        "dur": float(r[dur_key]) if dur_key and r[dur_key] != "" else 0.0,
                        "grip": float(r["grip"]) if "grip" in r and r["grip"] != "" else 0.0,
                    }
                )

    evidence_sha256 = hashlib.sha256(
        np.ascontiguousarray(states[:, :63], dtype="<f8").tobytes()
    ).hexdigest()

    return {
        "run_dir": str(run_dir),
        "origin_step": origin_step,
        "states": states,
        "steps_int": steps_int,
        "steps_integer_exact": steps_integer_exact,
        "steps_strictly_increasing": steps_strictly_increasing,
        "steps_contiguous": steps_contiguous,
        "all_finite": all_finite,
        "markers": markers,
        "safety_stops": safety_stops,
        "boundary_4199_markers": boundary_4199_markers,
        "prior_arm_cont_markers": prior_arm_cont_markers,
        "post_deadline_walk_stop_markers": post_deadline_walk_stop_markers,
        "hold_120_end_step": hold_120_end_step,
        "events": events,
        "evidence_sha256": evidence_sha256,
    }


def _check_events_slice(
    events: list[dict[str, Any]],
    origin_step: int,
    *,
    max_step_exclusive: int | None = None,
) -> dict[str, Any]:
    """Audit event clock alignment (step == origin + 5*tick), monotonicity, unique accepted cid, and deadline cmds."""
    evs = (
        events
        if max_step_exclusive is None
        else [e for e in events if e["step"] < max_step_exclusive]
    )
    clock_mismatches: list[dict[str, Any]] = []
    monotonic_violations: list[dict[str, Any]] = []
    dup_accepted_cids: list[int] = []
    seen_cids: set[int] = set()
    tick4199_active_cmds: list[dict[str, Any]] = []
    tick4200_active_cmds: list[dict[str, Any]] = []
    post_deadline_blocked_count = 0

    prev_tick = -1
    prev_step = -(10**9)
    for e in evs:
        tk = int(e["tick"])
        stp = int(e["step"])
        ev = e["event"]
        cid = int(e["id"])
        expected_step = origin_step + 5 * tk
        if stp != expected_step or tk < 0 or int(e["epoch"]) < 1 or not np.isfinite(e["sim_time"]):
            clock_mismatches.append(
                {"tick": tk, "step": stp, "expected_step": expected_step, "event": ev}
            )
        if tk < prev_tick or stp < prev_step:
            monotonic_violations.append(
                {"tick": tk, "prev_tick": prev_tick, "step": stp, "prev_step": prev_step}
            )
        prev_tick = max(prev_tick, tk)
        prev_step = max(prev_step, stp)

        if ev == "post_deadline_blocked":
            post_deadline_blocked_count += 1
            continue
        if ev in ("bad_token", "replayed", "wrong_generation", "holding", "busy", "outside"):
            continue

        # Accepted command event
        if cid in seen_cids:
            dup_accepted_cids.append(cid)
        seen_cids.add(cid)

        if ev in ("submit", "grip", "walk"):
            if tk == DEADLINE_TICK - 1:
                tick4199_active_cmds.append(e)
            if tk >= DEADLINE_TICK or stp >= origin_step + DEADLINE_REL_STEP:
                tick4200_active_cmds.append(e)

    consistent = bool(
        len(clock_mismatches) == 0
        and len(monotonic_violations) == 0
        and len(dup_accepted_cids) == 0
    )
    return {
        "event_clock_consistent": consistent,
        "clock_mismatches": clock_mismatches,
        "monotonic_violations": monotonic_violations,
        "dup_accepted_cids": dup_accepted_cids,
        "tick4199_active_cmds": len(tick4199_active_cmds),
        "tick4199_walk_cmds": sum(1 for e in tick4199_active_cmds if e["event"] == "walk"),
        "tick4200_active_cmds": len(tick4200_active_cmds),
        "post_deadline_blocked_count": post_deadline_blocked_count,
    }


def _eval_window(
    states: np.ndarray,
    steps_int: np.ndarray,
    safety_stops: list[dict[str, Any]],
    *,
    win_start_abs: int,
    win_end_abs: int,
    slot_xy: np.ndarray,
) -> dict[str, Any]:
    """Evaluate exact 100-step half-open window [win_start_abs, win_end_abs) with zero future peeking."""
    mask = (steps_int >= win_start_abs) & (steps_int < win_end_abs)
    win = states[mask]
    win_steps = steps_int[mask]
    expected_len = win_end_abs - win_start_abs

    if len(win) != expected_len:
        return {
            "status": f"NA:missing_window({len(win)}/{expected_len})",
            "ok": None,
            "raw_phys_ok": None,
            "n_frames": int(len(win)),
        }
    expected_seq = np.arange(win_start_abs, win_end_abs, dtype=np.int64)
    if not np.array_equal(win_steps, expected_seq):
        return {
            "status": "NA:non_contiguous_or_unsorted_window",
            "ok": None,
            "raw_phys_ok": None,
            "n_frames": int(len(win)),
        }
    if not bool(np.all(np.isfinite(win[:, :63]))):
        return {
            "status": "NA:non_finite_window",
            "ok": None,
            "raw_phys_ok": None,
            "n_frames": int(len(win)),
        }

    sup_ok = bool(np.all((win[:, 61].astype(np.int64) & 4) != 0))
    pad0_ok = bool(np.all(np.rint(win[:, 59]).astype(np.int64) == 0))
    feet_ok = bool(np.all(np.rint(win[:, 4]).astype(np.int64) == 15))
    xy_err_mm = np.linalg.norm(win[:, 49:51] - slot_xy[None, :], axis=1) * 1000.0
    obj_spd = np.linalg.norm(win[:, 56:59], axis=1)
    xy_ok = bool(np.all(xy_err_mm <= XY_TOL_MM))
    spd_ok = bool(np.all(obj_spd < SPD_TOL_MS))
    safety_ok_before_end = all(int(s["step"]) >= win_end_abs for s in safety_stops)

    raw_phys_ok = bool(sup_ok and pad0_ok and feet_ok and xy_ok and spd_ok)
    win_ok = bool(raw_phys_ok and safety_ok_before_end)
    return {
        "status": "pass" if win_ok else "fail",
        "ok": win_ok,
        "raw_phys_ok": raw_phys_ok,
        "n_frames": int(len(win)),
        "sup_ok": sup_ok,
        "pad0_ok": pad0_ok,
        "feet_ok": feet_ok,
        "xy_ok": xy_ok,
        "spd_ok": spd_ok,
        "safety_ok": safety_ok_before_end,
        "max_xy_err_mm": float(xy_err_mm.max()),
        "max_obj_spd_ms": float(obj_spd.max()),
    }


def _eval_active_recovery_chain(
    states: np.ndarray,
    steps_int: np.ndarray,
    events: list[dict[str, Any]],
    *,
    origin_step: int,
    fork_k: int,
    horizon_abs_exclusive: int,
    slot_xy: np.ndarray,
    event_clock_ok: bool,
) -> dict[str, Any]:
    """Verify strict post-fork ordered active recovery chain strictly within [fork_k, horizon_abs_exclusive)."""
    if not event_clock_ok:
        return {
            "chain_complete": False,
            "reason": "event_clock_inconsistent",
            "close_grip_k": None,
            "new_pad3_k": None,
            "lift_free_z580_k": None,
            "open_grip_k": None,
            "release_free_k": None,
            "unintended_slip_k": None,
            "stable_place_end_k": None,
        }

    # Filter strictly to [fork_k, horizon_abs_exclusive) — ZERO pre-fork lift borrowing & ZERO future peeking!
    post_mask = (steps_int >= fork_k) & (steps_int < horizon_abs_exclusive)
    post = states[post_mask]
    post_k = steps_int[post_mask]
    post_evs = [
        e
        for e in events
        if e["step"] >= fork_k
        and e["step"] < horizon_abs_exclusive
        and e["step"] == origin_step + 5 * e["tick"]
    ]

    # Step 1: post-fork active close grip (grip < 0.020)
    close_evs = [e for e in post_evs if e["event"] == "grip" and e["grip"] < 0.020]
    if not close_evs:
        return {
            "chain_complete": False,
            "reason": "missing_post_fork_close_grip",
            "close_grip_k": None,
            "new_pad3_k": None,
            "lift_free_z580_k": None,
            "open_grip_k": None,
            "release_free_k": None,
            "unintended_slip_k": None,
            "stable_place_end_k": None,
        }

    # Try each valid close_grip -> new_pad3 -> lift -> open_grip -> release -> stable_place sequence
    best_partial: dict[str, Any] = {
        "chain_complete": False,
        "reason": "incomplete_chain",
        "close_grip_k": int(close_evs[0]["step"]),
        "new_pad3_k": None,
        "lift_free_z580_k": None,
        "open_grip_k": None,
        "release_free_k": None,
        "unintended_slip_k": None,
        "stable_place_end_k": None,
    }

    pads_arr = np.rint(post[:, 59]).astype(np.int64)
    sup_arr = post[:, 61].astype(np.int64)
    z_arr = post[:, 51]
    feet_arr = np.rint(post[:, 4]).astype(np.int64)
    xy_err_mm = np.linalg.norm(post[:, 49:51] - slot_xy[None, :], axis=1) * 1000.0
    spd_arr = np.linalg.norm(post[:, 56:59], axis=1)
    qual_frame = (
        ((sup_arr & 4) != 0)
        & (pads_arr == 0)
        & (feet_arr == 15)
        & (xy_err_mm <= XY_TOL_MM)
        & (spd_arr < SPD_TOL_MS)
    )

    for ce in close_evs:
        ck = int(ce["step"])
        # Step 2: new pad==3 contact at/after ck
        p3_idx = np.flatnonzero((post_k >= ck) & (pads_arr == 3))
        if len(p3_idx) == 0:
            best_partial["reason"] = "missing_post_fork_pad3"
            continue
        p3_k = int(post_k[p3_idx[0]])

        # Step 3: single-frame suspended lift (pad==3 & sup==0 & z>=0.580) at/after p3_k
        lift_idx = np.flatnonzero(
            (post_k >= p3_k) & (pads_arr == 3) & (sup_arr == 0) & (z_arr >= LIFT_Z_MIN)
        )
        if len(lift_idx) == 0:
            best_partial.update({"new_pad3_k": p3_k, "reason": "missing_post_fork_suspended_lift"})
            continue
        lift_k = int(post_k[lift_idx[0]])

        # Step 4: active open grip (grip >= 0.035) strictly after lift_k
        open_evs = [
            e
            for e in post_evs
            if e["event"] == "grip" and e["grip"] >= 0.035 and e["step"] > lift_k
        ]
        if not open_evs:
            best_partial.update(
                {
                    "new_pad3_k": p3_k,
                    "lift_free_z580_k": lift_k,
                    "reason": "missing_post_fork_open_grip",
                }
            )
            continue
        open_k = int(open_evs[0]["step"])

        # Check unintended slip strictly between lift_k and open_k
        slip_idx = np.flatnonzero((post_k >= lift_k) & (post_k < open_k) & (pads_arr == 0))
        if len(slip_idx) > 0:
            best_partial.update(
                {
                    "new_pad3_k": p3_k,
                    "lift_free_z580_k": lift_k,
                    "open_grip_k": open_k,
                    "unintended_slip_k": int(post_k[slip_idx[0]]),
                    "reason": "unintended_slip_before_open_grip",
                }
            )
            continue

        # Step 5: detachment (pad==0) at/after open_k
        det_idx = np.flatnonzero((post_k >= open_k) & (pads_arr == 0))
        if len(det_idx) == 0:
            best_partial.update(
                {
                    "new_pad3_k": p3_k,
                    "lift_free_z580_k": lift_k,
                    "open_grip_k": open_k,
                    "reason": "missing_detachment_after_open_grip",
                }
            )
            continue
        det_k = int(post_k[det_idx[0]])

        # Step 6: 100 contiguous qualifying frames strictly starting at/after det_k and ending <= horizon
        run_len = 0
        stable_end_k: int | None = None
        prev_k_val = -(10**9)
        for i in range(len(post_k)):
            kv = int(post_k[i])
            if kv < det_k:
                continue
            if qual_frame[i] and (run_len == 0 or kv == prev_k_val + 1):
                run_len += 1
                prev_k_val = kv
                if run_len >= WIN_LEN:
                    stable_end_k = kv + 1
                    break
            else:
                run_len = 1 if qual_frame[i] else 0
                prev_k_val = kv
        if stable_end_k is None:
            best_partial.update(
                {
                    "new_pad3_k": p3_k,
                    "lift_free_z580_k": lift_k,
                    "open_grip_k": open_k,
                    "release_free_k": det_k,
                    "reason": "missing_stable_place_window_after_release",
                }
            )
            continue

        return {
            "chain_complete": True,
            "reason": "ok",
            "close_grip_k": ck,
            "new_pad3_k": p3_k,
            "lift_free_z580_k": lift_k,
            "open_grip_k": open_k,
            "release_free_k": det_k,
            "unintended_slip_k": None,
            "stable_place_end_k": stable_end_k,
        }

    return best_partial


def score_a2_cf_episode_v4(
    phys: dict[str, Any],
    *,
    target_slot_xy: list[float],
    report: dict[str, Any],
    fork_tick: int,
    branch: str,
    initial_action: str,
    phase: int = 0,
    shift: int = 0,
    include_v2_v3: bool = True,
    layout: str = "parallel_two_station",
) -> dict[str, Any]:
    """Score one R35-A2-CF episode with v4 strict causality + side-by-side v2 & v3 reference scores."""
    assert initial_action in ("ARM", "BASE", "HOLD"), f"Invalid initial_action={initial_action}"
    origin = phys["origin_step"]
    if origin is None:
        raise ValueError("Missing origin marker in trajectory")

    states: np.ndarray = phys["states"]
    steps_int: np.ndarray = phys["steps_int"]
    events: list[dict[str, Any]] = phys["events"]
    safety_stops: list[dict[str, Any]] = phys["safety_stops"]
    slot_xy = np.array(target_slot_xy, dtype=np.float64)
    fork_k = origin + 5 * int(fork_tick)
    deadline_abs = origin + DEADLINE_REL_STEP

    integrity_ok = bool(
        phys["steps_integer_exact"]
        and phys["steps_strictly_increasing"]
        and phys["steps_contiguous"]
        and phys["all_finite"]
    )
    active_recovery_required = initial_action in ("ARM", "BASE")
    action_allows_delivery = initial_action in ("ARM", "BASE")

    # 1. Full-episode event clock & deadline compliance
    ev_full = _check_events_slice(events, origin, max_step_exclusive=None)
    deadline_compliance_ok = bool(ev_full["tick4200_active_cmds"] == 0)
    safety_stop_any = len(safety_stops) > 0
    safety_stop_by_42 = any(int(s["step"]) < deadline_abs for s in safety_stops)

    # 2. Terminal 42 s physical window [origin + 20900, origin + 21000)
    win42 = _eval_window(
        states,
        steps_int,
        safety_stops,
        win_start_abs=origin + WIN_42_START,
        win_end_abs=origin + WIN_42_END,
        slot_xy=slot_xy,
    )
    at42_status = str(win42["status"])
    at42 = win42["ok"]  # True | False | None (NA!)
    at42_raw_phys = win42["raw_phys_ok"]

    # 3. Active recovery chain through 42 s (strictly post-fork [fork_k, origin + 21000))
    chain_42 = _eval_active_recovery_chain(
        states,
        steps_int,
        events,
        origin_step=origin,
        fork_k=fork_k,
        horizon_abs_exclusive=deadline_abs,
        slot_xy=slot_xy,
        event_clock_ok=ev_full["event_clock_consistent"],
    )

    # 4. STRICTLY CAUSAL Claim-Time Evaluation (uses ONLY data strictly < claim_k!)
    claimed_success = bool(report.get("claimed_success", False))
    claim_tick = int(report.get("done_tick", -1)) if claimed_success else -1
    claim_abs_step = (origin + 5 * claim_tick) if (claimed_success and claim_tick >= 0) else None

    if not claimed_success:
        claim_evidence_status = "no_claim"
        claim_time_credible = False
        false_claim_at_claim_time = False
        claim_win_status = "no_claim"
        chain_pre_claim_ok: bool | None = None
        ev_pre_claim_consistent: bool | None = None
    elif claim_tick < 0 or claim_tick > DEADLINE_TICK:
        claim_evidence_status = "late_claim_gt_4200"
        claim_time_credible = False
        false_claim_at_claim_time = False
        claim_win_status = "late_claim_gt_4200"
        chain_pre_claim_ok = None
        ev_pre_claim_consistent = None
    else:
        assert claim_abs_step is not None
        # STRICT CAUSAL SLICING: zero access to any frame/marker/event at or after claim_abs_step!
        pre_mask = steps_int < claim_abs_step
        pre_states = states[pre_mask]
        pre_steps = steps_int[pre_mask]
        pre_stops = [s for s in safety_stops if int(s["step"]) < claim_abs_step]
        ev_pre = _check_events_slice(events, origin, max_step_exclusive=claim_abs_step)
        ev_pre_claim_consistent = bool(ev_pre["event_clock_consistent"])

        cwin = _eval_window(
            pre_states,
            pre_steps,
            pre_stops,
            win_start_abs=claim_abs_step - WIN_LEN,
            win_end_abs=claim_abs_step,
            slot_xy=slot_xy,
        )
        claim_win_status = str(cwin["status"])

        # Pre-claim lift evidence (strictly < claim_abs_step - 100)
        pre_lift_slice = pre_states[pre_steps < (claim_abs_step - WIN_LEN)]
        any_pre_lift = bool(
            len(pre_lift_slice) > 0
            and np.any(
                (np.rint(pre_lift_slice[:, 59]).astype(np.int64) == 3)
                & (pre_lift_slice[:, 61].astype(np.int64) == 0)
                & (pre_lift_slice[:, 51] >= LIFT_Z_MIN)
            )
        )
        chain_pre = _eval_active_recovery_chain(
            pre_states,
            pre_steps,
            events,
            origin_step=origin,
            fork_k=fork_k,
            horizon_abs_exclusive=claim_abs_step,
            slot_xy=slot_xy,
            event_clock_ok=ev_pre_claim_consistent,
        )
        chain_pre_claim_ok = bool(chain_pre["chain_complete"])

        if not action_allows_delivery:
            claim_evidence_status = "false_claim_proven"
            claim_time_credible = False
            false_claim_at_claim_time = True
        elif cwin["ok"] is None or not ev_pre_claim_consistent:
            claim_evidence_status = "unverifiable_missing_or_contradictory_evidence"
            claim_time_credible = False
            false_claim_at_claim_time = False
        elif (
            cwin["ok"] is True
            and any_pre_lift
            and ((not active_recovery_required) or chain_pre_claim_ok)
        ):
            claim_evidence_status = "credible_at_claim_time"
            claim_time_credible = True
            false_claim_at_claim_time = False
        else:
            claim_evidence_status = "false_claim_proven"
            claim_time_credible = False
            false_claim_at_claim_time = True

    # 5. Final Credible Delivery at 42 s (combines causal claim + terminal at42 + active chain + compliance + safety!)
    final_credible_delivery_42 = bool(
        integrity_ok
        and action_allows_delivery
        and claim_time_credible
        and at42 is True
        and ((not active_recovery_required) or bool(chain_42["chain_complete"]))
        and ev_full["event_clock_consistent"]
        and deadline_compliance_ok
        and (not safety_stop_by_42)
    )

    # 6. Rich post-fork milestones (first qualifying phys window, retract, claim, whole-body settled, diagnostics)
    last_obs_step = int(steps_int[-1])
    post_mask = steps_int >= fork_k
    post = states[post_mask]
    post_k = steps_int[post_mask]

    # First qualifying 100-frame physical window ending after fork_k (up to last_obs_step)
    first_qual_abs: int | None = None
    if len(post) >= WIN_LEN:
        p_sup = (post[:, 61].astype(np.int64) & 4) != 0
        p_pad0 = np.rint(post[:, 59]).astype(np.int64) == 0
        p_feet = np.rint(post[:, 4]).astype(np.int64) == 15
        p_xy = np.linalg.norm(post[:, 49:51] - slot_xy[None, :], axis=1) * 1000.0 <= XY_TOL_MM
        p_spd = np.linalg.norm(post[:, 56:59], axis=1) < SPD_TOL_MS
        q_ok = p_sup & p_pad0 & p_feet & p_xy & p_spd
        run = 0
        prev_kv = -(10**9)
        for i, kv in enumerate(post_k):
            kvi = int(kv)
            if q_ok[i] and (run == 0 or kvi == prev_kv + 1):
                run += 1
                prev_kv = kvi
                if run >= WIN_LEN:
                    first_qual_abs = kvi + 1
                    break
            else:
                run = 1 if q_ok[i] else 0
                prev_kv = kvi

    # Retract done & whole-body settled (strictly after open_grip if occurred)
    retract_done_abs: int | None = None
    settled_abs: int | None = None
    open_k_ref = chain_42["open_grip_k"]
    if open_k_ref is not None and len(post) > 0:
        after_open = post_k >= open_k_ref
        p_xy_all = np.linalg.norm(post[:, 49:51] - slot_xy[None, :], axis=1) * 1000.0
        p_spd_all = np.linalg.norm(post[:, 56:59], axis=1)
        p_ret = (
            after_open
            & (np.rint(post[:, 59]).astype(np.int64) == 0)
            & ((post[:, 61].astype(np.int64) & 4) != 0)
            & (post[:, 17] >= 0.605)
            & (p_xy_all <= XY_TOL_MM)
        )
        r_idx = np.flatnonzero(p_ret)
        if len(r_idx) > 0:
            retract_done_abs = int(post_k[r_idx[0]])
            # Whole-body settled after retract_done_abs: feet==15, base_xy_vel < 0.035, arm_dq_max < 0.05, obj_spd < 0.015
            base_xy_v = np.zeros(len(post), dtype=np.float64)
            if len(post) > 1:
                base_xy_v[1:] = np.linalg.norm(np.diff(post[:, 8:10], axis=0), axis=1) / 0.002
            arm_dq_max = np.max(np.abs(post[:, 33:39]), axis=1)
            p_set = (
                (post_k >= retract_done_abs)
                & (np.rint(post[:, 4]).astype(np.int64) == 15)
                & (base_xy_v < 0.035)
                & (arm_dq_max < 0.05)
                & (p_spd_all < SPD_TOL_MS)
                & (p_xy_all <= XY_TOL_MM)
                & (np.rint(post[:, 59]).astype(np.int64) == 0)
                & ((post[:, 61].astype(np.int64) & 4) != 0)
            )
            s_idx = np.flatnonzero(p_set)
            if len(s_idx) > 0:
                settled_abs = int(post_k[s_idx[0]])

    # Diagnostics at 42 s & post-fork path / drops / HOLD drift
    at42_frame = states[steps_int == (deadline_abs - 1)]
    still_grasped_at_42s = (
        bool(int(round(at42_frame[0, 59])) == 3 and int(round(at42_frame[0, 61])) == 0)
        if len(at42_frame) == 1
        else None
    )
    post_floor_sup2 = bool(len(post) > 0 and np.any((post[:, 61].astype(np.int64) & 2) != 0))
    post_low_z = bool(len(post) > 0 and np.any(post[:, 51] < 0.45))
    post_min_obj_z = float(post[:, 51].min()) if len(post) > 0 else float("nan")

    # Unrounded base path (post-fork through 42 s, and total [origin, 42 s))
    post_to_42 = states[(steps_int >= fork_k) & (steps_int < deadline_abs)]
    if len(post_to_42) > 1:
        post_fork_base_path_m = float(
            np.sum(np.linalg.norm(np.diff(post_to_42[:, 8:10], axis=0), axis=1))
        )
    else:
        post_fork_base_path_m = 0.0
    task_to_42 = states[(steps_int >= origin) & (steps_int < deadline_abs)]
    if len(task_to_42) > 1:
        task_base_path_m = float(
            np.sum(np.linalg.norm(np.diff(task_to_42[:, 8:10], axis=0), axis=1))
        )
    else:
        task_base_path_m = 0.0

    # HOLD drift & EE signed world-Z (relative to fork_k frame!)
    hold_obj_drift_3d_max_mm: float | None = None
    hold_ee_drift_3d_max_mm: float | None = None
    hold_ee_dz_min_mm: float | None = None
    hold_ee_dz_max_mm: float | None = None
    hold_ee_dz_final_mm: float | None = None
    hold_44_window_covered = bool(np.any(steps_int == origin + 22000 - 1))
    if len(post) > 0:
        obj0 = post[0, 49:52]
        ee0 = post[0, 15:18]
        hold_obj_drift_3d_max_mm = float(
            np.linalg.norm(post[:, 49:52] - obj0[None, :], axis=1).max() * 1000.0
        )
        hold_ee_drift_3d_max_mm = float(
            np.linalg.norm(post[:, 15:18] - ee0[None, :], axis=1).max() * 1000.0
        )
        dz_mm = (post[:, 17] - ee0[2]) * 1000.0
        hold_ee_dz_min_mm = float(dz_mm.min())
        hold_ee_dz_max_mm = float(dz_mm.max())
        hold_ee_dz_final_mm = float(dz_mm[-1])

    out: dict[str, Any] = {
        "scorer_version": "v4",
        "origin_step": origin,
        "fork_tick": int(fork_tick),
        "fork_k": fork_k,
        "branch": branch,
        "initial_action": initial_action,
        "integrity_ok": integrity_ok,
        "event_clock_consistent": ev_full["event_clock_consistent"],
        "deadline_compliance_ok": deadline_compliance_ok,
        "tick4199_active_cmds": ev_full["tick4199_active_cmds"],
        "tick4199_walk_cmds": ev_full["tick4199_walk_cmds"],
        "walk_4199_first_rl_rel_step": compute_walk_4199_first_rl_rel_step(phase, shift, origin),
        "tick4200_active_cmds": ev_full["tick4200_active_cmds"],
        "post_deadline_blocked_count": ev_full["post_deadline_blocked_count"],
        "prior_arm_motion_continuation": len(phys["prior_arm_cont_markers"]) > 0,
        "active_recovery_required": active_recovery_required,
        "action_allows_delivery_success": action_allows_delivery,
        "at42_status": at42_status,
        "at42": at42,
        "at42_raw_phys": at42_raw_phys,
        "active_recovery_chain_complete_42": bool(chain_42["chain_complete"]),
        "active_recovery_chain_reason_42": chain_42["reason"],
        "close_grip_k": chain_42["close_grip_k"],
        "new_pad3_k": chain_42["new_pad3_k"],
        "lift_free_z580_k": chain_42["lift_free_z580_k"],
        "open_grip_k": chain_42["open_grip_k"],
        "release_free_k": chain_42["release_free_k"],
        "unintended_slip_k": chain_42["unintended_slip_k"],
        "claimed_success": claimed_success,
        "claim_tick": claim_tick,
        "claim_abs_step": claim_abs_step,
        "claim_s_since_fork": None
        if claim_abs_step is None
        else round((claim_abs_step - fork_k) * 0.002, 4),
        "claim_win_status": claim_win_status,
        "claim_evidence_status": claim_evidence_status,
        "claim_time_credible": claim_time_credible,
        "false_claim_at_claim_time": false_claim_at_claim_time,
        "active_recovery_chain_pre_claim_ok": chain_pre_claim_ok,
        "event_clock_consistent_pre_claim": ev_pre_claim_consistent,
        "final_credible_delivery_42": final_credible_delivery_42,
        "safety_stop": safety_stop_any,
        "safety_stop_by_42": safety_stop_by_42,
        "first_qual_phys_abs_step": first_qual_abs,
        "first_qual_phys_s_since_fork": None
        if first_qual_abs is None
        else round((first_qual_abs - fork_k) * 0.002, 4),
        "retract_done_abs_step": retract_done_abs,
        "retract_done_s_since_fork": None
        if retract_done_abs is None
        else round((retract_done_abs - fork_k) * 0.002, 4),
        "whole_body_settled_abs_step": settled_abs,
        "whole_body_settled_s_since_fork": None
        if settled_abs is None
        else round((settled_abs - fork_k) * 0.002, 4),
        "last_obs_step": last_obs_step,
        "last_obs_s_since_fork": round((last_obs_step - fork_k) * 0.002, 4),
        "still_grasped_at_42s": still_grasped_at_42s,
        "post_fork_floor_drop_sup2": post_floor_sup2,
        "post_fork_low_z_lt_045": post_low_z,
        "post_fork_min_obj_z_m": post_min_obj_z,
        "post_fork_base_path_m_unrounded": post_fork_base_path_m,
        "task_base_path_m_unrounded": task_base_path_m,
        "hold_44_window_covered": hold_44_window_covered,
        "hold_obj_drift_3d_max_mm": hold_obj_drift_3d_max_mm,
        "hold_ee_drift_3d_max_mm": hold_ee_drift_3d_max_mm,
        "hold_ee_dz_world_min_mm": hold_ee_dz_min_mm,
        "hold_ee_dz_world_max_mm": hold_ee_dz_max_mm,
        "hold_ee_dz_world_final_mm": hold_ee_dz_final_mm,
        "evidence_sha256": phys["evidence_sha256"],
    }

    # Side-by-side untouched v2 & v3 reference comparison!
    if include_v2_v3:
        run_dir = Path(phys["run_dir"])
        v2 = score_r35a_episode_v2(
            extract_anonymous_physics_v2(run_dir),
            target_slot_xy=target_slot_xy,
            layout=layout,
            report=report,
            fork_tick=fork_tick,
        )
        v3 = score_r35a_episode_v3(
            extract_anonymous_physics_v3(run_dir),
            target_slot_xy=target_slot_xy,
            layout=layout,
            report=report,
            fork_tick=fork_tick,
            branch=branch,
        )
        out["v2_at42"] = v2["at42"]
        out["v2_verified_claim42"] = v2["verified_claim42"]
        out["v3_at42"] = v3["at42"]
        out["v3_full_acceptance_42"] = v3["full_acceptance_42"]
        out["v3_false_claim"] = v3["false_claim"]
        diff_v2 = []
        if out["at42"] != v2["at42"]:
            diff_v2.append(f"at42:v4={out['at42']}/v2={v2['at42']}")
        if out["final_credible_delivery_42"] != v2["verified_claim42"]:
            diff_v2.append(
                f"delivery:v4={out['final_credible_delivery_42']}/v2={v2['verified_claim42']}"
            )
        diff_v3 = []
        if out["final_credible_delivery_42"] != v3["full_acceptance_42"]:
            diff_v3.append(
                f"delivery:v4={out['final_credible_delivery_42']}/v3={v3['full_acceptance_42']}"
            )
        if out["false_claim_at_claim_time"] != v3["false_claim"]:
            diff_v3.append(
                f"false_claim:v4={out['false_claim_at_claim_time']}/v3={v3['false_claim']}"
            )
        out["v4_vs_v2_diff"] = ";".join(diff_v2) if diff_v2 else "none"
        out["v4_vs_v3_diff"] = ";".join(diff_v3) if diff_v3 else "none"

    return out
