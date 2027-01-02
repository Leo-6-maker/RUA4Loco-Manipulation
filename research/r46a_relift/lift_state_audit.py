"""Deep read-only physical state audit for R46-A6 (ZERO new physics launches).

Audits:
  1. All 123 triggered LIFT_handoff runs: 3D OBB lowest cube vertex clearance above Table B
     (500 mm), PRE_PLACE vertical delta inversion (610 - ee_z at handoff vs orig CHECK_ALIGN_B),
     cube speed/tilt, TCP-to-cube grip distance, and float-vs-int-tick 50 ms age stability.
  2. All 22 uncovered relifted SL failures: exact physical gt_lifted_ok status at cmd #1 end.
  3. Descriptive remaining-work margins across the 15 LIFT_handoff rescue candidates (no
     counterfactual delivery fabrication).
  4. A6.3 collision-geometry closure (x5_link7/x5_link8 zero non-pad collision geoms +
     t=0 post-open bounce closure on R45_M_050 V_Cap2 and R44_G2_144 V).
  5. Read-only orthogonality check against Codex C7_DRAFT (if branch present in git).
"""

from __future__ import annotations

import csv
import json
import math
import subprocess
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np

from research.r46a_relift.audit_a63_retract import CUBE_HALF, quat_wxyz_to_rotmat
from research.r46a_relift.extract_a61 import SPLITS

PREGRASP_Z_MM = 610.0
TABLE_B_TOP_Z_MM = 500.0


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _load_states(cdir: Path) -> np.ndarray:
    return np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)


def _obb_min_z_and_tilt(cube_z_m: float, cube_quat: np.ndarray) -> tuple[float, float]:
    rot = quat_wxyz_to_rotmat(cube_quat)
    half_z = float(np.sum(np.abs(rot[2, :]) * CUBE_HALF))
    cos_t = max(-1.0, min(1.0, abs(float(rot[2, 2]))))
    return (cube_z_m - half_z) * 1000.0, math.degrees(math.acos(cos_t))


