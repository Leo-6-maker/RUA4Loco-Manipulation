"""Independent physical scorer and paired A7.3 comparator for R46-A7.

Computes ALL required A7.3 metrics directly from raw streams (`states.bin`, `events.csv`,
`markers.csv`, `ticks.bin`) and `a7_summary.json` without substituting historical V for
live sync V and without fabricating public XR `J` (`J` is ALWAYS `"NA"` for sync runs).
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

import numpy as np

from research.r37 import retreat
from research.r46a_relift.audit_a63_retract import CUBE_HALF, quat_wxyz_to_rotmat

from . import config
from .verify_sources import STATE_BIN_FMT, TICK_BIN_FMT, read_exact_frames

TABLE_B_TOP_Z_MM = 500.0
LIMIT_STEPS = config.DEADLINE_STEPS


def continuous_tail_lift_ms(post_states: np.ndarray, up_to_step: int) -> int:
    """Exact continuous trailing duration (ms) of valid physical lift ending at `up_to_step`."""
    if len(post_states) == 0 or up_to_step < 0:
        return 0
    end = min(len(post_states) - 1, up_to_step)
    steps = 0
    for k in range(end, -1, -1):
        pad = int(round(post_states[k, 59]))
        sup = int(round(post_states[k, 61]))
        cz_mm = float(post_states[k, 51]) * 1000.0
        if pad == 3 and sup == 0 and cz_mm >= 580.0:
            steps += 1
        else:
            break
    return steps * 2


def min_obb_table_b_clearance_mm(segment: np.ndarray) -> float | None:
    """Exact minimum 3D OBB lowest-vertex clearance above Table B (`500 mm`) over a full segment."""
    if len(segment) == 0:
        return None
    best = float("inf")
    for row in segment:
        rot = quat_wxyz_to_rotmat(row[52:56])
        half_z = float(np.sum(np.abs(rot[2, :]) * CUBE_HALF))
        clr = (float(row[51]) - half_z) * 1000.0 - TABLE_B_TOP_Z_MM
        if clr < best:
            best = clr
    return round(best, 3) if math.isfinite(best) else None


def score_path_and_timing(
    post_states: np.ndarray,
    events: list[dict[str, str]],
    ticks_mat: np.ndarray | None,
    summary: dict[str, Any],
    *,
    origin_step: int,
    fork_tick: int,
    independent_facts: dict[str, Any],
    independent_exit: dict[str, Any],
) -> dict[str, Any]:
    """Compute all A7.3 timing, action-change, and path-degradation readouts from raw streams."""
    f_step = fork_tick * 5
    f_ms = fork_tick * 10
    n_post = min(len(post_states), LIMIT_STEPS)
    clipped = post_states[:n_post]

    post_props = summary.get("post_proposals") or []
    wire_sends = summary.get("wire_sends") or []
    pol = summary.get("policy") or {}

    # 1. Fork action verification (at tick == f)
    p_at_f = next((p for p in post_props if int(p["tick"]) == fork_tick), None)
    ev_by_cid = {int(e["id"]): e for e in events if e.get("id") not in ("", "NA", None)}

    fork_prop_op = int(p_at_f["op"]) if p_at_f is not None else None
    fork_prop_cid = p_at_f["cid"] if p_at_f is not None else None
    fork_prop_phase = str(p_at_f["phase"]) if p_at_f is not None else None
    fork_ev = ev_by_cid.get(int(fork_prop_cid)) if fork_prop_cid is not None else None
    fork_rx_tick = int(fork_ev["tick"]) if fork_ev is not None else None

    # First valid post-f non-IDLE accepted motion (independent check of next action!)
    post_f_accepted = [
        e
        for e in events
        if int(e["tick"]) >= fork_tick
        and e.get("event") in ("submit", "walk", "grip", "cancel", "release")
    ]
    first_valid_post = post_f_accepted[0] if post_f_accepted else None
    first_valid_step = int(first_valid_post["tick"]) * 5 if first_valid_post is not None else None

    # Target absolute z and actual TCP z at f and at first valid accepted post-f move
    fork_tcp_z_mm: float | None = (
        round(float(clipped[f_step, 17]) * 1000.0, 2) if f_step < n_post else None
    )
    fork_prop_target_abs_z_mm: float | None = None
    if p_at_f is not None and int(p_at_f["op"]) == 1 and fork_tcp_z_mm is not None:
        pkt_f = p_at_f.get("packet")
        if pkt_f and len(pkt_f) >= 6:
            fork_prop_target_abs_z_mm = round(fork_tcp_z_mm + float(pkt_f[5]) * 1000.0, 2)

    first_ref_z_mm: float | None = None
    first_tcp_z_mm: float | None = None
    first_target_abs_z_mm: float | None = None
    if first_valid_step is not None and first_valid_step < n_post:
        first_tcp_z_mm = round(float(clipped[first_valid_step, 17]) * 1000.0, 2)
        if first_valid_post is not None and first_valid_post.get("event") == "submit":
            first_target_abs_z_mm = round(
                first_tcp_z_mm + float(first_valid_post.get("dz", 0.0)) * 1000.0, 2
            )
        if ticks_mat is not None and len(ticks_mat) > 0:
            abs_k = origin_step + first_valid_step
            idx_m = np.flatnonzero(np.rint(ticks_mat[:, 0]).astype(int) >= abs_k)
            if len(idx_m) > 0:
                first_ref_z_mm = round(float(ticks_mat[int(idx_m[0]), 11]) * 1000.0, 2)

    # 2. Where did the ~500 ms go? Events strictly relative to f_ms (`t_ms - f_ms`)
    ca_tick = next((int(p["tick"]) for p in post_props if p["phase"] == "CHECK_ALIGN_B"), None)
    pp_prop_cids = {
        int(p["cid"])
        for p in post_props
        if p["phase"] == "PRE_PLACE" and p["cid"] is not None and int(p["op"]) == 1
    }
    dp_prop_cids = {
        int(p["cid"])
        for p in post_props
        if p["phase"] == "DESCEND_PLACE" and p["cid"] is not None and int(p["op"]) == 1
    }
    repo_prop_cids = {
        int(p["cid"]) for p in post_props if p["cid"] is not None and int(p["op"]) == 5
    }

    pp_rx_ticks = sorted(
        int(ev_by_cid[c]["tick"])
        for c in pp_prop_cids
        if c in ev_by_cid and ev_by_cid[c]["event"] == "submit"
    )
    dp_rx_ticks = sorted(
        int(ev_by_cid[c]["tick"])
        for c in dp_prop_cids
        if c in ev_by_cid and ev_by_cid[c]["event"] == "submit"
    )
    repo_rx_ticks = sorted(
        int(ev_by_cid[c]["tick"])
        for c in repo_prop_cids
        if c in ev_by_cid and ev_by_cid[c]["event"] == "walk"
    )

    last_open_ms = independent_facts.get("last_open_ms")
    pad_loss_ms = independent_facts.get("last_detach_ms")
    if pad_loss_ms is None and last_open_ms is not None:
        k_open = min(n_post, int(last_open_ms) // 2)
        zero_pads = np.flatnonzero(np.rint(clipped[k_open:, 59]).astype(int) == 0)
        if len(zero_pads) > 0:
            pad_loss_ms = (k_open + int(zero_pads[0])) * 2
    first_win_end_ms = independent_facts.get("first_window_ms")
    exit_conf_ms = independent_exit.get("exit_confirmed_ms")
    lateral_dur_ms: int | str = (
        (dp_rx_ticks[0] - pp_rx_ticks[0]) * 10
        if (pp_rx_ticks and dp_rx_ticks and dp_rx_ticks[0] >= pp_rx_ticks[0])
        else "NA"
    )
    reposition_dur_ms = int(
        round(
            sum(
                float(ev_by_cid[c].get("dur", 0.0)) * 1000.0
                for c in repo_prop_cids
                if c in ev_by_cid and ev_by_cid[c].get("event") == "walk"
            )
        )
    )

    def _rel(ms_val: int | None) -> int | str:
        return "NA" if ms_val is None else int(ms_val) - f_ms

    # 3. Path degradation audit from f_step until planned descent (`first_dp_step`)
    first_dp_step = dp_rx_ticks[0] * 5 if dp_rx_ticks else n_post
    trans_start = min(n_post, f_step)
    trans_end = min(n_post, max(trans_start, first_dp_step))
    trans_seg = clipped[trans_start:trans_end]

    min_obb_clear = min_obb_table_b_clearance_mm(trans_seg)
    min_wrist_clear = (
        round(float(np.min(retreat.wrist(trans_seg))), 3) if len(trans_seg) > 0 else None
    )
    unplanned_grip_loss_steps = (
        int(np.sum(np.rint(trans_seg[:, 59]).astype(int) != 3)) if len(trans_seg) > 0 else 0
    )
    unplanned_support_steps = (
        int(np.sum(np.rint(trans_seg[:, 61]).astype(int) != 0)) if len(trans_seg) > 0 else 0
    )
    peak_trans_cube_spd = (
        round(float(np.max(np.linalg.norm(trans_seg[:, 56:59], axis=1))) * 1000.0, 2)
        if len(trans_seg) > 0
        else None
    )
    trans_base_motion_mm = (
        round(
            float(np.sum(np.linalg.norm(np.diff(trans_seg[:, 8:10], axis=0), axis=1))) * 1000.0, 2
        )
        if len(trans_seg) >= 2
        else 0.0
    )
    post_f_seg = clipped[trans_start:]
    post_f_base_motion_mm = (
        round(
            float(np.sum(np.linalg.norm(np.diff(post_f_seg[:, 8:10], axis=0), axis=1))) * 1000.0, 2
        )
        if len(post_f_seg) >= 2
        else 0.0
    )

    # Post-open recontact steps (pad > 0 after initial pad_loss_ms)
    recontact_steps = 0
    if pad_loss_ms is not None:
        k_det = min(n_post, int(pad_loss_ms) // 2)
        recontact_steps = int(np.sum(np.rint(clipped[k_det:, 59]).astype(int) > 0))

    at42 = None if independent_facts.get("at42") is None else int(bool(independent_facts["at42"]))
    meas_exit42 = (
        None
        if independent_exit.get("measured_exit42") is None
        else int(bool(independent_exit["measured_exit42"]))
    )
    deliv_exit42 = (
        None
        if independent_exit.get("delivered_exit42") is None
        else int(bool(independent_exit["delivered_exit42"]))
    )

    return {
        "arm": summary["state"]["arm"],
        "fork_tick": fork_tick,
        "fork_exact_match": int(bool(summary["state"].get("fork_exact_match"))),
        "fork_ingest_count": int(summary["state"].get("fork_ingest_count", 0)),
        "fork_prop_op": fork_prop_op,
        "fork_prop_cid": "NONE" if fork_prop_cid is None else fork_prop_cid,
        "fork_prop_phase": fork_prop_phase,
        "fork_rx_tick": "NA" if fork_rx_tick is None else fork_rx_tick,
        "fork_tcp_z_mm": "NA" if fork_tcp_z_mm is None else fork_tcp_z_mm,
        "fork_prop_target_abs_z_mm": (
            "NA" if fork_prop_target_abs_z_mm is None else fork_prop_target_abs_z_mm
        ),
        "first_valid_post_f_event": first_valid_post["event"] if first_valid_post else "NA",
        "first_valid_post_f_rx_tick": int(first_valid_post["tick"]) if first_valid_post else "NA",
        "first_valid_post_f_target_abs_z_mm": (
            "NA" if first_target_abs_z_mm is None else first_target_abs_z_mm
        ),
        "first_valid_post_f_ref_z_mm": "NA" if first_ref_z_mm is None else first_ref_z_mm,
        "first_valid_post_f_tcp_z_mm": "NA" if first_tcp_z_mm is None else first_tcp_z_mm,
        "wire_sends_post_f": len(wire_sends),
        "continuous_lift_tail_at_f_ms": continuous_tail_lift_ms(clipped, f_step),
        "check_align_b_rel_ms": _rel(ca_tick * 10 if ca_tick is not None else None),
        "first_pre_place_rx_rel_ms": _rel(pp_rx_ticks[0] * 10 if pp_rx_ticks else None),
        "first_descend_rx_rel_ms": _rel(dp_rx_ticks[0] * 10 if dp_rx_ticks else None),
        "last_open_rx_rel_ms": _rel(last_open_ms),
        "pad_loss_rel_ms": _rel(pad_loss_ms),
        "first_qual_window_end_rel_ms": _rel(first_win_end_ms),
        "exit_confirmed_rel_ms": _rel(exit_conf_ms),
        "lateral_dur_ms": lateral_dur_ms,
        "reposition_dur_ms": reposition_dur_ms,
        "pre_place_accepted_count": len(pp_rx_ticks),
        "reposition_accepted_count": len(repo_rx_ticks),
        "descend_accepted_count": len(dp_rx_ticks),
        "transport_min_obb_table_b_clear_mm": "NA" if min_obb_clear is None else min_obb_clear,
        "transport_min_wrist_clear_mm": "NA" if min_wrist_clear is None else min_wrist_clear,
        "transport_unplanned_grip_loss_steps": unplanned_grip_loss_steps,
        "transport_unplanned_support_steps": unplanned_support_steps,
        "transport_peak_cube_spd_mm_s": (
            "NA" if peak_trans_cube_spd is None else peak_trans_cube_spd
        ),
        "transport_base_motion_mm": trans_base_motion_mm,
        "post_f_base_motion_mm": post_f_base_motion_mm,
        "post_open_recontact_ms": recontact_steps * 2,
        "at42": "NA" if at42 is None else at42,
        "measured_exit42": "NA" if meas_exit42 is None else meas_exit42,
        "delivered_exit42": "NA" if deliv_exit42 is None else deliv_exit42,
        "J": "NA",  # Fixed NA for all synchronous diagnostics (no public XR full_acceptance)
        "safety_stop": int(bool(independent_facts.get("safe") is False)),
        "final_phase_at_42s": str(pol.get("final_phase", "")),
        "failure_type": (
            "delivered"
            if at42 == 1
            else (
                "safety_stop"
                if independent_facts.get("safe") is False
                else ("unknown" if at42 is None else f"timeout:{pol.get('final_phase', 'UNKNOWN')}")
            )
        ),
    }


def score_cell_folder(
    folder: Path, template: str, origin_step: int, fork_tick: int
) -> dict[str, Any]:
    """Independent raw-stream folder scorer (calls frozen `retreat.independent`)."""
    import json

    summ = json.loads((folder / "a7_summary.json").read_text(encoding="utf-8"))
    phys = summ["physical"]
    ind = retreat.independent(folder, template, origin_step, summ["exit_code"], phys)

    st_all = np.asarray(read_exact_frames(folder / "states.bin", STATE_BIN_FMT), dtype=np.float64)
    post = st_all[origin_step:]
    ticks_path = folder / "ticks.bin"
    ticks_mat = (
        np.asarray(read_exact_frames(ticks_path, TICK_BIN_FMT), dtype=np.float64)
        if ticks_path.is_file()
        else None
    )
    with (folder / "events.csv").open("r", encoding="utf-8", newline="") as fh:
        ev = list(csv.DictReader(fh))
    return score_path_and_timing(
        post,
        ev,
        ticks_mat,
        summ,
        origin_step=origin_step,
        fork_tick=fork_tick,
        independent_facts=ind["facts"],
        independent_exit=ind["exit"],
    )


def compare_pair(
    candidate_id: str,
    expected_handoff: int,
    v_score: dict[str, Any],
    lh_score: dict[str, Any],
    *,
    historical_v_at42: int | None = None,
) -> dict[str, Any]:
    """Paired A7.3 comparator (never substitutes historical V for live sync V!)."""
    attributable = bool(
        v_score["fork_exact_match"] == 1
        and lh_score["fork_exact_match"] == 1
        and v_score["fork_ingest_count"] == 1
        and lh_score["fork_ingest_count"] == 1
    )
    safety_event = bool(v_score["safety_stop"] == 1 or lh_score["safety_stop"] == 1)

    def _delta(key: str) -> int | str:
        a, b = v_score.get(key), lh_score.get(key)
        if a in ("NA", None) or b in ("NA", None):
            return "NA"
        return int(a) - int(b)

    v42, l42 = v_score["at42"], lh_score["at42"]
    vde, lde = v_score["delivered_exit42"], lh_score["delivered_exit42"]
    sync_vs_hist_v_match: int | str = (
        "NA"
        if (historical_v_at42 is None or v42 == "NA")
        else int(int(v42) == int(historical_v_at42))
    )

    if not attributable or v42 == "NA" or l42 == "NA":
        outcome_42 = "non_attributable" if not attributable else "unknown"
    elif int(l42) > int(v42):
        outcome_42 = "win"
    elif int(l42) < int(v42):
        outcome_42 = "loss"
    else:
        outcome_42 = "tie"

    if not attributable or vde == "NA" or lde == "NA":
        outcome_de = "non_attributable" if not attributable else "unknown"
    elif int(lde) > int(vde):
        outcome_de = "win"
    elif int(lde) < int(vde):
        outcome_de = "loss"
    else:
        outcome_de = "tie"

    return {
        "candidate_id": candidate_id,
        "expected_handoff": expected_handoff,
        "attributable": int(attributable),
        "safety_event": int(safety_event),
        "v_at42": v42,
        "lh_at42": l42,
        "sync_v_matches_historical_v_at42": sync_vs_hist_v_match,
        "outcome_at42": outcome_42,
        "outcome_delivered_exit42": outcome_de,
        "J": "NA",
        "delta_check_align_b_ms": _delta("check_align_b_rel_ms"),
        "delta_first_pre_place_rx_ms": _delta("first_pre_place_rx_rel_ms"),
        "delta_first_descend_rx_ms": _delta("first_descend_rx_rel_ms"),
        "delta_last_open_rx_ms": _delta("last_open_rx_rel_ms"),
        "delta_pad_loss_ms": _delta("pad_loss_rel_ms"),
        "delta_first_qual_window_end_ms": _delta("first_qual_window_end_rel_ms"),
        "delta_exit_confirmed_ms": _delta("exit_confirmed_rel_ms"),
    }


def evaluate_a73_continuation(
    pair_rows: list[dict[str, Any]],
    *,
    neg_ctrl_two_arm_exact: bool,
    evidence_complete: bool,
) -> dict[str, Any]:
    """Evaluate exact A7.3 continuation rule (strictly separating 10 triggered vs 2 negative pairs)."""
    trig = [r for r in pair_rows if int(r["expected_handoff"]) == 1]
    negs = [r for r in pair_rows if int(r["expected_handoff"]) == 0]
    wins_42 = sum(1 for r in trig if r["outcome_at42"] == "win")
    losses_42 = sum(1 for r in trig if r["outcome_at42"] == "loss")
    ties_42 = sum(1 for r in trig if r["outcome_at42"] == "tie")
    unknown_42 = sum(1 for r in trig if r["outcome_at42"] == "unknown")
    non_attr = sum(1 for r in trig if r["outcome_at42"] == "non_attributable")

    wins_de = sum(1 for r in trig if r["outcome_delivered_exit42"] == "win")
    losses_de = sum(1 for r in trig if r["outcome_delivered_exit42"] == "loss")
    any_safety = any(int(r["safety_event"]) == 1 for r in pair_rows)

    proceed = bool(
        evidence_complete
        and neg_ctrl_two_arm_exact
        and not any_safety
        and len(trig) == 10
        and len(negs) == 2
        and wins_42 >= 1
        and wins_42 > losses_42
        and (wins_de - losses_de) >= 0
    )
    return {
        "n_triggered_pairs": len(trig),
        "n_negative_pairs": len(negs),
        "triggered_at42_wins": wins_42,
        "triggered_at42_ties": ties_42,
        "triggered_at42_losses": losses_42,
        "triggered_at42_unknown": unknown_42,
        "triggered_at42_non_attributable": non_attr,
        "triggered_net_at42": wins_42 - losses_42,
        "triggered_net_delivered_exit42": wins_de - losses_de,
        "neg_ctrl_two_arm_exact": neg_ctrl_two_arm_exact,
        "any_safety_event": any_safety,
        "evidence_complete": evidence_complete,
        "proceed_to_new_async_design": proceed,
    }
