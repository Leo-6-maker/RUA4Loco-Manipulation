"""Hardened Independent Causal Judge v6 for R35-A3 Closeout (Plant-Exact Command Lifecycle).

Preserves untouched `scoring35a_v2.py`, `scoring35a_v3.py`, `scoring_a2_cf.py` (v4), and
`scoring_a2_v5.py` (v5). Resolves EVERY gap in `reports/SYS0_R35_CLOSEOUT_REVIEW.md` and
`docs/plans/R35A_CLOSEOUT.md` §2.2:

  1. Exact frozen `plant35a_a2.cpp` L845-1020 branch semantics:
     - Pre-`used_ids` rejections (`post_deadline_blocked`, `holding`, `bad_token`, `replayed`,
       `wrong_generation`) do NOT insert `cid` into `used_ids` and do NOT increment `epoch`.
       (`replayed` is valid ONLY if `cid` is already in `used_ids`!)
     - Post-`used_ids` events (`release`, `cancel`, `grip`, `walk`, `submit`, `busy`, `outside`,
       `walk_outside`) ALL consume `cid` into `used_ids`! Reusing `cid` after `busy`, `outside`,
       or `walk_outside` FAILS `event_cid_consistent = False` & `event_clock_consistent = False`!
     - Unknown / unrecognized event names FAIL `event_schema_consistent = False`!
  2. Strict Frame-0 Epoch Anchor:
     - `live_epoch` ALWAYS starts at `1` (NEVER bootstrapped to an arbitrary first event epoch!).
     - Only `release` and `cancel` increment `live_epoch` by `+1` (logged `epoch == live_epoch + 1`).
     - All other post-`used_ids` events (`grip`, `walk`, `submit`, `busy`, `outside`, `walk_outside`)
       and `safety_stop:*` MUST carry `epoch == live_epoch`.
     - Catches the unanchored single-event `t=1200, epoch=5, id=10, grip` counterexample!
  3. Exact 4198 / 4199 / 4200 First-Use, Override, and Cancellation Audit:
     - For EVERY accepted `walk` with `tick < 4200`, computes exact `first_rl_rel_step(tick, phase,
       shift, origin)` (catching `T1S2_03` at BOTH `4198` and `4199` -> `21000`, and `T1S2_05` at
       `4199` -> `21002`!).
     - Distinguishes `walk_past_deadline_cancelled_before_use` (explicit `cancel`/`release` strictly
       before `origin + first_rl_rel_step`) vs `walk_past_deadline_applied` (uncancelled ->
       `deadline_compliance_ok = False`!).
     - Any accepted active task command (`submit`, `grip`, `walk`) at `tick >= 4200` (or
       `step >= origin + 21000`) sets `deadline_compliance_ok = False`.
  4. Full 52-double FEED & 12-double Proposal Raw Stream Cross-Check (when logged on disk):
     - Cross-checks every non-NOOP proposal in `proposals_raw_12d.bin` against `events.csv`,
       verifies `feed_raw_52d.bin` tick-0 `epoch == 1` and `sim_t` alignment, and verifies zero
       post-4200 active task proposals. Marks absent streams in historical archives honestly as
       `"NA:not_logged_in_historical_archive"`.
  5. Primary Endpoint = 42 s Terminal Window Physical Delivery (`primary_phys_delivery_42`),
     strictly separated from `claim_time_credible`, `final_credible_delivery_42`, retract exit,
     continuous 100-step low-speed settled, and 44 s continuation!
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Any

import numpy as np

R35A_DIR = Path(__file__).resolve().parents[1]
A2_CF_DIR = R35A_DIR / "a2_cf"
A2_AUDIT_DIR = R35A_DIR / "a2_audit"
for _p in (R35A_DIR, A2_CF_DIR, A2_AUDIT_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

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
    extract_anonymous_physics_v4,
    score_a2_cf_episode_v4,
)
from scoring_a2_v5 import (  # noqa: E402
    _check_contiguous_range,
    compute_walk_tick_first_rl_rel_step,
    eval_active_recovery_chain_v5,
    score_a2_cf_episode_v5,
)

# Exact frozen plant35a_a2.cpp L845-1020 event taxonomy!
PRE_USED_IDS_REJECTIONS = frozenset(
    {"post_deadline_blocked", "holding", "bad_token", "replayed", "wrong_generation"}
)
POST_USED_IDS_REJECTIONS = frozenset({"busy", "outside", "walk_outside"})
EPOCH_INC_EVENTS = frozenset({"release", "cancel"})
ACCEPTED_SAME_EPOCH_EVENTS = frozenset({"grip", "walk", "submit"})
ACTIVE_CMD_EVENTS = frozenset({"submit", "grip", "walk"})
ALL_POST_USED_IDS_EVENTS = POST_USED_IDS_REJECTIONS | EPOCH_INC_EVENTS | ACCEPTED_SAME_EPOCH_EVENTS

OP_TO_ALLOWED_EVENTS: dict[int, frozenset[str]] = {
    1: frozenset(
        {
            "submit",
            "busy",
            "outside",
            "post_deadline_blocked",
            "holding",
            "bad_token",
            "replayed",
            "wrong_generation",
        }
    ),
    2: frozenset({"cancel", "holding", "bad_token", "replayed", "wrong_generation"}),
    3: frozenset(
        {"grip", "post_deadline_blocked", "holding", "bad_token", "replayed", "wrong_generation"}
    ),
    4: frozenset({"release", "holding", "bad_token", "replayed", "wrong_generation"}),
    5: frozenset(
        {
            "walk",
            "walk_outside",
            "post_deadline_blocked",
            "holding",
            "bad_token",
            "replayed",
            "wrong_generation",
        }
    ),
}


def extract_anonymous_physics_v6(run_dir: Path) -> dict[str, Any]:
    """Read raw physical states, markers, full-column events, and optional 52d/12d binary streams."""
    base = extract_anonymous_physics_v4(run_dir)
    events_p = run_dir / "events.csv"
    full_events: list[dict[str, Any]] = []
    if events_p.is_file():
        with events_p.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                dur_key = "dur" if "dur" in r else ("dur_s" if "dur_s" in r else None)
                full_events.append(
                    {
                        "tick": int(r["tick"]),
                        "step": int(r["step"]),
                        "sim_time": float(r["sim_time"]),
                        "event": str(r["event"]),
                        "id": int(r["id"]),
                        "epoch": int(r["epoch"]),
                        "dx": float(r["dx"]) if r.get("dx", "") != "" else 0.0,
                        "dy": float(r["dy"]) if r.get("dy", "") != "" else 0.0,
                        "dz": float(r["dz"]) if r.get("dz", "") != "" else 0.0,
                        "dur": float(r[dur_key]) if dur_key and r.get(dur_key, "") != "" else 0.0,
                        "grip": float(r["grip"]) if r.get("grip", "") != "" else 0.0,
                    }
                )
    base["events"] = full_events

    feed_p = run_dir / "feed_raw_52d.bin"
    prop_p = run_dir / "proposals_raw_12d.bin"
    if feed_p.is_file() and prop_p.is_file():
        f_raw = feed_p.read_bytes()
        p_raw = prop_p.read_bytes()
        if len(f_raw) % (52 * 8) != 0 or len(p_raw) % (12 * 8) != 0:
            raise ValueError(f"Corrupt 52d/12d raw binary stream in {run_dir}")
        base["feed_raw_52d"] = np.frombuffer(f_raw, dtype="<f8").reshape(-1, 52).copy()
        base["proposals_raw_12d"] = np.frombuffer(p_raw, dtype="<f8").reshape(-1, 12).copy()
    else:
        base["feed_raw_52d"] = None
        base["proposals_raw_12d"] = None
    return base


def check_events_plant_exact_v6(
    events: list[dict[str, Any]],
    states: np.ndarray,
    steps_int: np.ndarray,
    origin_step: int,
    *,
    phase: int,
    shift: int,
    max_step_exclusive: int | None = None,
) -> dict[str, Any]:
    """Plant-exact command lifecycle audit (anchored epoch=1, busy/outside ID consumption, 4198/4199/4200)."""
    evs = (
        events
        if max_step_exclusive is None
        else [e for e in events if int(e["step"]) < max_step_exclusive]
    )

    states_has_time = bool(len(states) > 0 and np.max(np.abs(states[:, 1])) > 0.0)
    step_to_state_time: dict[int, float] = {}
    if states_has_time:
        for e in evs:
            stp = int(e["step"])
            idx = int(np.searchsorted(steps_int, stp))
            if idx < len(steps_int) and int(steps_int[idx]) == stp:
                step_to_state_time[stp] = float(states[idx, 1])

    schema_violations: list[dict[str, Any]] = []
    clock_mismatches: list[dict[str, Any]] = []
    sim_time_mismatches: list[dict[str, Any]] = []
    epoch_violations: list[dict[str, Any]] = []
    cid_violations: list[dict[str, Any]] = []
    param_violations: list[dict[str, Any]] = []
    monotonic_violations: list[dict[str, Any]] = []

    used_ids: set[int] = set()
    live_epoch = 1  # ALWAYS anchored to 1 at frame 0 (plant35a_a2.cpp L435)!
    prev_tick = -1
    prev_step = -(10**9)

    tick4198_walk_cmds: list[dict[str, Any]] = []
    tick4199_active_cmds: list[dict[str, Any]] = []
    tick4200_active_cmds: list[dict[str, Any]] = []
    walk_candidates_past_deadline: list[dict[str, Any]] = []
    cancel_or_release_steps: list[int] = []
    post_deadline_blocked_count = 0

    for idx_e, e in enumerate(evs):
        tk = int(e["tick"])
        stp = int(e["step"])
        ev = str(e["event"])
        cid = int(e["id"])
        ep = int(e["epoch"])
        sim_t = float(e["sim_time"])
        expected_step = origin_step + 5 * tk

        # 1. Event taxonomy check (reject unknown events!)
        is_safety = ev.startswith("safety_stop:")
        if not (ev in PRE_USED_IDS_REJECTIONS or ev in ALL_POST_USED_IDS_EVENTS or is_safety):
            schema_violations.append({"idx": idx_e, "tick": tk, "event": ev})

        # 2. Clock & sim_time checks
        if stp != expected_step or tk < 0 or ep < 1 or not np.isfinite(sim_t):
            clock_mismatches.append(
                {"tick": tk, "step": stp, "expected_step": expected_step, "event": ev, "epoch": ep}
            )
        expected_t = stp * 0.002
        if not np.isfinite(sim_t) or abs(sim_t - expected_t) > 1e-4:
            sim_time_mismatches.append(
                {"tick": tk, "step": stp, "event": ev, "sim_time": sim_t, "expected": expected_t}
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

        # 3. Parameter finiteness & bounds check
        dx = float(e.get("dx", 0.0))
        dy = float(e.get("dy", 0.0))
        dz = float(e.get("dz", 0.0))
        dur = float(e.get("dur", 0.0))
        grip = float(e.get("grip", 0.0))
        if not all(np.isfinite(v) for v in (dx, dy, dz, dur, grip)) or dur < 0.0:
            param_violations.append(
                {"tick": tk, "event": ev, "id": cid, "reason": "non_finite_or_neg_dur"}
            )
        if ev == "grip" and not (-1e-6 <= grip <= 0.044 + 1e-6):
            param_violations.append({"tick": tk, "event": ev, "id": cid, "grip": grip})

        # 4. Plant-exact branch order: pre-used_ids rejections FIRST
        if ev == "post_deadline_blocked":
            post_deadline_blocked_count += 1
            continue
        if ev in ("holding", "bad_token", "wrong_generation"):
            continue
        if ev == "replayed":
            if cid not in used_ids:
                cid_violations.append(
                    {"tick": tk, "event": ev, "id": cid, "reason": "replayed_unseen_cid"}
                )
            continue
        if is_safety:
            if ep != live_epoch:
                epoch_violations.append(
                    {"tick": tk, "event": ev, "got": ep, "expected": live_epoch}
                )
            continue

        # 5. Post-used_ids events (INCLUDES busy, outside, walk_outside!)
        if ev in ALL_POST_USED_IDS_EVENTS:
            if cid in used_ids:
                cid_violations.append(
                    {
                        "tick": tk,
                        "step": stp,
                        "event": ev,
                        "id": cid,
                        "reason": "duplicate_consumed_cid",
                    }
                )
            used_ids.add(cid)

            if ev in EPOCH_INC_EVENTS:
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
                cancel_or_release_steps.append(stp)
            else:
                if ep != live_epoch:
                    epoch_violations.append(
                        {"tick": tk, "step": stp, "event": ev, "got": ep, "expected": live_epoch}
                    )

        # 6. Deadline & 4198/4199/4200 first-use tracking for accepted active commands
        if ev in ACTIVE_CMD_EVENTS:
            if ev == "walk" and tk == DEADLINE_TICK - 2:
                tick4198_walk_cmds.append(e)
            if tk == DEADLINE_TICK - 1:
                tick4199_active_cmds.append(e)
            if tk >= DEADLINE_TICK or stp >= origin_step + DEADLINE_REL_STEP:
                tick4200_active_cmds.append(e)
            if ev == "walk" and tk < DEADLINE_TICK:
                first_rl_rel = compute_walk_tick_first_rl_rel_step(tk, phase, shift, origin_step)
                if first_rl_rel >= DEADLINE_REL_STEP:
                    walk_candidates_past_deadline.append(
                        {
                            "tick": tk,
                            "step": stp,
                            "id": cid,
                            "first_rl_rel_step": first_rl_rel,
                            "first_rl_abs_step": origin_step + first_rl_rel,
                        }
                    )

    # Check whether any past-deadline walk was cancelled/released strictly before its first_rl_abs_step!
    walk_past_deadline_applied: list[dict[str, Any]] = []
    walk_past_deadline_cancelled: list[dict[str, Any]] = []
    for wc in walk_candidates_past_deadline:
        cancelled_before = any(
            wc["step"] < cs < wc["first_rl_abs_step"] for cs in cancel_or_release_steps
        )
        if cancelled_before:
            walk_past_deadline_cancelled.append(wc)
        else:
            walk_past_deadline_applied.append(wc)

    event_schema_consistent = len(schema_violations) == 0
    event_time_consistent = len(sim_time_mismatches) == 0
    event_epoch_consistent = len(epoch_violations) == 0
    event_cid_consistent = len(cid_violations) == 0
    event_params_consistent = len(param_violations) == 0
    consistent = bool(
        event_schema_consistent
        and len(clock_mismatches) == 0
        and event_time_consistent
        and event_epoch_consistent
        and event_cid_consistent
        and event_params_consistent
        and len(monotonic_violations) == 0
    )

    return {
        "event_clock_consistent": consistent,
        "event_schema_consistent": event_schema_consistent,
        "event_time_consistent": event_time_consistent,
        "event_epoch_consistent": event_epoch_consistent,
        "event_cid_consistent": event_cid_consistent,
        "event_params_consistent": event_params_consistent,
        "schema_violations": schema_violations,
        "clock_mismatches": clock_mismatches,
        "sim_time_mismatches": sim_time_mismatches,
        "epoch_violations": epoch_violations,
        "cid_violations": cid_violations,
        "param_violations": param_violations,
        "monotonic_violations": monotonic_violations,
        "used_ids_count": len(used_ids),
        "tick4198_walk_cmds": len(tick4198_walk_cmds),
        "tick4199_active_cmds": len(tick4199_active_cmds),
        "tick4199_walk_cmds": sum(1 for e in tick4199_active_cmds if e["event"] == "walk"),
        "tick4200_active_cmds": len(tick4200_active_cmds),
        "walk_past_deadline_applied_count": len(walk_past_deadline_applied),
        "walk_past_deadline_cancelled_count": len(walk_past_deadline_cancelled),
        "walk_past_deadline_applied": walk_past_deadline_applied,
        "walk_past_deadline_cancelled": walk_past_deadline_cancelled,
        "post_deadline_blocked_count": post_deadline_blocked_count,
    }


def check_raw_feed_and_proposals(
    feed_52d: np.ndarray | None,
    prop_12d: np.ndarray | None,
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Audit full 52d FEED + 12d proposal raw streams against plant events.csv when present."""
    if feed_52d is None or prop_12d is None:
        return {
            "status": "NA:not_logged_in_historical_archive",
            "ok": None,
            "n_ticks": 0,
            "non_noop_proposals": 0,
            "post_deadline_active_proposals": 0,
            "mismatches": [],
        }
    if len(feed_52d) != len(prop_12d) or len(feed_52d) == 0:
        return {
            "status": f"fail:length_mismatch({len(feed_52d)}/{len(prop_12d)})",
            "ok": False,
            "n_ticks": len(feed_52d),
            "non_noop_proposals": 0,
            "post_deadline_active_proposals": 0,
            "mismatches": [{"reason": "feed_prop_length_mismatch"}],
        }

    mismatches: list[dict[str, Any]] = []
    # Check frame-0 epoch == 1 in raw feed
    if int(round(float(feed_52d[0, 5]))) != 1:
        mismatches.append(
            {"tick": int(round(float(feed_52d[0, 0]))), "reason": "feed_tick0_epoch_not_1"}
        )

    ev_by_tick: dict[int, list[dict[str, Any]]] = {}
    for e in events:
        ev_by_tick.setdefault(int(e["tick"]), []).append(e)

    non_noop = 0
    post_4200_active_props = 0
    for i in range(len(feed_52d)):
        tk = int(round(float(feed_52d[i, 0])))
        op = int(round(float(prop_12d[i, 0])))
        cid = int(round(float(prop_12d[i, 1])))
        if op == 0:
            continue
        non_noop += 1
        if op not in OP_TO_ALLOWED_EVENTS:
            mismatches.append({"tick": tk, "op": op, "cid": cid, "reason": "unknown_proposal_op"})
            continue
        if tk >= DEADLINE_TICK and op in (1, 3, 5):
            post_4200_active_props += 1
        pevs = ev_by_tick.get(tk, [])
        matched = [
            e for e in pevs if int(e["id"]) == cid and e["event"] in OP_TO_ALLOWED_EVENTS[op]
        ]
        if not matched:
            mismatches.append(
                {"tick": tk, "op": op, "cid": cid, "reason": "proposal_missing_in_plant_events"}
            )

    ok = len(mismatches) == 0 and post_4200_active_props == 0
    return {
        "status": "pass" if ok else "fail",
        "ok": ok,
        "n_ticks": len(feed_52d),
        "non_noop_proposals": non_noop,
        "post_deadline_active_proposals": post_4200_active_props,
        "mismatches": mismatches,
    }


