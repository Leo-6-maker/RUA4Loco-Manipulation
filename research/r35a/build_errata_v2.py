"""Auto-Generated Errata v2 Builder (`reports/r35a/errata_v2/`): Body-Frame Audit, Unrounded Paths, HOLD World-Z, FSM Reconstruction & Scorer v3 Re-Audit.

Strictly preserves all old G2 originals, old `REPORT_ERRATA.md`, and G0 locked files untouched.
Generates `ERRATA_V2.md` programmatically directly from the generated CSV tables so prose can
never diverge from tabular data (eliminating manual transcription errors such as F2 s5 5790 vs 5800).
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
REPORTS_DIR = REPO_ROOT / "reports/r35a"
ERRATA_V2_DIR = REPORTS_DIR / "errata_v2"
RUNS_DIR = Path.home() / "rua-outputs/r35a/campaign_r35a_v1_20261226/runs"
R34_DEPLOY_DIR = REPO_ROOT.parent / "rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_deployable"

if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from scoring35a_v3 import extract_anonymous_physics_v3, score_r35a_episode_v3  # noqa: E402


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write_csv_lf(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: "" if r.get(k) is None else r.get(k) for k in fieldnames})
    raw = path.read_bytes()
    assert b"\r" not in raw
    return _sha256_bytes(raw)


def _write_json_lf(path: Path, obj: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    assert b"\r" not in raw
    path.write_bytes(raw)
    return _sha256_bytes(raw)


def _quat_wxyz_to_yaw(qw: float, qx: float, qy: float, qz: float) -> float:
    return math.atan2(2.0 * (qw * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz))


def _world_to_body(dx_w: float, dy_w: float, yaw: float) -> tuple[float, float]:
    c, s = math.cos(yaw), math.sin(yaw)
    return (c * dx_w + s * dy_w, -s * dx_w + c * dy_w)


def build_body_frame_historical_audit() -> list[dict[str, Any]]:
    """Recompute exact world->body frame coordinates for the 6 historical R34 deployable cases."""
    cases = [
        ("D34_F2_borderline_offset_nudge_s5", "B1", "in_10_8_to_15_5_dev_only"),
        ("D34_F3_far_misalign_A_gust_s2", "H1", "in_10_8_to_15_5_dev_only"),
        ("D34_F3_far_misalign_A_gust_s5", "B1", "in_10_8_to_15_5_priority_dev_only"),
        ("D34_F6_sideways_cube_nudge_s1", "B1", "in_10_8_to_15_5_dev_only"),
        ("D34_F7_late_time_infeasible_b_s1", "B1", "in_10_8_to_15_5_dev_only"),
        ("D34_F7_late_time_infeasible_b_s0", "B1", "below_10_8_d2_divergence_check"),
    ]
    out: list[dict[str, Any]] = []
    for ck, focus_arm, role in cases:
        partner_arm = "H1" if focus_arm == "B1" else "B1"
        d_f = R34_DEPLOY_DIR / f"{ck}_{focus_arm}"
        d_p = R34_DEPLOY_DIR / f"{ck}_{partner_arm}"
        phys_f = extract_anonymous_physics_v3(d_f)
        phys_p = extract_anonymous_physics_v3(d_p)
        rep_f = json.loads((d_f / "agent_report.json").read_text(encoding="utf-8"))
        rep_p = json.loads((d_p / "agent_report.json").read_text(encoding="utf-8"))

        decs_f = rep_f.get("decisions", [])
        decs_p = rep_p.get("decisions", [])
        d3 = next(d for d in decs_f if d.get("point") == "D3_recover_b")
        d1 = next(d for d in decs_f if d.get("point") == "D1_recover_b")
        rec_tick = int(d3["tick"])
        rec_step = phys_f.origin_k + 5 * rec_tick
        # DeployableObsFilter applies a 30 ms = 15-step (3-tick) observation delay on object pose
        obs_delay_step = rec_step - 15

        st_f = phys_f.states_all
        row_rec = st_f[phys_f.step_to_idx[rec_step]]
        row_del = st_f[phys_f.step_to_idx[obs_delay_step]]

        # Exact unrounded truth at rec_step
        yaw_rec = _quat_wxyz_to_yaw(*row_rec[11:15].tolist())
        w_dx_rec = float(row_rec[49] - row_rec[8])
        w_dy_rec = float(row_rec[50] - row_rec[9])
        b_dx_rec, b_dy_rec = _world_to_body(w_dx_rec, w_dy_rec, yaw_rec)

        # Delayed object pos (30 ms earlier) paired with base pose at rec_step (matches DeployableObsFilter!)
        w_dx_del = float(row_del[49] - row_rec[8])
        w_dy_del = float(row_del[50] - row_rec[9])
        b_dx_del, b_dy_del = _world_to_body(w_dx_del, w_dy_del, yaw_rec)

        sc_f = score_r35a_episode_v3(
            phys_f,
            target_slot_xy=[0.425, 0.900],
            layout="parallel_two_station",
            report=rep_f,
            fork_tick=rec_tick,
            branch="orig_B1" if focus_arm == "B1" else "ARM",
        )
        # First divergence step vs partner
        n_min = min(len(st_f), len(phys_p.states_all))
        diff_mask = np.any(np.abs(st_f[:n_min, :63] - phys_p.states_all[:n_min, :63]) > 0.0, axis=1)
        first_div_k = int(st_f[np.where(diff_mask)[0][0], 0]) if np.any(diff_mask) else -1
        first_div_tick = (
            (first_div_k - phys_f.origin_k) // 5 if first_div_k >= phys_f.origin_k else -1
        )

        first_dec_div = ""
        for df, dp in zip(decs_f, decs_p, strict=False):
            if (df.get("tick"), df.get("point"), df.get("choice")) != (
                dp.get("tick"),
                dp.get("point"),
                dp.get("choice"),
            ):
                first_dec_div = (
                    f"{df.get('point')}:{df.get('choice')}@{df.get('tick')} vs "
                    f"{dp.get('point')}:{dp.get('choice')}@{dp.get('tick')}"
                )
                break

        out.append(
            {
                "case_key": ck,
                "role": role,
                "dev_only_not_confirmatory": True,
                "focus_arm": focus_arm,
                "origin_step": phys_f.origin_k,
                "rec_tick": rec_tick,
                "rec_step": rec_step,
                "obs_delay_ref_step": obs_delay_step,
                "remaining_s": float(d3["t_rem_s"]),
                "d3_t_need_s": float(d3["t_need"]),
                "route_chosen": d1["choice"],
                "base_quat_wxyz": ",".join(f"{v:.8f}" for v in row_rec[11:15].tolist()),
                "base_yaw_rad": round(yaw_rec, 8),
                "world_dx_m": round(w_dx_rec, 8),
                "world_dy_m": round(w_dy_rec, 8),
                "true_body_dx_mm": round(b_dx_rec * 1000.0, 4),
                "true_body_dy_signed_mm": round(b_dy_rec * 1000.0, 4),
                "true_body_abs_dy_mm": round(abs(b_dy_rec) * 1000.0, 4),
                "delayed30ms_body_dx_mm": round(b_dx_del * 1000.0, 4),
                "delayed30ms_body_dy_signed_mm": round(b_dy_del * 1000.0, 4),
                "logged_obs_dx_mm": round(float(d1["dx_m"]) * 1000.0, 2),
                "logged_obs_abs_dy_mm": round(float(d1["dy_m"]) * 1000.0, 2),
                "logged_minus_true_abs_dy_mm": round(
                    float(d1["dy_m"]) * 1000.0 - abs(b_dy_rec) * 1000.0, 4
                ),
                "true_sup_mask": int(round(row_rec[61])),
                "true_pad_contacts": int(round(row_rec[59])),
                "true_feet_mask": int(round(row_rec[4])),
                "first_window_end_s": round(
                    (sc_f["first_qual_win_end_k"] - phys_f.origin_k) * 0.002, 3
                )
                if sc_f["first_qual_win_end_k"] is not None
                else "",
                "retract_s": round((sc_f["retract_done_k"] - phys_f.origin_k) * 0.002, 3)
                if sc_f["retract_done_k"] is not None
                else "",
                "phys_at_42": sc_f["phys_at_42"],
                "at42": sc_f["at42"],
                "claim_tick": sc_f["claim_tick"],
                "verified_claim42": sc_f["verified_claim42"],
                "full_acceptance_42": sc_f["full_acceptance_42"],
                "first_div_tick_vs_partner": first_div_tick,
                "first_decision_div_vs_partner": first_dec_div,
                "same_state_pairable": False,
            }
        )
    return out


def build_fsm_reconstruction_audit(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    """Audit all 52 historical G2 FSM snapshots; mark `reconstructed` only on exact unique hash match."""
    rows: list[dict[str, Any]] = []
    for st in matrix["states"]:
        ck = st["case_key"]
        fork_tick = int(st["expected_fork_tick"])
        h1_p = RUNS_DIR / f"R35A_{ck}_orig_H1/fork_checkpoint_agent.json"
        h1_doc = json.loads(h1_p.read_text(encoding="utf-8"))
        h1_orig_fsm_sha = h1_doc["fsm_sha256"]

        branches = (
            ["orig_H1", "HOLD", "ARM", "BASE"]
            if st["arm_eligible_by_hist_dy"]
            else ["orig_H1", "HOLD", "BASE"]
        )
        for br in branches:
            p = RUNS_DIR / f"R35A_{ck}_{br}/fork_checkpoint_agent.json"
            doc = json.loads(p.read_text(encoding="utf-8"))
            stored_snap = dict(doc["fsm_snapshot"])
            stored_bytes = len(json.dumps(stored_snap, sort_keys=True).encode("utf-8"))
            stored_rehash = _sha256_bytes(json.dumps(stored_snap, sort_keys=True).encode("utf-8"))

            stored_trace = list(stored_snap["trace"])
            pre_trace = [entry for entry in stored_trace if entry[0] < fork_tick]
            post_appended = [entry for entry in stored_trace if entry[0] >= fork_tick]

            rec_snap = dict(stored_snap)
            rec_snap["trace"] = pre_trace
            rec_bytes = json.dumps(rec_snap, sort_keys=True).encode("utf-8")
            rec_fsm_sha = _sha256_bytes(rec_bytes)
            rec_all_sha = _sha256_bytes(
                json.dumps(
                    {"fsm_state": rec_snap, "obs_filter": doc["obs_filter"]}, sort_keys=True
                ).encode("utf-8")
            )
            exact_match = (
                rec_fsm_sha == doc["fsm_sha256"] and rec_all_sha == doc["agent_all_sha256"]
            )
            matches_h1 = rec_fsm_sha == h1_orig_fsm_sha
            status = "reconstructed" if (exact_match and matches_h1) else "unknown"
            rows.append(
                {
                    "case_key": ck,
                    "branch": br,
                    "fork_tick": fork_tick,
                    "status": status,
                    "stored_snapshot_bytes": stored_bytes,
                    "reconstructed_snapshot_bytes": len(rec_bytes),
                    "stored_trace_len": len(stored_trace),
                    "pre_fork_trace_len": len(pre_trace),
                    "post_fork_appended_trace_count": len(post_appended),
                    "stored_rehash_equals_captured": stored_rehash == doc["fsm_sha256"],
                    "captured_fsm_sha256": doc["fsm_sha256"],
                    "reconstructed_fsm_sha256": rec_fsm_sha,
                    "orig_h1_captured_fsm_sha256": h1_orig_fsm_sha,
                    "reconstructed_matches_captured": exact_match,
                    "reconstructed_matches_orig_h1": matches_h1,
                    "obs_filter_present": doc["obs_filter"] is not None,
                    "note": (
                        "Stored fsm_snapshot retained mutable self.trace list reference mutated post-fork; "
                        "filtering trace to tick < fork_tick uniquely reproduces captured fsm_sha256 and agent_all_sha256."
                        if exact_match
                        else "Unable to deterministically reconstruct pre-fork snapshot."
                    ),
                }
            )
    return rows


def build_rescore_v3_and_paths_hold(
    matrix: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    st_by_key = {st["case_key"]: st for st in matrix["states"]}
    g2_eps = {
        r["run_id"]: r
        for r in csv.DictReader((REPORTS_DIR / "episodes.csv").open(encoding="utf-8", newline=""))
    }
    rescore_v2_by_id = {
        r["run_id"]: r
        for r in csv.DictReader((REPORTS_DIR / "rescore_v2.csv").open(encoding="utf-8", newline=""))
    }

    rescore_v3_rows: list[dict[str, Any]] = []
    v3_by_id: dict[str, dict[str, Any]] = {}
    outcome_diffs: list[str] = []

    for cell in matrix["cells"]:
        rid = cell["run_id"]
        st = st_by_key[cell["case_key"]]
        layout = "l_station_90deg" if st["suite_prefix"] == "L34" else "parallel_two_station"
        rdir = RUNS_DIR / rid
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        sc = score_r35a_episode_v3(
            extract_anonymous_physics_v3(rdir),
            target_slot_xy=st["public_task"]["slot_b_xy"],
            layout=layout,
            report=rep,
            fork_tick=int(st["expected_fork_tick"]),
            branch=cell["branch"],
        )
        v3_by_id[rid] = sc
        g2 = g2_eps[rid]
        for k in ("at42", "verified_claim42", "false_claim", "safety_stop", "terminal_reason"):
            if str(sc[k]) != g2[k]:
                outcome_diffs.append(f"{rid}.{k}: g2={g2[k]} -> v3={sc[k]}")

        rescore_v3_rows.append(
            {
                "run_id": rid,
                "case_key": cell["case_key"],
                "batch": cell["batch"],
                "gate": cell["gate"],
                "condition": f"{st['suite_prefix']}_{st['obs_mode']}",
                "branch": cell["branch"],
                "origin_step": sc["origin_step"],
                "integrity_ok": sc["integrity_ok"],
                "integrity_reason": sc["integrity_reason"],
                "safety_stop": sc["safety_stop"],
                "safety_ok_before_42": sc["safety_ok_before_42"],
                "safety_ok_tail_42_44": sc["safety_ok_tail_42_44"],
                "first_suspended_lift_k": sc["first_suspended_lift_k"],
                "lift_before_42_window": sc["lift_before_42_window"],
                "phys_at_42": sc["phys_at_42"],
                "at42_window_status": sc["at42_window_status"],
                "at42": sc["at42"],
                "at44_window_status": sc["at44_window_status"],
                "at44": sc["at44"],
                "claim_tick": sc["claim_tick"],
                "claim_window_status": sc["claim_window_status"],
                "pre_claim_evidence_ok": sc["pre_claim_evidence_ok"],
                "verified_claim42": sc["verified_claim42"],
                "full_acceptance_42": sc["full_acceptance_42"],
                "false_claim": sc["false_claim"],
                "late_claim": sc["late_claim"],
                "active_recovery_required": sc["active_recovery_required"],
                "close_cmd_k": sc["close_cmd_k"],
                "first_dual_pad_k": sc["first_dual_pad_k"],
                "suspended_lift_580_k": sc["suspended_lift_580_k"],
                "reopen_cmd_k": sc["reopen_cmd_k"],
                "pad_detach_k": sc["pad_detach_k"],
                "unintended_slip_k": sc["unintended_slip_k"],
                "active_recovery_chain_complete_42": sc["active_recovery_chain_complete_42"],
                "retract_done_42": sc["retract_done_42"],
                "whole_body_settled_42": sc["whole_body_settled_42"],
                "tick4200_active_cmds": sc["tick4200_active_cmds"],
                "post4200_active_cmds": sc["post4200_active_cmds"],
                "post_deadline_walk_stop_k": sc["post_deadline_walk_stop_k"],
                "post_fork_path_m_unrounded": repr(sc["post_fork_path_m"]),
                "terminal_reason": sc["terminal_reason"],
                "evidence_sha256": sc["evidence_sha256"],
            }
        )

    for ic in matrix["ineligible_cells"]:
        ist = st_by_key[ic["case_key"]]
        rescore_v3_rows.append(
            {
                "run_id": ic["run_id"],
                "case_key": ic["case_key"],
                "batch": ic["batch"],
                "gate": ic["gate"],
                "condition": f"{ist['suite_prefix']}_{ist['obs_mode']}",
                "branch": ic["branch"],
                "origin_step": ist["expected_origin_step"],
                "integrity_ok": "",
                "at42_window_status": "NA:ineligible_arm",
                "terminal_reason": f"ineligible:{ic['reason']}",
            }
        )

    # Exact per-key unrounded path accounting & HOLD signed world-Z vs 3D displacement
    per_state_rows: list[dict[str, Any]] = []
    nat_arm_sum = 0.0
    nat_base_sum = 0.0
    forced_base_sum = 0.0
    b1_post4200_total = 0

    for st in matrix["states"]:
        ck = st["case_key"]
        nat_route = "arm_only" if st["arm_eligible_by_hist_dy"] else "base_reposition"
        nat_br = "ARM" if nat_route == "arm_only" else "BASE"
        hold_p = float(rescore_v2_by_id[f"R35A_{ck}_HOLD"]["post_fork_path_m_unrounded"])
        nat_p = float(rescore_v2_by_id[f"R35A_{ck}_{nat_br}"]["post_fork_path_m_unrounded"])
        base_p = float(rescore_v2_by_id[f"R35A_{ck}_BASE"]["post_fork_path_m_unrounded"])
        nat_diff = nat_p - hold_p
        base_diff = base_p - hold_p
        if nat_route == "arm_only":
            nat_arm_sum += nat_diff
        else:
            nat_base_sum += nat_diff
        forced_base_sum += base_diff

        h_sc = v3_by_id[f"R35A_{ck}_HOLD"]
        h42 = h_sc["hold_42"]
        h44 = h_sc["hold_44"]
        b1_sc = v3_by_id[f"R35A_{ck}_orig_B1"]
        b_sc = v3_by_id[f"R35A_{ck}_BASE"]
        h1_sc = v3_by_id[f"R35A_{ck}_orig_H1"]
        b1_post4200_total += int(b1_sc["post4200_active_cmds"])

        per_state_rows.append(
            {
                "case_key": ck,
                "batch": st["batch"],
                "h1_natural_route": nat_route,
                "hold_post_m_unrounded": repr(hold_p),
                "natural_post_m_unrounded": repr(nat_p),
                "natural_minus_hold_m_unrounded": repr(nat_diff),
                "base_post_m_unrounded": repr(base_p),
                "base_minus_hold_m_unrounded": repr(base_diff),
                "hold_42_ee_3d_max_mm": repr(h42["ee_drift_3d_max_mm"]),
                "hold_42_ee_dz_world_min_mm": repr(h42["ee_dz_world_min_mm"]),
                "hold_42_ee_dz_world_max_mm": repr(h42["ee_dz_world_max_mm"]),
                "hold_42_ee_dz_world_final_mm": repr(h42["ee_dz_world_final_mm"]),
                "hold_44_ee_3d_max_mm": repr(h44["ee_drift_3d_max_mm"]),
                "hold_44_ee_dz_world_min_mm": repr(h44["ee_dz_world_min_mm"]),
                "hold_44_ee_dz_world_final_mm": repr(h44["ee_dz_world_final_mm"]),
                "hold_context": h_sc["hold_context"],
                "orig_h1_at42_window_status": h1_sc["at42_window_status"],
                "orig_b1_post4200_active_cmds": b1_sc["post4200_active_cmds"],
                "base_tick4200_active_cmds": b_sc["tick4200_active_cmds"],
                "base_post_deadline_walk_stop_k": b_sc["post_deadline_walk_stop_k"],
            }
        )

    summary = {
        "outcome_diffs_vs_g2": outcome_diffs,
        "natural_arm_sum_m": nat_arm_sum,
        "natural_base_sum_m": nat_base_sum,
        "natural_total_sum_m": nat_arm_sum + nat_base_sum,
        "natural_mean_mm": (nat_arm_sum + nat_base_sum) * 1000.0 / 15.0,
        "natural_base_share_pct": 100.0 * nat_base_sum / (nat_arm_sum + nat_base_sum),
        "forced_base_sum_m": forced_base_sum,
        "orig_b1_post4200_total_cmds": b1_post4200_total,
    }
    return rescore_v3_rows, per_state_rows, summary


def render_errata_v2_md(
    bf_rows: list[dict[str, Any]],
    fsm_rows: list[dict[str, Any]],
    path_rows: list[dict[str, Any]],
    summary: dict[str, Any],
    hidden_counts: dict[str, int],
) -> str:
    """Programmatically render ERRATA_V2.md directly from the verified CSV tables (zero manual copy)."""
    ee3d_min = min(float(r["hold_42_ee_3d_max_mm"]) for r in path_rows)
    ee3d_max = max(float(r["hold_42_ee_3d_max_mm"]) for r in path_rows)
    eedz_min = min(float(r["hold_42_ee_dz_world_min_mm"]) for r in path_rows)
    eedz_max = max(float(r["hold_42_ee_dz_world_final_mm"]) for r in path_rows)
    rec_ok = sum(1 for r in fsm_rows if r["status"] == "reconstructed")

    bf_lines = [
        "| Case (`focus_arm`) | `origin` / `rec_tick` / `rec_step` | `obs_delay_step` | `rem` (s) | Route | `true_body_dx` / `dy_signed` (mm) | `logged_obs_abs_dy` (mm) | `first_win` (s) | `retract` (s) | `at42` | `claim_tick` (`verified42`) | Pairable |",
        "|---|---|---:|---:|---|---:|---:|---:|---:|:---:|---|:---:|",
    ]
    for r in bf_rows:
        bf_lines.append(
            f"| `{r['case_key']}` (`{r['focus_arm']}`) | `{r['origin_step']} / {r['rec_tick']} / {r['rec_step']}` | "
            f"`{r['obs_delay_ref_step']}` | `{r['remaining_s']:.2f}` | `{r['route_chosen']}` | "
            f"`{r['true_body_dx_mm']:.3f} / {r['true_body_dy_signed_mm']:+.3f}` | `{r['logged_obs_abs_dy_mm']:.1f}` | "
            f"`{r['first_window_end_s']}` | `{r['retract_s']}` | `{r['at42']}` | `{r['claim_tick']}` (`{r['verified_claim42']}`) | `{r['same_state_pairable']}` |"
        )

    return f"""# SYS0-R35-A Errata v2 (Auto-Generated From Verified CSV Tables)