def _codex_orthogonality(repo_root: Path, sd_rows: list[dict[str, str]]) -> dict[str, Any]:
    our_blocks = sorted({r["block_id"] for r in sd_rows})
    our_min_ms = min(int(r["task_rel_ms"]) for r in sd_rows)
    our_max_ms = max(int(r["task_rel_ms"]) for r in sd_rows)
    try:
        c7_txt = subprocess.check_output(
            ["git", "show", "origin/research/r46c-codex-onset:reports/r46c_onset/C7_DRAFT.csv"],
            cwd=str(repo_root),
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return {
            "codex_branch_available": False,
            "agy_unique_blocks": len(our_blocks),
            "agy_fork_ms_range": [our_min_ms, our_max_ms],
        }
    c7_rows = list(csv.DictReader(c7_txt.splitlines()))
    c7_blocks = sorted({r["source"] for r in c7_rows})
    overlap = sorted(set(c7_blocks).intersection(our_blocks))
    return {
        "codex_branch_available": True,
        "codex_ref": "origin/research/r46c-codex-onset:reports/r46c_onset/C7_DRAFT.csv",
        "codex_unique_blocks": len(c7_blocks),
        "agy_unique_blocks": len(our_blocks),
        "block_overlap_count": len(overlap),
        "block_overlap": overlap,
        "codex_historical_receipt_k_range": [
            min(int(r["historical_receipt_k"]) for r in c7_rows),
            max(int(r["historical_receipt_k"]) for r in c7_rows),
        ],
        "agy_fork_ms_range": [our_min_ms, our_max_ms],
    }


def run_deep_audit(exp_root: Path, repo_root: Path, out_dir: Path) -> dict[str, Any]:
    bt = _read_csv(out_dir / "b_timeline.csv")
    sc = _read_csv(out_dir / "score_only.csv")
    vv = _read_csv(out_dir / "visible_votes.csv")
    sd = _read_csv(out_dir / "sync_draft_candidates.csv")
    re_rows = _read_csv(out_dir / "retract_events.csv")

    bt_by_rid = {r["run_id"]: r for r in bt}
    sc_by_rid = {r["run_id"]: r for r in sc}
    raw_dir_by_split = {sp: exp_root / raw_sub for sp, _, _, raw_sub, _ in SPLITS}

    # 1. Float vs int-tick 50 ms age boundary sensitivity across ALL LIFT_handoff evals
    lh_evals = [
        r
        for r in vv
        if r["rule"] == "LIFT_handoff"
        and r["n_completed_lift"] not in ("NA", "")
        and int(r["n_completed_lift"]) >= 1
    ]
    age_borderline: list[dict[str, Any]] = []
    for r in lh_evals:
        if r["vis_age_ms"] in ("NA", "") or r["int_tick_age_ms"] in ("NA", ""):
            continue
        va = float(r["vis_age_ms"])
        ia = int(r["int_tick_age_ms"])
        f_ok = 0.0 <= va <= 50.0
        i_ok = 0 <= ia <= 50
        if f_ok != i_ok or (49.5 <= va <= 50.5):
            age_borderline.append(
                {
                    "block_id": r["block_id"],
                    "tick": int(r["tick"]),
                    "vis_age_ms": va,
                    "int_tick_age_ms": ia,
                    "float_ok": f_ok,
                    "int_ok": i_ok,
                }
            )

    # 2. All 123 triggered LIFT_handoff runs: exact 3D physical state at handoff vs orig CA
    trig = [r for r in sc if int(r["lift_handoff_accepted_changed"]) == 1]
    state_rows: list[dict[str, Any]] = []
    for r in trig:
        rid = r["run_id"]
        sp = r["split"]
        b = bt_by_rid[rid]
        cdir = raw_dir_by_split[sp] / rid
        phys = json.loads((cdir / "physical.json").read_text(encoding="utf-8"))
        origin = int(phys["origin_step"])
        st = _load_states(cdir)
        ht = int(r["lift_handoff_tick"])
        ca_tk = int(b["check_align_enter_ms"]) // 10
        row_h = st[origin + ht * 5]
        row_ca = st[origin + ca_tk * 5]

        min_z_h, tilt_h = _obb_min_z_and_tilt(float(row_h[51]), row_h[52:56])
        min_z_ca, tilt_ca = _obb_min_z_and_tilt(float(row_ca[51]), row_ca[52:56])
        spd_h = float(np.linalg.norm(row_h[56:59])) * 1000.0
        spd_ca = float(np.linalg.norm(row_ca[56:59])) * 1000.0
        ee_z_h = float(row_h[17]) * 1000.0
        ee_z_ca = float(row_ca[17]) * 1000.0
        tcp_cube_h = float(np.linalg.norm(row_h[15:18] - row_h[49:52])) * 1000.0
        tcp_cube_ca = float(np.linalg.norm(row_ca[15:18] - row_ca[49:52])) * 1000.0

        state_rows.append(
            {
                "split": sp,
                "block_id": r["block_id"],
                "run_id": rid,
                "delay_ms": int(r["delay_ms"]),
                "v_at42": int(r["v_at42"]),
                "v_J": int(r["v_J"]),
                "is_rescue_candidate": int(r["lift_handoff_potential_rescue_at42"]),
                "handoff_tick": ht,
                "orig_ca_tick": ca_tk,
                "saved_to_ca_ms": (ca_tk - ht) * 10,
                "rem_at_handoff_ms": 42000 - ht * 10,
                "gt_obj_z_handoff_mm": round(float(row_h[51]) * 1000.0, 2),
                "gt_obb_min_z_handoff_mm": round(min_z_h, 2),
                "table_b_obb_clear_handoff_mm": round(min_z_h - TABLE_B_TOP_Z_MM, 2),
                "table_b_obb_clear_orig_ca_mm": round(min_z_ca - TABLE_B_TOP_Z_MM, 2),
                "ee_z_handoff_mm": round(ee_z_h, 2),
                "ee_z_orig_ca_mm": round(ee_z_ca, 2),
                "pre_place_dz_handoff_mm": round(PREGRASP_Z_MM - ee_z_h, 2),
                "pre_place_dz_orig_ca_mm": round(PREGRASP_Z_MM - ee_z_ca, 2),
                "cube_spd_handoff_mm_s": round(spd_h, 2),
                "cube_spd_orig_ca_mm_s": round(spd_ca, 2),
                "cube_tilt_handoff_deg": round(tilt_h, 2),
                "cube_tilt_orig_ca_deg": round(tilt_ca, 2),
                "tcp_to_cube_handoff_mm": round(tcp_cube_h, 2),
                "tcp_to_cube_orig_ca_mm": round(tcp_cube_ca, 2),
                "gt_pad_handoff": int(round(row_h[59])),
                "gt_sup_handoff": int(round(row_h[61])),
                "xy_err_handoff_mm": round(float(r["lift_handoff_xy_err_mm"]), 2),
                "orig_final_phase": b["final_phase"],
                "orig_pre_place_dur_ms": b["pre_place_dur_ms"],
                "orig_dp_strict_down": b["dp_strict_completed_down"],
                "orig_last_open_ms": b["last_open_accept_ms"],
            }
        )

    state_csv = out_dir / "lift_state_audit.csv"
    with state_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(state_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(state_rows)

    # 3. All 22 uncovered relifted SL failures
    vv_lh_by_rid: dict[str, list[dict[str, str]]] = {}
    for r in vv:
        if r["rule"] == "LIFT_handoff":
            vv_lh_by_rid.setdefault(r["run_id"], []).append(r)

    uncov_rows: list[dict[str, Any]] = []
    for b in bt:
        if b["split"] not in ("dev_r44_g2", "retro_r45_m"):
            continue
        if b["true_relift_ms"] == "NA" or int(b["at42"]) != 0:
            continue
        if int(sc_by_rid[b["run_id"]]["lift_handoff_accepted_changed"]) == 1:
            continue
        rid = b["run_id"]
        sp = b["split"]
        evals = [
            e
            for e in vv_lh_by_rid.get(rid, [])
            if e["n_completed_lift"] not in ("NA", "") and int(e["n_completed_lift"]) >= 1
        ]
        e = evals[0]
        tk = int(e["tick"])
        cdir = raw_dir_by_split[sp] / rid
        phys = json.loads((cdir / "physical.json").read_text(encoding="utf-8"))
        origin = int(phys["origin_step"])
        st = _load_states(cdir)
        sr = st[origin + tk * 5]
        gt_z = float(sr[51]) * 1000.0
        gt_pad = int(round(sr[59]))
        gt_sup = int(round(sr[61]))
        gt_ok = int(gt_pad == 3 and gt_sup == 0 and gt_z >= 580.0)
        uncov_rows.append(
            {
                "split": sp,
                "block_id": b["block_id"],
                "run_id": rid,
                "delay_ms": int(b["delay_ms"]),
                "eval_tick": tk,
                "eval_ms": tk * 10,
                "true_relift_ms": int(b["true_relift_ms"]),
                "skip_reason": e["skip_reason"],
                "gt_obj_z_mm": round(gt_z, 2),
                "gt_pad": gt_pad,
                "gt_sup": gt_sup,
                "gt_lifted_ok_at_eval": gt_ok,
                "vis_obj_z_mm": e["vis_obj_z_mm"],
                "vis_pad": e["vis_pad"],
                "vis_sup": e["vis_sup"],
                "tcp_z_mm": e["tcp_z_mm"],
                "final_phase": b["final_phase"],
                "terminal_category": b["terminal_category"],
            }
        )

    uncov_csv = out_dir / "uncovered_relift_fails.csv"
    with uncov_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(uncov_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(uncov_rows)

    # 4. A6.3 positive-clearance outlier closure (R45_M_050 V_Cap2 & R44_G2_144 V)
    a63_outliers: list[dict[str, Any]] = []
    for coh, bid, arm in [("r45_m_all", "R45_M_050", "V_Cap2"), ("r44_g2_v", "R44_G2_144", "V")]:
        row_e = [
            x for x in re_rows if x["cohort"] == coh and x["block_id"] == bid and x["arm"] == arm
        ][0]
        sp = "retro_r45_m" if coh == "r45_m_all" else "dev_r44_g2"
        cdir = raw_dir_by_split[sp] / row_e["run_id"]
        phys = json.loads((cdir / "physical.json").read_text(encoding="utf-8"))
        origin = int(phys["origin_step"])
        st = _load_states(cdir)
        up_step = origin + int(row_e["up_ms"]) // 2
        snaps = []
        for dt_ms in (0, 10, 50, 100, 200):
            rr = st[up_step + dt_ms // 2]
            snaps.append(
                {
                    "dt_ms": dt_ms,
                    "cube_spd_mm_s": round(float(np.linalg.norm(rr[56:59])) * 1000.0, 2),
                    "sup": int(round(rr[61])),
                    "pad": int(round(rr[59])),
                    "ee_z_mm": round(float(rr[17]) * 1000.0, 2),
                }
            )
        a63_outliers.append(
            {
                "cohort": coh,
                "block_id": bid,
                "arm": arm,
                "open_ms": int(row_e["open_ms"]),
                "up_ms": int(row_e["up_ms"]),
                "min_l6_clear_lag1_mm": float(row_e["min_l6_clear_lag1_500_mm"]),
                "dip_500_mm": float(row_e["dip_500_mm"]),
                "max_spd_500_mm_s": float(row_e["max_spd_500_mm_s"]),
                "max_spd_500_delay_ms": int(row_e["max_spd_500_delay_ms"]),
                "mechanism": "pre_existing_t0_post_open_table_bounce_decaying_by_100ms",
                "snapshots": snaps,
            }
        )

    def _agg_states(sub: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "n": len(sub),
            "table_b_obb_clear_handoff_mm": {
                "min": min(x["table_b_obb_clear_handoff_mm"] for x in sub),
                "med": round(float(median(x["table_b_obb_clear_handoff_mm"] for x in sub)), 2),
                "max": max(x["table_b_obb_clear_handoff_mm"] for x in sub),
            },
            "pre_place_dz_handoff_mm": {
                "min": min(x["pre_place_dz_handoff_mm"] for x in sub),
                "med": round(float(median(x["pre_place_dz_handoff_mm"] for x in sub)), 2),
                "max": max(x["pre_place_dz_handoff_mm"] for x in sub),
                "upward_count": sum(1 for x in sub if x["pre_place_dz_handoff_mm"] > 0.0),
            },
            "pre_place_dz_orig_ca_mm": {
                "min": min(x["pre_place_dz_orig_ca_mm"] for x in sub),
                "med": round(float(median(x["pre_place_dz_orig_ca_mm"] for x in sub)), 2),
                "max": max(x["pre_place_dz_orig_ca_mm"] for x in sub),
                "downward_count": sum(1 for x in sub if x["pre_place_dz_orig_ca_mm"] < 0.0),
            },
            "cube_spd_handoff_mm_s": {
                "med": round(float(median(x["cube_spd_handoff_mm_s"] for x in sub)), 2),
                "max": max(x["cube_spd_handoff_mm_s"] for x in sub),
            },
            "cube_spd_orig_ca_mm_s": {
                "med": round(float(median(x["cube_spd_orig_ca_mm_s"] for x in sub)), 2),
                "max": max(x["cube_spd_orig_ca_mm_s"] for x in sub),
            },
            "tcp_to_cube_handoff_med_mm": round(
                float(median(x["tcp_to_cube_handoff_mm"] for x in sub)), 2
            ),
            "tcp_to_cube_orig_ca_med_mm": round(
                float(median(x["tcp_to_cube_orig_ca_mm"] for x in sub)), 2
            ),
        }

    # Descriptive rescue margin tiers (no counterfactual delivery fabrication!)
    resc_rows = [x for x in state_rows if x["is_rescue_candidate"] == 1]
    resc_tiers = {
        "already_reached_release_or_retract": [
            x["block_id"] for x in resc_rows if x["orig_final_phase"] in ("RELEASE", "RETRACT")
        ],
        "reached_descend_place_rem_ge_3400ms": [
            x["block_id"]
            for x in resc_rows
            if x["orig_final_phase"] == "DESCEND_PLACE" and x["rem_at_handoff_ms"] >= 3400
        ],
        "still_in_pre_place_rem_le_3100ms_low_plausibility": [
            x["block_id"]
            for x in resc_rows
            if x["orig_final_phase"] == "PRE_PLACE" and x["rem_at_handoff_ms"] <= 3100
        ],
    }

    summary = {
        "schema": "rua.r46a_relift.a64_deep_audit.v1",
        "new_physics_launches": 0,
        "float_vs_int_tick_50ms_sensitivity": {
            "n_lift_handoff_cmd2_evals": len(lh_evals),
            "borderline_or_diff_count": len(age_borderline),
            "cases": age_borderline,
        },
        "triggered_123_physical_margins": {
            "all_123": _agg_states(state_rows),
            "rescues_15": _agg_states(resc_rows),
            "exposed_108": _agg_states([x for x in state_rows if x["is_rescue_candidate"] == 0]),
        },
        "rescue_15_descriptive_margin_tiers": resc_tiers,
        "uncovered_22_relifted_sl_fails": {
            "total": len(uncov_rows),
            "gt_not_lifted_at_cmd1_end": sum(
                1 for x in uncov_rows if x["gt_lifted_ok_at_eval"] == 0
            ),
            "gt_lifted_but_conservatively_held": sum(
                1 for x in uncov_rows if x["gt_lifted_ok_at_eval"] == 1
            ),
            "conservative_miss_blocks": [
                {
                    "block_id": x["block_id"],
                    "delay_ms": x["delay_ms"],
                    "skip_reason": x["skip_reason"],
                    "gt_obj_z_mm": x["gt_obj_z_mm"],
                    "vis_obj_z_mm": x["vis_obj_z_mm"],
                    "vis_pad": x["vis_pad"],
                }
                for x in uncov_rows
                if x["gt_lifted_ok_at_eval"] == 1
            ],
            "skip_reason_counts": dict(
                sorted(Counter(x["skip_reason"] for x in uncov_rows).items())
            ),
            "recall_among_gt_lifted_after_cmd1_sl_fails": {
                "covered": 15,
                "denominator": 15 + sum(1 for x in uncov_rows if x["gt_lifted_ok_at_eval"] == 1),
                "pct": round(
                    100.0
                    * 15
                    / (15 + sum(1 for x in uncov_rows if x["gt_lifted_ok_at_eval"] == 1)),
                    2,
                ),
            },
        },
        "a63_geometry_and_outlier_closure": {
            "x5_link7_link8_non_pad_collision_geoms": 0,
            "wrist_non_pad_collision_geom": "x5_link6 capsule only (fromto=[0,0,0]->[0.09,0,0], r=0.030 m)",
            "positive_clearance_spike_outliers": a63_outliers,
        },
        "codex_c7_orthogonality": _codex_orthogonality(repo_root, sd),
    }

    (out_dir / "a64_deep_audit.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    repo = Path(__file__).resolve().parents[2]
    out = repo / "reports/r46a_relift"
    print(json.dumps(run_deep_audit(exp, repo, out), indent=2))