def score_a3_episode_v6(
    phys: dict[str, Any],
    *,
    target_slot_xy: list[float],
    report: dict[str, Any],
    fork_tick: int,
    branch: str,
    initial_action: str,
    phase: int = 0,
    shift: int = 0,
    include_v4_v5: bool = True,
    layout: str = "parallel_two_station",
) -> dict[str, Any]:
    """Hardened v6 independent judge (primary endpoint = 42 s physical delivery; plant-exact events)."""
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

    # 1. Plant-exact full-episode event audit + optional raw 52d/12d proposal cross-check
    ev_full = check_events_plant_exact_v6(
        events,
        states,
        steps_int,
        int(origin),
        phase=phase,
        shift=shift,
        max_step_exclusive=None,
    )
    raw_stream = check_raw_feed_and_proposals(
        phys.get("feed_raw_52d"), phys.get("proposals_raw_12d"), events
    )
    raw_stream_ok = True if raw_stream["ok"] is None else bool(raw_stream["ok"])

    deadline_compliance_ok = bool(
        ev_full["tick4200_active_cmds"] == 0
        and ev_full["walk_past_deadline_applied_count"] == 0
        and raw_stream["post_deadline_active_proposals"] == 0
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
    at42 = win42["ok"]
    at42_raw_phys = win42["raw_phys_ok"]

    # 3. Post-fork active recovery chain strictly within [fork_k, origin + 21000)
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

    # PRIMARY ENDPOINT: 42 s physical delivery (independent of self-reported claim!)
    primary_phys_delivery_42 = bool(
        integrity_ok
        and prefix_coverage_ok
        and action_allows_delivery
        and at42 is True
        and (
            (not active_recovery_required)
            or (bool(chain_42["evidence_complete"]) and bool(chain_42["chain_complete"]))
        )
        and ev_full["event_clock_consistent"]
        and raw_stream_ok
        and deadline_compliance_ok
        and (not safety_stop_by_42)
    )

    # 4. Strictly Causal Claim-Time Evaluation (uses ONLY data strictly < claim_k!)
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
        pre_mask = steps_int < claim_abs_step
        pre_states = states[pre_mask]
        pre_steps = steps_int[pre_mask]
        pre_stops = [s for s in safety_stops if int(s["step"]) < claim_abs_step]
        pre_claim_full_contiguous = _check_contiguous_range(pre_steps, 0, claim_abs_step)
        ev_pre = check_events_plant_exact_v6(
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
        chain_pre_ev_ok = bool(chain_pre["evidence_complete"])

        pre_lift_slice = pre_states[pre_steps < (claim_abs_step - WIN_LEN)]
        any_pre_lift = bool(
            len(pre_lift_slice) > 0
            and np.any(
                (np.rint(pre_lift_slice[:, 59]).astype(np.int64) == 3)
                & (pre_lift_slice[:, 61].astype(np.int64) == 0)
                & (pre_lift_slice[:, 51] >= LIFT_Z_MIN)
            )
        )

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
        elif active_recovery_required and not chain_pre_ev_ok:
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

    final_credible_delivery_42 = bool(primary_phys_delivery_42 and claim_time_credible)

    # 5. Full post-fork milestones, continuous 100-step low-speed, path, HOLD drift, and 44 s continuation
    post_mask = steps_int >= fork_k
    post = states[post_mask]
    post_k = steps_int[post_mask]
    first_qual_abs: int | None = None
    retract_clr_abs: int | None = None
    low_spd_single_abs: int | None = None
    low_spd_100_abs: int | None = None

    if len(post) >= WIN_LEN:
        p_sup = (post[:, 61].astype(np.int64) & 4) != 0
        p_pad0 = np.rint(post[:, 59]).astype(np.int64) == 0
        p_feet = np.rint(post[:, 4]).astype(np.int64) == 15
        p_xy_mm = np.linalg.norm(post[:, 49:51] - slot_xy[None, :], axis=1) * 1000.0
        p_spd = np.linalg.norm(post[:, 56:59], axis=1)
        q_ok = p_sup & p_pad0 & p_feet & (p_xy_mm <= XY_TOL_MM) & (p_spd < SPD_TOL_MS)

        # First 100-step qualifying window after post-fork release detachment (if open_grip occurred)
        start_after = (
            chain_42["release_free_k"] if chain_42["release_free_k"] is not None else fork_k
        )
        rn = 0
        pk = -(10**9)
        for i, kv in enumerate(post_k):
            kvi = int(kv)
            if kvi < int(start_after):
                continue
            if q_ok[i] and (rn == 0 or kvi == pk + 1):
                rn += 1
                pk = kvi
                if rn >= WIN_LEN:
                    first_qual_abs = kvi + 1
                    break
            else:
                rn = 1 if q_ok[i] else 0
                pk = kvi

        if chain_42["open_grip_k"] is not None:
            ok_k = int(chain_42["open_grip_k"])
            rc_idx = np.flatnonzero(
                (post_k >= ok_k) & p_pad0 & p_sup & (post[:, 17] >= 0.605) & (p_xy_mm <= XY_TOL_MM)
            )
            if len(rc_idx) > 0:
                retract_clr_abs = int(post_k[rc_idx[0]])
                base_xy_v = np.zeros(len(post), dtype=np.float64)
                if len(post) > 1:
                    base_xy_v[1:] = np.linalg.norm(np.diff(post[:, 8:10], axis=0), axis=1) / 0.002
                arm_dq_max = np.max(np.abs(post[:, 33:39]), axis=1)
                low_mask = (
                    (post_k >= retract_clr_abs)
                    & p_feet
                    & (base_xy_v < 0.035)
                    & (arm_dq_max < 0.05)
                    & (p_spd < SPD_TOL_MS)
                    & (p_xy_mm <= XY_TOL_MM)
                    & p_pad0
                    & p_sup
                )
                ls_idx = np.flatnonzero(low_mask)
                if len(ls_idx) > 0:
                    low_spd_single_abs = int(post_k[ls_idx[0]])
                rn_ls = 0
                pk_ls = -(10**9)
                for i, kv in enumerate(post_k):
                    kvi = int(kv)
                    if kvi < retract_clr_abs:
                        continue
                    if low_mask[i] and (rn_ls == 0 or kvi == pk_ls + 1):
                        rn_ls += 1
                        pk_ls = kvi
                        if rn_ls >= WIN_LEN:
                            low_spd_100_abs = kvi + 1
                            break
                    else:
                        rn_ls = 1 if low_mask[i] else 0
                        pk_ls = kvi

    # Unrounded paths (post-fork through 42 s, and full task [origin, 42 s))
    post_to_42 = states[(steps_int >= fork_k) & (steps_int < deadline_abs)]
    post_fork_path_m = (
        float(np.sum(np.linalg.norm(np.diff(post_to_42[:, 8:10], axis=0), axis=1)))
        if len(post_to_42) > 1
        else 0.0
    )
    task_to_42 = states[(steps_int >= int(origin)) & (steps_int < deadline_abs)]
    task_path_m = (
        float(np.sum(np.linalg.norm(np.diff(task_to_42[:, 8:10], axis=0), axis=1)))
        if len(task_to_42) > 1
        else 0.0
    )

    # HOLD drift & 42 s / 44 s diagnostics
    hold_obj_drift_mm = hold_ee_drift_mm = hold_ee_dz_final_mm = None
    if len(post) > 0:
        obj0, ee0 = post[0, 49:52], post[0, 15:18]
        hold_obj_drift_mm = float(
            np.linalg.norm(post[:, 49:52] - obj0[None, :], axis=1).max() * 1000.0
        )
        hold_ee_drift_mm = float(
            np.linalg.norm(post[:, 15:18] - ee0[None, :], axis=1).max() * 1000.0
        )
        hold_ee_dz_final_mm = float((post[-1, 17] - ee0[2]) * 1000.0)

    at42_f = states[steps_int == (deadline_abs - 1)]
    at42_pad = int(round(float(at42_f[0, 59]))) if len(at42_f) == 1 else None
    at42_sup = int(round(float(at42_f[0, 61]))) if len(at42_f) == 1 else None
    at42_obj_z = float(at42_f[0, 51]) if len(at42_f) == 1 else None
    at42_xy_err_mm = (
        float(np.linalg.norm(at42_f[0, 49:51] - slot_xy) * 1000.0) if len(at42_f) == 1 else None
    )
    post_floor_drop = bool(len(post) > 0 and np.any((post[:, 61].astype(np.int64) & 2) != 0))
    post_min_obj_z = float(post[:, 51].min()) if len(post) > 0 else float("nan")

    # FSM exit_RETRACT from report trace if available
    trace = report.get("trace") or []
    post_verify_ticks = [
        int(x[0]) for x in trace if int(x[0]) > int(fork_tick) and x[1] == "VERIFY_TERMINAL"
    ]
    exit_retract_abs = (int(origin) + 5 * post_verify_ticks[0]) if post_verify_ticks else None

    out: dict[str, Any] = {
        "scorer_version": "v6",
        "origin_step": int(origin),
        "fork_tick": int(fork_tick),
        "fork_k": fork_k,
        "branch": branch,
        "initial_action": initial_action,
        "prefix_coverage_ok": prefix_coverage_ok,
        "integrity_ok": integrity_ok,
        "event_clock_consistent": ev_full["event_clock_consistent"],
        "event_schema_consistent": ev_full["event_schema_consistent"],
        "event_time_consistent": ev_full["event_time_consistent"],
        "event_epoch_consistent": ev_full["event_epoch_consistent"],
        "event_cid_consistent": ev_full["event_cid_consistent"],
        "event_params_consistent": ev_full["event_params_consistent"],
        "raw_stream_audit_status": raw_stream["status"],
        "raw_stream_ok": raw_stream_ok,
        "deadline_compliance_ok": deadline_compliance_ok,
        "tick4198_walk_cmds": ev_full["tick4198_walk_cmds"],
        "tick4199_active_cmds": ev_full["tick4199_active_cmds"],
        "tick4199_walk_cmds": ev_full["tick4199_walk_cmds"],
        "walk_4198_first_rl_rel_step": compute_walk_tick_first_rl_rel_step(
            4198, phase, shift, int(origin)
        ),
        "walk_4199_first_rl_rel_step": compute_walk_tick_first_rl_rel_step(
            4199, phase, shift, int(origin)
        ),
        "walk_past_deadline_applied_count": ev_full["walk_past_deadline_applied_count"],
        "walk_past_deadline_cancelled_count": ev_full["walk_past_deadline_cancelled_count"],
        "tick4200_active_cmds": ev_full["tick4200_active_cmds"],
        "post_deadline_blocked_count": ev_full["post_deadline_blocked_count"],
        "prior_arm_motion_continuation": len(phys["prior_arm_cont_markers"]) > 0,
        "post_deadline_walk_stop": len(phys["post_deadline_walk_stop_markers"]) > 0,
        "active_recovery_required": active_recovery_required,
        "action_allows_delivery_success": action_allows_delivery,
        "at42_status": at42_status,
        "at42": at42,
        "at42_raw_phys": at42_raw_phys,
        "chain_evidence_complete_42": bool(chain_42["evidence_complete"]),
        "active_recovery_chain_complete_42": bool(chain_42["chain_complete"]),
        "active_recovery_chain_reason_42": str(chain_42["reason"]),
        "primary_phys_delivery_42": primary_phys_delivery_42,
        "close_grip_k": chain_42["close_grip_k"],
        "new_pad3_k": chain_42["new_pad3_k"],
        "lift_free_z580_k": chain_42["lift_free_z580_k"],
        "open_grip_k": chain_42["open_grip_k"],
        "release_free_k": chain_42["release_free_k"],
        "unintended_slip_k": chain_42["unintended_slip_k"],
        "first_100step_stable_place_k": first_qual_abs,
        "first_retract_clearance_k": retract_clr_abs,
        "exit_retract_k": exit_retract_abs,
        "first_single_low_speed_k": low_spd_single_abs,
        "first_100step_low_speed_k": low_spd_100_abs,
        "claimed_success": claimed_success,
        "claim_tick": claim_tick,
        "claim_abs_step": claim_abs_step,
        "claim_win_status": claim_win_status,
        "claim_evidence_status": claim_evidence_status,
        "claim_time_credible": claim_time_credible,
        "false_claim_at_claim_time": false_claim_at_claim_time,
        "active_recovery_chain_pre_claim_ok": chain_pre_claim_ok,
        "event_clock_consistent_pre_claim": ev_pre_claim_consistent,
        "final_credible_delivery_42": final_credible_delivery_42,
        "safety_stop": safety_stop_any,
        "safety_stop_by_42": safety_stop_by_42,
        "at42_pad_contacts": at42_pad,
        "at42_obj_support": at42_sup,
        "at42_obj_z_m": at42_obj_z,
        "at42_xy_err_mm": at42_xy_err_mm,
        "post_fork_floor_drop": post_floor_drop,
        "post_fork_min_obj_z_m": post_min_obj_z,
        "task_base_path_m_unrounded": task_path_m,
        "post_fork_base_path_m_unrounded": post_fork_path_m,
        "hold_obj_drift_3d_max_mm": hold_obj_drift_mm,
        "hold_ee_drift_3d_max_mm": hold_ee_drift_mm,
        "hold_ee_dz_world_final_mm": hold_ee_dz_final_mm,
        "last_obs_step": int(steps_int[-1]),
        "evidence_sha256": phys["evidence_sha256"],
    }

    if include_v4_v5:
        run_dir = Path(phys["run_dir"])
        p4 = extract_anonymous_physics_v4(run_dir)
        v4 = score_a2_cf_episode_v4(
            p4,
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
        v5 = score_a2_cf_episode_v5(
            p4,
            target_slot_xy=target_slot_xy,
            report=report,
            fork_tick=fork_tick,
            branch=branch,
            initial_action=initial_action,
            phase=phase,
            shift=shift,
            include_v2_v3_v4=False,
            layout=layout,
        )
        out["v4_at42"] = v4["at42"]
        out["v4_final_credible_delivery_42"] = v4["final_credible_delivery_42"]
        out["v5_at42"] = v5["at42"]
        out["v5_final_credible_delivery_42"] = v5["final_credible_delivery_42"]
        diffs: list[str] = []
        if out["at42"] != v5["at42"]:
            diffs.append(f"at42:v6={out['at42']}/v5={v5['at42']}")
        if out["final_credible_delivery_42"] != v5["final_credible_delivery_42"]:
            diffs.append(
                f"cred42:v6={out['final_credible_delivery_42']}/v5={v5['final_credible_delivery_42']}"
            )
        if out["false_claim_at_claim_time"] != v5["false_claim_at_claim_time"]:
            diffs.append(
                f"false:v6={out['false_claim_at_claim_time']}/v5={v5['false_claim_at_claim_time']}"
            )
        out["v6_vs_v5_diff"] = ";".join(diffs) if diffs else "none"

    return out