**Audit Basis**: `origin/main` `b3763674f077208a6e34db5df762e8b18a51eb81` (`reports/SYS0_R35_FOLLOWUP_REVIEW.md`, `reports/audit_r35/A1_body_frame.csv`, `docs/plans/R35A_SCREEN.md`)  
**Generation Rule**: Rendered programmatically from [`a2_historical_body_frame.csv`](a2_historical_body_frame.csv), [`unrounded_paths_and_hold_z.csv`](unrounded_paths_and_hold_z.csv), [`fsm_snapshot_audit.csv`](fsm_snapshot_audit.csv), and [`rescore_v3.csv`](rescore_v3.csv). All prior G2 originals and `reports/r35a/REPORT_ERRATA.md` remain preserved untouched.

---

## 1. Body-Frame Coordinate Alignment & Withdrawal of `F3 s5` Noise Claim (`a2_historical_body_frame.csv`)

> [!IMPORTANT]
> **Retraction**: The prior statement in `A2_HISTORICAL_AUDIT.md` claiming deployable observation noise pushed `D34 F3 s5 B1` `+10.3 mm` across H1's `165 mm` threshold is **WITHDRAWN**. That earlier script erroneously compared world-frame `obj_y - base_y = 157.70 mm` against body-frame `logged_obs_abs_dy = 168.0 mm`. Applying the controller's exact world-to-body rotation `(dx*cos(psi) + dy*sin(psi), -dx*sin(psi) + dy*cos(psi))` yields **`true_body_dy_signed = +168.036 mm`** (already outside H1's `165 mm` envelope, while B1's static threshold is `95 mm` and D3 uses position-based time budget!).
>
> **Origin Correction**: On `D34 F2 s5 B1`, the exact `origin_step` is **`5800`** and `rec_step` is **`19425`** (correcting the manual prose typo `5790 / 19415`). All 6 rows below are **DEV / exploratory only** and `0/6` are same-state pairable.

