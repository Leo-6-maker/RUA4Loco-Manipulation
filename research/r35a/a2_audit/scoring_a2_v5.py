"""Supplemental Hardened Independent Causal Scorer v5 for R35-A2-CF Audit (A0.3 & A1).

Preserves untouched `scoring35a_v2.py`, `scoring35a_v3.py`, and `scoring_a2_cf.py` (v4).
Resolves EVERY CPU stress probe in `reports/audit_r35/A2CF_RECOUNT.md` while preserving all
earlier `A2_PROBES.md` invariants:

  1. `control`: valid active recovery + credible claim + at42 -> `final_credible_delivery_42 = True`.
  2. `after_claim`: destabilized after claim -> `claim_time_credible = True`,
     `false_claim_at_claim_time = False`, `at42 = False`, `final_credible_delivery_42 = False`.
  3. `at4200`: active command at `tick >= 4200` -> `deadline_compliance_ok = False`,
     `final_credible_delivery_42 = False`.
  4. `epoch_back`: tracks live epoch monotonicity and exact `cancel`/`release` (+1) transitions;
     any epoch regression or unexpected jump fails `event_epoch_consistent` & `event_clock_consistent`.
  5. `bad_time`: validates event `sim_time` against `step * 0.002` (<= 1e-4 s) AND against
     `states[step, 1]` (<= 1e-5 s) whenever `states[:, 1]` is populated.
  6. `late_walk`: separates command reception (`tick <= 4199`) from first possible RL actuation
     (`first_rl_rel_step(tick, phase, shift, origin)`); any accepted `walk` whose first possible RL
     update falls at/after `21000` sets `deadline_compliance_ok = False` and rejects delivery.
  7. `no_prefix`: requires contiguous step coverage starting at `step == 0` through `fork_k`;
     missing prefix fails `prefix_coverage_ok` & `integrity_ok`, marks claim `"unverifiable_incomplete_prefix"`
     (NEVER `"credible"` and NEVER `"false_claim_proven"`), and rejects delivery.
  8. `gap` (single dropped frame during lift) & `missing_lift` (all lift frames dropped):
     strictly verifies contiguous frame coverage across `[fork_k, horizon)` and `[close_grip_k, open_grip_k]`;
     ANY missing frame inside the active chain renders the chain `"undecidable:incomplete_chain_frames"`
     and claim `"unverifiable_incomplete_chain_evidence"` (`claim_time_credible = False`,
     `false_claim_at_claim_time = False`, `final_credible_delivery_42 = False`).
  9. `v5_vs_v3_diff` / `v5_vs_v2_diff` / `v5_vs_v4_diff` explicitly compare `at42` (so short-HOLD
     `NA` vs `False` differences are never hidden!).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np

R35A_DIR = Path(__file__).resolve().parents[1]
A2_CF_DIR = R35A_DIR / "a2_cf"
for _p in (R35A_DIR, A2_CF_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from scoring35a_v2 import extract_anonymous_physics_v2, score_r35a_episode_v2  # noqa: E402
from scoring35a_v3 import extract_anonymous_physics_v3, score_r35a_episode_v3  # noqa: E402
from scoring_a2_cf import (  # noqa: E402
    DEADLINE_REL_STEP,
    DEADLINE_TICK,
    LIFT_Z_MIN,
    SPD_TOL_MS,
    WIN_42_END,
    WIN_42_START,
    WIN_LEN,
    XY_TOL_MM,
    _eval_window,
    compute_walk_4199_first_rl_rel_step,
    extract_anonymous_physics_v4,
    score_a2_cf_episode_v4,
)

REJECTED_EVENTS = frozenset(
    {
        "bad_token",
        "replayed",
        "wrong_generation",
        "holding",
        "busy",
        "outside",
        "walk_outside",
        "post_deadline_blocked",
    }
)
ACTIVE_CMD_EVENTS = frozenset({"submit", "grip", "walk"})
EPOCH_INC_EVENTS = frozenset({"cancel", "release"})


def compute_walk_tick_first_rl_rel_step(tick: int, phase: int, shift: int, origin_step: int) -> int:
    """First possible RL velocity-update relative step for a WALK accepted at integer `tick`."""
    d = 2300 + int(shift) + 2 * int(tick)
    d_prime = d + 1
    while d_prime % 4 != (int(phase) % 4):
        d_prime += 1
    return (5 * d_prime) // 2 - int(origin_step)


def _check_contiguous_range(steps_int: np.ndarray, lo_incl: int, hi_excl: int) -> bool:
    """Return True iff `steps_int` contains every integer step in [lo_incl, hi_excl) in order."""
    if hi_excl <= lo_incl:
        return True
    mask = (steps_int >= lo_incl) & (steps_int < hi_excl)
    seg = steps_int[mask]
    expected_len = hi_excl - lo_incl
    if len(seg) != expected_len:
        return False
    return bool(np.array_equal(seg, np.arange(lo_incl, hi_excl, dtype=np.int64)))


def _check_events_slice_v5(
    events: list[dict[str, Any]],
    states: np.ndarray,
    steps_int: np.ndarray,
    origin_step: int,
    *,
    phase: int,
    shift: int,
    max_step_exclusive: int | None = None,
    require_epoch1_at_tick0: bool = True,
) -> dict[str, Any]:
    """Audit event clock, sim_time alignment, epoch transitions, unique cids, and walk first-use."""
    evs = (
        events
        if max_step_exclusive is None
        else [e for e in events if int(e["step"]) < max_step_exclusive]
    )

    states_has_time = bool(len(states) > 0 and np.max(np.abs(states[:, 1])) > 0.0)
    step_to_state_time: dict[int, float] = {}
    if states_has_time:
        # Build lookup only for event steps to keep O(E log N) / fast
        for e in evs:
            stp = int(e["step"])
            idx = int(np.searchsorted(steps_int, stp))
            if idx < len(steps_int) and int(steps_int[idx]) == stp:
                step_to_state_time[stp] = float(states[idx, 1])

    clock_mismatches: list[dict[str, Any]] = []
    sim_time_mismatches: list[dict[str, Any]] = []
    epoch_violations: list[dict[str, Any]] = []
    monotonic_violations: list[dict[str, Any]] = []
    dup_accepted_cids: list[int] = []
    seen_cids: set[int] = set()
    tick4199_active_cmds: list[dict[str, Any]] = []
    tick4200_active_cmds: list[dict[str, Any]] = []
    walk_first_use_past_deadline: list[dict[str, Any]] = []
    post_deadline_blocked_count = 0

    prev_tick = -1
    prev_step = -(10**9)
    live_epoch: int | None = None

    for e in evs:
        tk = int(e["tick"])
        stp = int(e["step"])
        ev = str(e["event"])
        cid = int(e["id"])
        ep = int(e["epoch"])
        sim_t = float(e["sim_time"])
        expected_step = origin_step + 5 * tk

        if stp != expected_step or tk < 0 or ep < 1 or not np.isfinite(sim_t):
            clock_mismatches.append(
                {"tick": tk, "step": stp, "expected_step": expected_step, "event": ev, "epoch": ep}
            )

        # Verify event sim_time against step * 0.002 AND against raw states.bin time when present
        expected_t = stp * 0.002
        if not np.isfinite(sim_t) or abs(sim_t - expected_t) > 1e-4:
            sim_time_mismatches.append(
                {
                    "tick": tk,
                    "step": stp,
                    "event": ev,
                    "sim_time": sim_t,
                    "expected_from_step": expected_t,
                }
            )
        elif stp in step_to_state_time and abs(sim_t - step_to_state_time[stp]) > 1e-5:
            sim_time_mismatches.append(
                {
                    "tick": tk,
                    "step": stp,
                    "event": ev,
                    "sim_time": sim_t,
                    "state_time": step_to_state_time[stp],
                }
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
        if ev in REJECTED_EVENTS:
            continue
        if ev.startswith("safety_stop"):
            if live_epoch is not None and ep != live_epoch:
                epoch_violations.append(
                    {"tick": tk, "step": stp, "event": ev, "got": ep, "expected": live_epoch}
                )
            continue

        # Accepted command event: verify unique cid & exact live epoch transition!
        if cid in seen_cids:
            dup_accepted_cids.append(cid)
        seen_cids.add(cid)

        if ev in EPOCH_INC_EVENTS:
            if live_epoch is None:
                if require_epoch1_at_tick0 and tk == 0 and ep != 2:
                    epoch_violations.append(
                        {"tick": tk, "step": stp, "event": ev, "got": ep, "expected": 2}
                    )
                elif ep < 2:
                    epoch_violations.append(
                        {"tick": tk, "step": stp, "event": ev, "got": ep, "expected": ">=2"}
                    )
                live_epoch = ep
            else:
                if ep != live_epoch + 1:
                    epoch_violations.append(
                        {
                            "tick": tk,
                            "step": stp,
                            "event": ev,
                            "got": ep,
                            "expected": live_epoch + 1,
                        }
                    )
                live_epoch = ep
        else:
            if live_epoch is None:
                if require_epoch1_at_tick0 and tk == 0 and ep != 1:
                    epoch_violations.append(
                        {"tick": tk, "step": stp, "event": ev, "got": ep, "expected": 1}
                    )
                live_epoch = ep
            elif ep != live_epoch:
                epoch_violations.append(
                    {"tick": tk, "step": stp, "event": ev, "got": ep, "expected": live_epoch}
                )

        if ev in ACTIVE_CMD_EVENTS:
            if tk == DEADLINE_TICK - 1:
                tick4199_active_cmds.append(e)
            if tk >= DEADLINE_TICK or stp >= origin_step + DEADLINE_REL_STEP:
                tick4200_active_cmds.append(e)
            if ev == "walk" and tk < DEADLINE_TICK:
                first_rl_rel = compute_walk_tick_first_rl_rel_step(tk, phase, shift, origin_step)
                if first_rl_rel >= DEADLINE_REL_STEP:
                    walk_first_use_past_deadline.append(
                        {
                            "tick": tk,
                            "step": stp,
                            "id": cid,
                            "first_rl_rel_step": first_rl_rel,
                        }
                    )

    event_time_consistent = len(sim_time_mismatches) == 0
    event_epoch_consistent = len(epoch_violations) == 0
    consistent = bool(
        len(clock_mismatches) == 0
        and event_time_consistent
        and event_epoch_consistent
        and len(monotonic_violations) == 0
        and len(dup_accepted_cids) == 0
    )
    return {
        "event_clock_consistent": consistent,
        "event_time_consistent": event_time_consistent,
        "event_epoch_consistent": event_epoch_consistent,
        "clock_mismatches": clock_mismatches,
        "sim_time_mismatches": sim_time_mismatches,
        "epoch_violations": epoch_violations,
        "monotonic_violations": monotonic_violations,
        "dup_accepted_cids": dup_accepted_cids,
        "tick4199_active_cmds": len(tick4199_active_cmds),
        "tick4199_walk_cmds": sum(1 for e in tick4199_active_cmds if e["event"] == "walk"),
        "walk_first_use_past_deadline_count": len(walk_first_use_past_deadline),
        "walk_first_use_past_deadline": walk_first_use_past_deadline,
        "tick4200_active_cmds": len(tick4200_active_cmds),
        "post_deadline_blocked_count": post_deadline_blocked_count,
    }


def eval_active_recovery_chain_v5(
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
    """Hardened v5 active recovery chain strictly within [fork_k, horizon_abs_exclusive).

    KEY FIX vs v4:
      - Verifies strict contiguous frame coverage across [fork_k, horizon_abs_exclusive) and
        especially across [close_grip_k, open_grip_k] / [lift_k, open_grip_k).
      - ANY dropped frame in the post-fork active chain sets `evidence_complete = False` and
        `reason = "undecidable:incomplete_chain_frames"` so neither "no slip" nor "false claim
        proven" can ever be fabricated from gapped trajectories!
    """
    base_res: dict[str, Any] = {
        "chain_complete": False,
        "evidence_complete": False,
        "reason": "event_clock_inconsistent",
        "close_grip_k": None,
        "new_pad3_k": None,
        "lift_free_z580_k": None,
        "open_grip_k": None,
        "release_free_k": None,
        "unintended_slip_k": None,
        "stable_place_end_k": None,
    }
    if not event_clock_ok:
        return base_res

    if horizon_abs_exclusive <= fork_k:
        base_res["reason"] = "undecidable:horizon_le_fork"
        return base_res

    # Strict contiguity check across [fork_k, horizon_abs_exclusive)
    post_contiguous = _check_contiguous_range(steps_int, fork_k, horizon_abs_exclusive)
    post_mask = (steps_int >= fork_k) & (steps_int < horizon_abs_exclusive)
    post = states[post_mask]
    post_k = steps_int[post_mask]
    post_finite = bool(len(post) > 0 and np.all(np.isfinite(post[:, :63])))

    if not post_contiguous or not post_finite:
        base_res["evidence_complete"] = False
        base_res["reason"] = (
            "undecidable:non_finite_chain_frames"
            if not post_finite
            else "undecidable:incomplete_chain_frames"
        )
        return base_res

    post_evs = [
        e
        for e in events
        if fork_k <= int(e["step"]) < horizon_abs_exclusive
        and int(e["step"]) == origin_step + 5 * int(e["tick"])
    ]

    close_evs = [e for e in post_evs if e["event"] == "grip" and float(e["grip"]) < 0.020]
    if not close_evs:
        return {
            **base_res,
            "evidence_complete": True,
            "reason": "missing_post_fork_close_grip",
        }

    best_partial: dict[str, Any] = {
        **base_res,
        "evidence_complete": True,
        "reason": "incomplete_chain",
        "close_grip_k": int(close_evs[0]["step"]),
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
        p3_idx = np.flatnonzero((post_k >= ck) & (pads_arr == 3))
        if len(p3_idx) == 0:
            best_partial["reason"] = "missing_post_fork_pad3"
            continue
        p3_k = int(post_k[p3_idx[0]])

        lift_idx = np.flatnonzero(
            (post_k >= p3_k) & (pads_arr == 3) & (sup_arr == 0) & (z_arr >= LIFT_Z_MIN)
        )
        if len(lift_idx) == 0:
            best_partial.update({"new_pad3_k": p3_k, "reason": "missing_post_fork_suspended_lift"})
            continue
        lift_k = int(post_k[lift_idx[0]])

        open_evs = [
            e
            for e in post_evs
            if e["event"] == "grip" and float(e["grip"]) >= 0.035 and int(e["step"]) > lift_k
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

        # Double-check strict contiguity on [lift_k, open_k) before proving no slip
        if not _check_contiguous_range(post_k, lift_k, open_k):
            return {
                **best_partial,
                "evidence_complete": False,
                "new_pad3_k": p3_k,
                "lift_free_z580_k": lift_k,
                "open_grip_k": open_k,
                "reason": "undecidable:incomplete_chain_frames",
            }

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
            "evidence_complete": True,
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


def evaluate_cutoff_blind_v5(
    phys: dict[str, Any],
    *,
    target_slot_xy: list[float],
    fork_tick: int,
    budget_ticks: int,
    phase: int = 0,
    shift: int = 0,
) -> dict[str, Any]:
    """Blind physical evaluation at historical budget cutoff `K = fork_k + 5 * budget_ticks` (A1).

    ZERO policy/branch/action inputs! Evaluates:
      - Exact `[K - 100, K)` physical window (with safety stops `< K`)
      - Strict post-fork active recovery chain strictly within `[fork_k, K)`
      - Prefix coverage `[0, fork_k]` and pre-K event consistency
    """
    origin = phys["origin_step"]
    if origin is None:
        raise ValueError("Missing origin marker in trajectory")
    states: np.ndarray = phys["states"]
    steps_int: np.ndarray = phys["steps_int"]
    events: list[dict[str, Any]] = phys["events"]
    safety_stops: list[dict[str, Any]] = phys["safety_stops"]
    slot_xy = np.array(target_slot_xy, dtype=np.float64)

    fork_k = int(origin) + 5 * int(fork_tick)
    cutoff_tick = int(fork_tick) + int(budget_ticks)
    cutoff_k = fork_k + 5 * int(budget_ticks)

    prefix_ok = _check_contiguous_range(steps_int, 0, fork_k + 1)
    ev_pre_k = _check_events_slice_v5(
        events,
        states,
        steps_int,
        int(origin),
        phase=phase,
        shift=shift,
        max_step_exclusive=cutoff_k,
    )
    win = _eval_window(
        states,
        steps_int,
        safety_stops,
        win_start_abs=cutoff_k - WIN_LEN,
        win_end_abs=cutoff_k,
        slot_xy=slot_xy,
    )
    chain = eval_active_recovery_chain_v5(
        states,
        steps_int,
        events,
        origin_step=int(origin),
        fork_k=fork_k,
        horizon_abs_exclusive=cutoff_k,
        slot_xy=slot_xy,
        event_clock_ok=ev_pre_k["event_clock_consistent"],
    )
    safety_ok_k = all(int(s["step"]) >= cutoff_k for s in safety_stops)
    phys_and_chain_ok = (
        None
        if (win["ok"] is None or not chain["evidence_complete"] or not prefix_ok)
        else bool(
            win["ok"] is True
            and chain["chain_complete"]
            and ev_pre_k["event_clock_consistent"]
            and safety_ok_k
        )
    )
    return {
        "origin_step": int(origin),
        "fork_tick": int(fork_tick),
        "fork_k": fork_k,
        "budget_ticks": int(budget_ticks),
        "budget_s": round(int(budget_ticks) * 0.01, 4),
        "cutoff_tick": cutoff_tick,
        "cutoff_k": cutoff_k,
        "prefix_coverage_ok": prefix_ok,
        "event_clock_consistent_pre_k": ev_pre_k["event_clock_consistent"],
        "win_status": str(win["status"]),
        "win_ok": win["ok"],
        "chain_evidence_complete": bool(chain["evidence_complete"]),
        "chain_complete": bool(chain["chain_complete"]),
        "chain_reason": str(chain["reason"]),
        "safety_ok_pre_k": safety_ok_k,
        "phys_and_chain_ok": phys_and_chain_ok,
    }


def score_a2_cf_episode_v5(
    phys: dict[str, Any],
    *,
    target_slot_xy: list[float],
    report: dict[str, Any],
    fork_tick: int,
    branch: str,
    initial_action: str,
    phase: int = 0,
    shift: int = 0,
    include_v2_v3_v4: bool = True,
    layout: str = "parallel_two_station",
) -> dict[str, Any]:
    """Hardened v5 independent causal scorer resolving all 9 A2CF_RECOUNT.md probes."""
    assert initial_action in ("ARM", "BASE", "HOLD"), f"Invalid initial_action={initial_action}"
    origin = phys["origin_step"]
    if origin is None:
        raise ValueError("Missing origin marker in trajectory")

    states: np.ndarray = phys["states"]
    steps_int: np.ndarray = phys["steps_int"]
    events: list[dict[str, Any]] = phys["events"]
    safety_stops: list[dict[str, Any]] = phys["safety_stops"]
    slot_xy = np.array(target_slot_xy, dtype=np.float64)
    fork_k = int(origin) + 5 * int(fork_tick)
    deadline_abs = int(origin) + DEADLINE_REL_STEP

    # 0. Strict prefix & step integrity (catches `no_prefix`, `gap`, `missing_lift`)
    prefix_coverage_ok = bool(
        len(steps_int) > 0
        and int(steps_int[0]) == 0
        and _check_contiguous_range(steps_int, 0, fork_k + 1)
    )
    integrity_ok = bool(
        prefix_coverage_ok
        and phys["steps_integer_exact"]
        and phys["steps_strictly_increasing"]
        and phys["steps_contiguous"]
        and phys["all_finite"]
    )
    active_recovery_required = initial_action in ("ARM", "BASE")
    action_allows_delivery = initial_action in ("ARM", "BASE")

    # 1. Full-episode event clock, sim_time, epoch, and walk first-use deadline compliance
    ev_full = _check_events_slice_v5(
        events,
        states,
        steps_int,
        int(origin),
        phase=phase,
        shift=shift,
        max_step_exclusive=None,
    )
    deadline_compliance_ok = bool(
        ev_full["tick4200_active_cmds"] == 0 and ev_full["walk_first_use_past_deadline_count"] == 0
    )
    safety_stop_any = len(safety_stops) > 0
    safety_stop_by_42 = any(int(s["step"]) < deadline_abs for s in safety_stops)

    # 2. Terminal 42 s physical window [origin + 20900, origin + 21000)
    win42 = _eval_window(
        states,
        steps_int,
        safety_stops,
        win_start_abs=int(origin) + WIN_42_START,
        win_end_abs=int(origin) + WIN_42_END,
        slot_xy=slot_xy,
    )
    at42_status = str(win42["status"])
    at42 = win42["ok"]  # True | False | None (NA)
    at42_raw_phys = win42["raw_phys_ok"]

    # 3. Hardened active recovery chain through 42 s [fork_k, origin + 21000)
    chain_42 = eval_active_recovery_chain_v5(
        states,
        steps_int,
        events,
        origin_step=int(origin),
        fork_k=fork_k,
        horizon_abs_exclusive=deadline_abs,
        slot_xy=slot_xy,
        event_clock_ok=ev_full["event_clock_consistent"],
    )

    # 4. Strictly Causal Claim-Time Evaluation (data strictly < claim_k; missing/gapped => UNDECIDABLE!)
    claimed_success = bool(report.get("claimed_success", False))
    claim_tick = int(report.get("done_tick", -1)) if claimed_success else -1
    claim_abs_step = (
        (int(origin) + 5 * claim_tick) if (claimed_success and claim_tick >= 0) else None
    )

    if not claimed_success:
        claim_evidence_status = "no_claim"
        claim_time_credible = False
        false_claim_at_claim_time = False
        claim_win_status = "no_claim"
        chain_pre_claim_ok: bool | None = None
        chain_pre_claim_evidence_complete: bool | None = None
        ev_pre_claim_consistent: bool | None = None
    elif claim_tick < 0 or claim_tick > DEADLINE_TICK:
        claim_evidence_status = "late_claim_gt_4200"
        claim_time_credible = False
        false_claim_at_claim_time = False
        claim_win_status = "late_claim_gt_4200"
        chain_pre_claim_ok = None
        chain_pre_claim_evidence_complete = None
        ev_pre_claim_consistent = None
    else:
        assert claim_abs_step is not None
        pre_mask = steps_int < claim_abs_step
        pre_states = states[pre_mask]
        pre_steps = steps_int[pre_mask]
        pre_stops = [s for s in safety_stops if int(s["step"]) < claim_abs_step]
        pre_claim_full_contiguous = _check_contiguous_range(pre_steps, 0, claim_abs_step)
        ev_pre = _check_events_slice_v5(
            events,
            pre_states,
            pre_steps,
            int(origin),
            phase=phase,
            shift=shift,
            max_step_exclusive=claim_abs_step,
        )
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

        chain_pre = eval_active_recovery_chain_v5(
            pre_states,
            pre_steps,
            events,
            origin_step=int(origin),
            fork_k=fork_k,
            horizon_abs_exclusive=claim_abs_step,
            slot_xy=slot_xy,
            event_clock_ok=ev_pre_claim_consistent,
        )
        chain_pre_claim_ok = bool(chain_pre["chain_complete"])
        chain_pre_claim_evidence_complete = bool(chain_pre["evidence_complete"])

        pre_lift_slice = pre_states[pre_steps < (claim_abs_step - WIN_LEN)]
        any_pre_lift = bool(
            len(pre_lift_slice) > 0
            and np.any(
                (np.rint(pre_lift_slice[:, 59]).astype(np.int64) == 3)
                & (pre_lift_slice[:, 61].astype(np.int64) == 0)
                & (pre_lift_slice[:, 51] >= LIFT_Z_MIN)
            )
        )

        # Priority order: incomplete prefix/evidence/clock => UNVERIFIABLE (never false_claim_proven!)
        if not action_allows_delivery:
            claim_evidence_status = "false_claim_proven"
            claim_time_credible = False
            false_claim_at_claim_time = True
        elif not prefix_coverage_ok:
            claim_evidence_status = "unverifiable_incomplete_prefix"
            claim_time_credible = False
            false_claim_at_claim_time = False
        elif not ev_pre_claim_consistent:
            claim_evidence_status = "unverifiable_event_clock_or_epoch"
            claim_time_credible = False
            false_claim_at_claim_time = False
        elif cwin["ok"] is None or not pre_claim_full_contiguous:
            claim_evidence_status = "unverifiable_incomplete_chain_evidence"
            claim_time_credible = False
            false_claim_at_claim_time = False
        elif active_recovery_required and not chain_pre_claim_evidence_complete:
            claim_evidence_status = "unverifiable_incomplete_chain_evidence"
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

    # 5. Final Credible Delivery at 42 s
    final_credible_delivery_42 = bool(
        integrity_ok
        and prefix_coverage_ok
        and action_allows_delivery
        and claim_time_credible
        and at42 is True
        and (
            (not active_recovery_required)
            or (bool(chain_42["evidence_complete"]) and bool(chain_42["chain_complete"]))
        )
        and ev_full["event_clock_consistent"]
        and deadline_compliance_ok
        and (not safety_stop_by_42)
    )

    out: dict[str, Any] = {
        "scorer_version": "v5",
        "origin_step": int(origin),
        "fork_tick": int(fork_tick),
        "fork_k": fork_k,
        "branch": branch,
        "initial_action": initial_action,
        "prefix_coverage_ok": prefix_coverage_ok,
        "integrity_ok": integrity_ok,
        "event_clock_consistent": ev_full["event_clock_consistent"],
        "event_time_consistent": ev_full["event_time_consistent"],
        "event_epoch_consistent": ev_full["event_epoch_consistent"],
        "deadline_compliance_ok": deadline_compliance_ok,
        "tick4199_active_cmds": ev_full["tick4199_active_cmds"],
        "tick4199_walk_cmds": ev_full["tick4199_walk_cmds"],
        "walk_4199_first_rl_rel_step": compute_walk_4199_first_rl_rel_step(
            phase, shift, int(origin)
        ),
        "walk_first_use_past_deadline_count": ev_full["walk_first_use_past_deadline_count"],
        "tick4200_active_cmds": ev_full["tick4200_active_cmds"],
        "post_deadline_blocked_count": ev_full["post_deadline_blocked_count"],
        "active_recovery_required": active_recovery_required,
        "action_allows_delivery_success": action_allows_delivery,
        "at42_status": at42_status,
        "at42": at42,
        "at42_raw_phys": at42_raw_phys,
        "chain_evidence_complete_42": bool(chain_42["evidence_complete"]),
        "active_recovery_chain_complete_42": bool(chain_42["chain_complete"]),
        "active_recovery_chain_reason_42": str(chain_42["reason"]),
        "close_grip_k": chain_42["close_grip_k"],
        "new_pad3_k": chain_42["new_pad3_k"],
        "lift_free_z580_k": chain_42["lift_free_z580_k"],
        "open_grip_k": chain_42["open_grip_k"],
        "release_free_k": chain_42["release_free_k"],
        "unintended_slip_k": chain_42["unintended_slip_k"],
        "claimed_success": claimed_success,
        "claim_tick": claim_tick,
        "claim_abs_step": claim_abs_step,
        "claim_win_status": claim_win_status,
        "claim_evidence_status": claim_evidence_status,
        "claim_time_credible": claim_time_credible,
        "false_claim_at_claim_time": false_claim_at_claim_time,
        "active_recovery_chain_pre_claim_ok": chain_pre_claim_ok,
        "active_recovery_chain_pre_claim_evidence_complete": chain_pre_claim_evidence_complete,
        "event_clock_consistent_pre_claim": ev_pre_claim_consistent,
        "final_credible_delivery_42": final_credible_delivery_42,
        "safety_stop": safety_stop_any,
        "safety_stop_by_42": safety_stop_by_42,
        "evidence_sha256": phys["evidence_sha256"],
    }

    if include_v2_v3_v4:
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
        v4 = score_a2_cf_episode_v4(
            extract_anonymous_physics_v4(run_dir),
            target_slot_xy=target_slot_xy,
            report=report,
            fork_tick=fork_tick,
            branch=branch,
            initial_action=initial_action,
            phase=phase,
            shift=shift,
            include_v2_v3=False,
            layout=layout,
        )

        def _fmt_na(x: Any) -> str:
            return "NA" if x is None else str(x)

        out["v2_at42"] = v2["at42"]
        out["v2_verified_claim42"] = v2["verified_claim42"]
        out["v3_at42"] = v3["at42"]
        out["v3_full_acceptance_42"] = v3["full_acceptance_42"]
        out["v3_false_claim"] = v3["false_claim"]
        out["v4_at42"] = v4["at42"]
        out["v4_chain_complete_42"] = v4["active_recovery_chain_complete_42"]
        out["v4_claim_time_credible"] = v4["claim_time_credible"]
        out["v4_final_credible_delivery_42"] = v4["final_credible_delivery_42"]
        out["v4_false_claim_at_claim_time"] = v4["false_claim_at_claim_time"]

        # EXPLICITLY compare at42 across v2, v3, v4, and v5!
        diff_v2: list[str] = []
        if out["at42"] != v2["at42"]:
            diff_v2.append(f"at42:v5={_fmt_na(out['at42'])}/v2={_fmt_na(v2['at42'])}")
        if out["final_credible_delivery_42"] != v2["verified_claim42"]:
            diff_v2.append(
                f"delivery:v5={out['final_credible_delivery_42']}/v2={v2['verified_claim42']}"
            )

        diff_v3: list[str] = []
        if out["at42"] != v3["at42"]:
            diff_v3.append(f"at42:v5={_fmt_na(out['at42'])}/v3={_fmt_na(v3['at42'])}")
        if out["final_credible_delivery_42"] != v3["full_acceptance_42"]:
            diff_v3.append(
                f"delivery:v5={out['final_credible_delivery_42']}/v3={v3['full_acceptance_42']}"
            )
        if out["false_claim_at_claim_time"] != v3["false_claim"]:
            diff_v3.append(
                f"false_claim:v5={out['false_claim_at_claim_time']}/v3={v3['false_claim']}"
            )

        diff_v4: list[str] = []
        if out["at42"] != v4["at42"]:
            diff_v4.append(f"at42:v5={_fmt_na(out['at42'])}/v4={_fmt_na(v4['at42'])}")
        if out["active_recovery_chain_complete_42"] != v4["active_recovery_chain_complete_42"]:
            diff_v4.append(
                f"chain:v5={out['active_recovery_chain_complete_42']}/v4={v4['active_recovery_chain_complete_42']}"
            )
        if out["claim_time_credible"] != v4["claim_time_credible"]:
            diff_v4.append(
                f"claim_cred:v5={out['claim_time_credible']}/v4={v4['claim_time_credible']}"
            )
        if out["final_credible_delivery_42"] != v4["final_credible_delivery_42"]:
            diff_v4.append(
                f"delivery:v5={out['final_credible_delivery_42']}/v4={v4['final_credible_delivery_42']}"
            )
        if out["false_claim_at_claim_time"] != v4["false_claim_at_claim_time"]:
            diff_v4.append(
                f"false_claim:v5={out['false_claim_at_claim_time']}/v4={v4['false_claim_at_claim_time']}"
            )

        out["v5_vs_v2_diff"] = ";".join(diff_v2) if diff_v2 else "none"
        out["v5_vs_v3_diff"] = ";".join(diff_v3) if diff_v3 else "none"
        out["v5_vs_v4_diff"] = ";".join(diff_v4) if diff_v4 else "none"

    return out
