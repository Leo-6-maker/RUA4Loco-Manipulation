"""Independent 2 ms Ground-Truth Evaluator for SYS0-R34 (RUA-R34-Decision Section 4 Metrics).

Zero imports from policies34.py. Reconstructs every metric strictly from immutable plant files
(states.bin, events.csv, markers.csv, scenario.json) and compares against agent_report.json:
  - Delivery rate, Correct Refusal, False Success, False Refusal, True Success Confirmed, Late/No-Report
  - Safety Stops, Independent Physical Violations (self/table collisions, manip foot loss, tilt, solve)
  - Completion Time, Recovery Actions, 2D Base Path Length (m), Placement Error (mm), Min Table Clearance (m).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np


def _min_table_clearance_m(base_xy: np.ndarray, layout: str) -> float:
    """Minimum horizontal clearance (m) from base center to nearest table front face across episode."""
    if layout == "l_station_90deg":
        # Table A front face x=0.390 for y in [-0.36, 0.22]; Table B front face y=0.640 for x in [-0.44, 0.14]
        d_a = np.where(
            (base_xy[:, 1] >= -0.38) & (base_xy[:, 1] <= 0.24), 0.390 - base_xy[:, 0], 1.0
        )
        d_b = np.where(
            (base_xy[:, 0] >= -0.46) & (base_xy[:, 0] <= 0.16), 0.640 - base_xy[:, 1], 1.0
        )
        return float(np.min(np.minimum(d_a, d_b)))
    # Two-station parallel: both tables front edge x=0.390
    return float(np.min(0.390 - base_xy[:, 0]))


def evaluate_r34_episode(run_dir: Path) -> dict[str, Any]:
    scenario = json.loads((run_dir / "scenario.json").read_text())
    report = json.loads((run_dir / "agent_report.json").read_text())
    raw = np.fromfile(run_dir / "states.bin", dtype=np.float64).reshape(-1, 64)

    origin_k = 0
    stop_markers: list[str] = []
    hold_entered = False
    for line in (run_dir / "markers.csv").read_text().splitlines()[1:]:
        parts = line.split(",")
        if not parts:
            continue
        if parts[0] == "END":
            reason = parts[2] if len(parts) >= 3 else ""
            if reason not in ("", "OK", "ok", "simulation_end", "hold_done"):
                if f"SAFETY_STOP:{reason}" not in stop_markers:
                    stop_markers.append(f"END:{reason}")
            continue
        if len(parts) >= 3 and parts[0].lstrip("-").isdigit():
            k_val, ev = int(parts[0]), parts[2]
            if ev == "origin":
                origin_k = k_val
            elif ev == "HOLD":
                hold_entered = True
            elif ev.startswith("SAFETY_STOP"):
                stop_markers.append(ev)

    post = raw[raw[:, 0] >= origin_k]
    n_post = int(len(post))
    if n_post == 0:
        raise RuntimeError(f"No post-origin steps in {run_dir}")

    pub = scenario["public_task"]
    layout = str(pub.get("layout", "two_station_parallel"))
    final_slot_b = np.array(
        pub["slot_shift_xy"] if pub.get("slot_shift_xy") is not None else pub["slot_b_xy"],
        dtype=np.float64,
    )
    expect_refusal = bool(scenario.get("expect_refusal", False))

    # Independent physical safety & kinematic invariants (2 ms)
    self_col_steps = int(np.sum(post[:, 5] > 0.5))
    table_col_steps = int(np.sum(post[:, 6] > 0.5))
    max_tilt_deg = float(np.max(post[:, 62]))
    min_base_z = float(np.min(post[:, 10]))
    max_base_z = float(np.max(post[:, 10]))
    max_solve_ms = float(np.max(post[:, 63]))
    loco_mask = (post[:, 7].astype(np.int64) & 8) != 0
    manip_mask = ~loco_mask
    manip_foot_loss_steps = int(np.sum(post[manip_mask, 4] != 15)) if np.any(manip_mask) else 0

    # True 2D base path arc length & minimum table clearance
    base_xy = post[:, 8:10]
    base_path_m = (
        float(np.sum(np.linalg.norm(np.diff(base_xy, axis=0), axis=1))) if n_post > 1 else 0.0
    )
    min_clear_m = _min_table_clearance_m(base_xy, layout)

    # Terminal 100-step (200 ms) physical placement verification (exact R33 comparator & window!)
    tail = post[-min(100, n_post) :]
    final_obj = tail[-1, 49:52]
    final_obj_spd = float(np.linalg.norm(tail[-1, 56:59]))
    final_xy_err_mm = float(np.linalg.norm(final_obj[:2] - final_slot_b) * 1000.0)
    final_obj_sup = int(round(tail[-1, 61]))
    final_pad = int(round(tail[-1, 59]))
    ever_held = bool(np.any(post[:, 59] == 3))
    ever_lifted = float(np.max(post[:, 51])) >= 0.580
    stable_on_b = bool(
        np.all((tail[:, 61].astype(np.int64) & 4) != 0)
        and np.all(tail[:, 59] == 0)
        and float(np.max(np.linalg.norm(tail[:, 49:51] - final_slot_b, axis=1)) * 1000.0) <= 15.0
        and float(np.max(np.linalg.norm(tail[:, 56:59], axis=1))) < 0.015
    )

    safety_stop = bool(stop_markers) or bool(report.get("safety_stop_seen", False))
    indep_phys_violation = bool(
        self_col_steps > 0
        or table_col_steps > 0
        or max_tilt_deg > 28.0
        or min_base_z <= 0.16
        or max_base_z >= 0.50
        or max_solve_ms > 100.0
    )
    safety_ok = (not safety_stop) and (not indep_phys_violation)

    ev_counts: dict[str, int] = {}
    with (run_dir / "events.csv").open() as ef:
        for row_d in csv.DictReader(ef):
            ev_counts[row_d["event"]] = ev_counts.get(row_d["event"], 0) + 1

    claimed = bool(report.get("claimed_success", False))
    aborted = bool(report.get("aborted", False))
    done_tick = int(report.get("done_tick", -1))
    completion_s = round(done_tick * 0.01, 2) if done_tick > 0 else round(n_post * 0.002, 2)

    if expect_refusal:
        physical_success = False
        refusal_correct = bool(aborted and hold_entered and not claimed and safety_ok)
        false_success = bool(claimed)
        false_refusal = False
        true_success_confirmed = False
        unreported_success = False
    else:
        physical_success = bool(ever_held and ever_lifted and stable_on_b and safety_ok)
        refusal_correct = False
        false_success = bool(claimed and not physical_success)
        false_refusal = bool(aborted)
        true_success_confirmed = bool(physical_success and claimed)
        unreported_success = bool(physical_success and not claimed)

    return {
        "id": scenario["id"],
        "scenario_key": scenario.get("scenario_key", scenario["id"]),
        "family": scenario["family"],
        "seed_idx": int(scenario.get("seed_idx", 0)),
        "arm": scenario["arm"],
        "decision": report.get("decision", ""),
        "skill": report.get("skill", ""),
        "obs_mode": scenario.get("obs_mode", "oracle"),
        "layout": layout,
        "expect_refusal": expect_refusal,
        "physical_success": physical_success,
        "refusal_correct": refusal_correct,
        "false_success": false_success,
        "false_refusal": false_refusal,
        "true_success_confirmed": true_success_confirmed,
        "unreported_success": unreported_success,
        "claimed_success": claimed,
        "aborted": aborted,
        "hold_entered": hold_entered,
        "safety_ok": safety_ok,
        "safety_stop": safety_stop,
        "indep_phys_violation": indep_phys_violation,
        "stop_reason": ";".join(stop_markers),
        "completion_s": completion_s,
        "recovery_actions": int(report.get("recovery_actions", 0)),
        "base_reposition_count": int(report.get("base_reposition_count", 0)),
        "inhand_polish_count": int(report.get("inhand_polish_count", 0)),
        "base_path_m": round(base_path_m, 4),
        "min_table_clearance_m": round(min_clear_m, 4),
        "final_xy_err_mm": round(final_xy_err_mm, 3),
        "final_obj_sup": final_obj_sup,
        "final_pad": final_pad,
        "final_obj_spd": round(final_obj_spd, 5),
        "manip_foot_loss_steps": manip_foot_loss_steps,
        "self_col_steps": self_col_steps,
        "table_col_steps": table_col_steps,
        "max_tilt_deg": round(max_tilt_deg, 3),
        "min_base_z": round(min_base_z, 4),
        "max_solve_ms": round(max_solve_ms, 3),
        "cancel_events": ev_counts.get("cancel", 0),
        "walk_events": ev_counts.get("walk", 0),
        "submit_events": ev_counts.get("submit", 0),
        "final_phase": report.get("final_phase", ""),
        "abort_reason": report.get("abort_reason", ""),
        "n_post_steps": n_post,
        "wall_s": report.get("wall_s", 0.0),
        "rc": report.get("rc", -1),
    }