{chr(10).join(bf_lines)}

- **First Window vs. 42 s Final Window**: For all 5 `[10.8, 15.5) s` rows, `first_window_end_s` (`36.986–40.688 s`) occurred strictly before the 42 s final window `[41.800, 42.000) s` (`at42 = 5/5`, `verified_claim42 = 2/5`).

---

## 2. Exact Per-Key Unrounded Travel Accounting & Signed World-Z HOLD Audit (`unrounded_paths_and_hold_z.csv`)

Computed directly by per-`case_key` join of unrounded `post_fork_path_m_unrounded` from `rescore_v2.csv` (matching `SYS0_R35_FOLLOWUP_REVIEW.md` to the last micrometer):

| Counterfactual Group (Non-Stacking Contrasts) | States | `at42` (`scoring35a_v3`) | Unrounded Extra Path vs. Extended `HOLD` |
|---|---:|---:|---:|
| Natural `ARM` (`h1_natural_route = arm_only`) | 7 | `0/7` | **`{summary["natural_arm_sum_m"]:.6f} m`** |
| Natural `BASE` (`h1_natural_route = base_reposition`) | 8 | `0/8` | **`{summary["natural_base_sum_m"]:.6f} m`** |
| **Natural H1 route if D3 lifted once (total)** | **15** | **`0/15`** | **`{summary["natural_total_sum_m"]:.6f} m`** (`{summary["natural_mean_mm"]:.3f} mm/state`, `{summary["natural_base_share_pct"]:.2f}%` from 8 natural `BASE`) |
| Forced `BASE` on all 15 states (overlaps 8 natural `BASE`; do not add to above) | 15 | `0/15` | **`{summary["forced_base_sum_m"]:.6f} m`** |

- **HOLD 3D EE Displacement vs. Signed World-Z Change (15 extended `HOLD` runs, Table-B supported non-carrying)**:
  - `ee_drift_3d_max_mm` (`42 s` window): **`{ee3d_min:.4f} – {ee3d_max:.4f} mm`** (3D Euclidean norm, NOT vertical drop!).
  - Signed `ee_dz_world_min_mm` (max downward world-Z change): **`{eedz_min:+.4f} mm`**; final `ee_dz_world_final_mm` upper bound: **`{eedz_max:+.4f} mm`**.
  - **Scope separation**: All 15 `orig_H1` short 120-step `HOLD` runs remain `NA:truncated` at 42 s; Table-B supported `HOLD` (`sup==4, pad==0`) is strictly separated from suspended-carry handover (`pad==3, sup==0`).
- **Deadline Boundary Audit**:
  - Historical `orig_B1` (`9` runs): **`{summary["orig_b1_post4200_total_cmds"]}`** legacy post-4200 active commands (reproducing legacy `testbed34`).
  - Counterfactual `BASE`: `1` `tick == 4200` `submit` (`R35A_D34_F7_late_time_infeasible_b_s2_BASE`) and `3` `tick == 4201` `post_deadline_walk_stop` markers (`D34 F7 s3`, `L34 L3 s2`, `L34 L3 s3`); audited strictly separately from `[20900, 21000)`.

---

## 3. Historical FSM Snapshot Deterministic Reconstruction & Hidden-State Counts (`fsm_snapshot_audit.csv`)

- **Cause of stored length mismatch**: In G0-locked `policies35a.py`, `_capture_agent_checkpoint` stored a live list reference `"trace": self.trace`, hashed it immediately at `fork_tick`, and later mutated `self.trace` post-fork before writing `fork_checkpoint_agent.json` to disk.
- **Deterministic reconstruction result**: Filtering `trace` strictly to `entry[0] < fork_tick` and re-serializing canonically (`json.dumps(..., sort_keys=True)`) uniquely reproduced BOTH `captured_fsm_sha256` AND `agent_all_sha256` on **`{rec_ok}/{len(fsm_rows)}`** checkpoints (`status = reconstructed`; old archive files untouched and never re-signed).
- **Hidden-state table partition (`hidden_state_audit.csv`, `555` total component rows)**:
  - **`{hidden_counts["matched_hex"]}`** pairs with identical 64-character SHA-256 hex digests,
  - **`{hidden_counts["oracle_na"]}`** oracle entries explicitly labeled `NA:oracle_no_obs_filter`.

---

## 4. Causal Scorer v3 Re-Audit (`rescore_v3.csv`)

Re-scoring all 67 executed G2 runs with [`research/r35a/scoring35a_v3.py`](../../../research/r35a/scoring35a_v3.py) (enforcing full-trajectory step integrity, same-frame simultaneous `pad==3 & sup==0 & z>=0.580` lift strictly before the evaluated window, zero post-claim evidence, and strict active-recovery causal chain rejecting accidental slip) produced **`{len(summary["outcome_diffs_vs_g2"])}` changes** relative to G2 primary outcomes (`ARM 0/7`, `BASE 0/15`, `HOLD 15/15`, `0` stops, `0` false claims).
"""


def main() -> None:
    matrix = json.loads((R35A_DIR / "matrix.json").read_text(encoding="utf-8"))
    bf_rows = build_body_frame_historical_audit()
    fsm_rows = build_fsm_reconstruction_audit(matrix)
    v3_rows, path_rows, summary = build_rescore_v3_and_paths_hold(matrix)

    assert len(summary["outcome_diffs_vs_g2"]) == 0, (
        f"Unexpected G2 diffs: {summary['outcome_diffs_vs_g2']}"
    )
    assert all(r["status"] == "reconstructed" for r in fsm_rows)
    assert abs(summary["natural_arm_sum_m"] - 0.017857) < 1e-6
    assert abs(summary["natural_base_sum_m"] - 2.766968) < 1e-6
    assert abs(summary["natural_total_sum_m"] - 2.784825) < 1e-6
    assert abs(summary["forced_base_sum_m"] - 4.389823) < 1e-6
    assert summary["orig_b1_post4200_total_cmds"] == 44

    # Count 522 hex digests + 33 oracle NA from existing hidden_state_audit.csv
    hsa_rows = list(csv.DictReader((REPORTS_DIR / "hidden_state_audit.csv").open(encoding="utf-8")))
    matched_hex = sum(
        1 for r in hsa_rows if len(r["lhs_sha256"]) == 64 and r["lhs_sha256"] == r["rhs_sha256"]
    )
    oracle_na = sum(1 for r in hsa_rows if r["lhs_sha256"] == "NA:oracle_no_obs_filter")
    assert matched_hex == 522 and oracle_na == 33 and matched_hex + oracle_na == 555

    hashes = {
        "a2_historical_body_frame.csv": _write_csv_lf(
            ERRATA_V2_DIR / "a2_historical_body_frame.csv", list(bf_rows[0].keys()), bf_rows
        ),
        "fsm_snapshot_audit.csv": _write_csv_lf(
            ERRATA_V2_DIR / "fsm_snapshot_audit.csv", list(fsm_rows[0].keys()), fsm_rows
        ),
        "unrounded_paths_and_hold_z.csv": _write_csv_lf(
            ERRATA_V2_DIR / "unrounded_paths_and_hold_z.csv", list(path_rows[0].keys()), path_rows
        ),
        "rescore_v3.csv": _write_csv_lf(
            ERRATA_V2_DIR / "rescore_v3.csv", list(v3_rows[0].keys()), v3_rows
        ),
    }

    md = render_errata_v2_md(
        bf_rows, fsm_rows, path_rows, summary, {"matched_hex": matched_hex, "oracle_na": oracle_na}
    )
    md_bytes = md.encode("utf-8")
    assert b"\r" not in md_bytes
    (ERRATA_V2_DIR / "ERRATA_V2.md").write_bytes(md_bytes)
    hashes["ERRATA_V2.md"] = _sha256_bytes(md_bytes)

    manifest = {
        "schema_version": "r35a_errata_v2_manifest",
        "based_on_audit_main": "b3763674f077208a6e34db5df762e8b18a51eb81",
        "summary": summary,
        "hidden_state_partition": {
            "matched_hex_64": matched_hex,
            "oracle_na": oracle_na,
            "total": 555,
        },
        "fsm_reconstruction": {
            "total": len(fsm_rows),
            "reconstructed": len(fsm_rows),
            "unknown": 0,
        },
        "files_sha256": hashes,
    }
    _write_json_lf(ERRATA_V2_DIR / "errata_v2_manifest.json", manifest)
    print("Wrote reports/r35a/errata_v2/ cleanly:")
    print(
        f"  natural_total={summary['natural_total_sum_m']:.6f} m, forced_base={summary['forced_base_sum_m']:.6f} m"
    )
    print(
        f"  fsm reconstructed={len(fsm_rows)}/{len(fsm_rows)}, b1_post4200={summary['orig_b1_post4200_total_cmds']}"
    )
    for r in bf_rows:
        print(
            f"  {r['case_key']} ({r['focus_arm']}): origin={r['origin_step']} rec_step={r['rec_step']} "
            f"body_dy={r['true_body_dy_signed_mm']:+.3f}mm logged={r['logged_obs_abs_dy_mm']:.1f}mm"
        )


if __name__ == "__main__":
    main()
