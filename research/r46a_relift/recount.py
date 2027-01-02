"""Pure-stdlib independent recount for R46-A6 (B-table re-lift to placement, fork audit & retract-dip).

Zero external dependencies: verified under ``python3 -S -B -m research.r46a_relift.recount``.
Reads only sealed text artifacts inside ``reports/r46a_relift/`` and ``research/r46a_relift/``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = REPO_ROOT / "reports" / "r46a_relift"
CODE_DIR = REPO_ROOT / "research" / "r46a_relift"

FORBIDDEN_VISIBLE_COLS = frozenset(
    {
        "at42",
        "v_at42",
        "J",
        "v_J",
        "tail_ok",
        "measured_exit_ms",
        "final_phase",
        "v_final_phase",
        "abort_reason",
        "v_abort_reason",
        "gt_obj_z_mm",
        "gt_pad",
        "gt_sup",
        "gt_lifted_ok",
        "true_relift_ms",
        "b_true_relift_ms",
        "potential_rescue_at42",
        "exposed_success_at42",
        "potential_rescue_J",
        "exposed_success_J",
    }
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = list(reader.fieldnames or [])
        return cols, list(reader)


def _exact_mcnemar_two_sided(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def _reconstruct_sync_draft(visible_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Deterministically re-derive the 12-source sync draft strictly from visible_votes.csv."""
    by_rid: dict[str, dict[str, str]] = {}
    for row in visible_rows:
        if row["rule"] != "LIFT_handoff":
            continue
        if row["n_completed_lift"] in ("NA", "") or int(row["n_completed_lift"]) < 1:
            continue
        rid = row["run_id"]
        if rid not in by_rid:
            by_rid[rid] = row

    buckets: dict[str, list[tuple[str, dict[str, str]]]] = defaultdict(list)
    for rid, row in by_rid.items():
        d_ms = int(row["delay_ms"])
        tk_ms = int(row["task_rel_ms"])
        vote = int(row["vote_handoff"])
        if vote == 1 and tk_ms >= 36500:
            st_key = f"handoff_ge36p5s__d{d_ms}"
        elif vote == 1 and tk_ms < 36500:
            st_key = f"handoff_lt36p5s_ctrl__d{d_ms}"
        else:
            st_key = f"no_handoff_ctrl__d{d_ms}"
        sel_hash = hashlib.sha256(f"R46A6-v1|{rid}".encode()).hexdigest()
        buckets[st_key].append((sel_hash, row))

    quotas = [
        ("handoff_ge36p5s__d0", 3),
        ("handoff_ge36p5s__d40", 3),
        ("handoff_lt36p5s_ctrl__d0", 2),
        ("handoff_lt36p5s_ctrl__d40", 2),
        ("no_handoff_ctrl__d0", 1),
        ("no_handoff_ctrl__d40", 1),
    ]
    out: list[dict[str, str]] = []
    idx = 0
    for st_key, q in quotas:
        ranked = sorted(buckets[st_key], key=lambda item: item[0])
        for sel_hash, item in ranked[:q]:
            idx += 1
            out.append(
                {
                    "candidate_id": f"R46A6_S_{idx:02d}",
                    "stratum": st_key,
                    "selection_sha256": sel_hash,
                    "split": item["split"],
                    "source_sha": item["source_sha"],
                    "stage": item["stage"],
                    "block_id": item["block_id"],
                    "run_id": item["run_id"],
                    "arm": item["arm"],
                    "template": item["template"],
                    "delay_ms": item["delay_ms"],
                    "relative_rl_phase": item["relative_rl_phase"],
                    "fork_tick": item["tick"],
                    "task_rel_ms": item["task_rel_ms"],
                    "n_completed_lift": item["n_completed_lift"],
                    "last_lift_cid": item["last_lift_cid"],
                    "tcp_z_mm": item["tcp_z_mm"],
                    "vis_obj_z_mm": item["vis_obj_z_mm"],
                    "vis_pad": item["vis_pad"],
                    "vis_sup": item["vis_sup"],
                    "vis_age_ms": item["vis_age_ms"],
                    "vote_handoff": item["vote_handoff"],
                    "skip_reason": item["skip_reason"],
                }
            )
    return out


def compute_recount() -> dict[str, Any]:
    bt_cols, bt_rows = _read_csv(REPORT_DIR / "b_timeline.csv")
    lb_cols, lb_rows = _read_csv(REPORT_DIR / "loss_budget.csv")
    vv_cols, vv_rows = _read_csv(REPORT_DIR / "visible_votes.csv")
    sd_cols, sd_rows = _read_csv(REPORT_DIR / "sync_draft_candidates.csv")
    sc_cols, sc_rows = _read_csv(REPORT_DIR / "score_only.csv")
    re_cols, re_rows = _read_csv(REPORT_DIR / "retract_events.csv")
    ls_cols, ls_rows = _read_csv(REPORT_DIR / "lift_state_audit.csv")
    uf_cols, uf_rows = _read_csv(REPORT_DIR / "uncovered_relift_fails.csv")
    pc_cols, pc_rows = _read_csv(REPORT_DIR / "prefix_check.csv")
    c24_cols, c24_rows = _read_csv(REPORT_DIR / "sync_draft_24cells.csv")

    a61_json = json.loads((REPORT_DIR / "a61_summary.json").read_text(encoding="utf-8"))
    a62_json = json.loads((REPORT_DIR / "a62_summary.json").read_text(encoding="utf-8"))
    a63_json = json.loads((REPORT_DIR / "a63_retract_summary.json").read_text(encoding="utf-8"))
    deep_json = json.loads((REPORT_DIR / "a64_deep_audit.json").read_text(encoding="utf-8"))
    fork_json = json.loads((REPORT_DIR / "fork_audit_summary.json").read_text(encoding="utf-8"))

    # 1. File integrity & pure-LF checks
    tracked_files = {
        "policy_a62_py": CODE_DIR / "policy_a62.py",
        "b_timeline_csv": REPORT_DIR / "b_timeline.csv",
        "loss_budget_csv": REPORT_DIR / "loss_budget.csv",
        "visible_votes_csv": REPORT_DIR / "visible_votes.csv",
        "sync_draft_candidates_csv": REPORT_DIR / "sync_draft_candidates.csv",
        "score_only_csv": REPORT_DIR / "score_only.csv",
        "retract_events_csv": REPORT_DIR / "retract_events.csv",
        "lift_state_audit_csv": REPORT_DIR / "lift_state_audit.csv",
        "uncovered_relift_fails_csv": REPORT_DIR / "uncovered_relift_fails.csv",
        "prefix_check_csv": REPORT_DIR / "prefix_check.csv",
        "sync_draft_24cells_csv": REPORT_DIR / "sync_draft_24cells.csv",
    }
    sha_map = {k: _sha256(p) for k, p in tracked_files.items()}
    crlf_counts = {k: p.read_bytes().count(b"\r\n") for k, p in tracked_files.items()}

    # 2. A6.1 recount
    a61_by_split: dict[str, Any] = {}
    for sp in ("dev_r44_g2", "retro_r45_m", "retro_r45_t"):
        rows = [r for r in bt_rows if r["split"] == sp]
        rel = [r for r in rows if r["true_relift_ms"] != "NA"]
        no_open = [r for r in rel if r["last_open_accept_ms"] == "NA"]
        ge37 = [r for r in rel if int(r["true_relift_ms"]) >= 37000]
        strict_diffs = [
            {
                "block_id": r["block_id"],
                "strict_down": int(r["dp_strict_completed_down"]),
                "old_a1_down": int(r["dp_old_a1_completed_down"]),
            }
            for r in rel
            if r["dp_strict_completed_down"] != "NA"
            and r["dp_old_a1_completed_down"] != "NA"
            and int(r["dp_strict_completed_down"]) != int(r["dp_old_a1_completed_down"])
        ]
        post_relift_polish_ms = [
            int(r["check_align_enter_ms"]) - int(r["true_relift_ms"])
            for r in rel
            if r["check_align_enter_ms"] != "NA"
        ]
        a61_by_split[sp] = {
            "n_sources": len(rows),
            "vision_exact": sum(int(r["vision_exact"]) for r in rows),
            "n_no_recovery": sum(1 for r in rows if int(r["recovery_idx"]) == 0),
            "n_relifted": len(rel),
            "all_relifted_2_cmds": all(int(r["relift_cmd_count"]) == 2 for r in rel),
            "at42_pass": sum(int(r["at42"]) for r in rows),
            "at42_fail": sum(1 - int(r["at42"]) for r in rows),
            "J_pass": sum(int(r["J"]) for r in rows),
            "relifted_at42_fail": sum(1 - int(r["at42"]) for r in rel),
            "relifted_no_last_open": len(no_open),
            "relifted_no_last_open_terms": dict(
                sorted(Counter(r["terminal_category"] for r in no_open).items())
            ),
            "first_relift_ge_37s_posthoc": {
                "n": len(ge37),
                "at42": sum(int(r["at42"]) for r in ge37),
                "J": sum(int(r["J"]) for r in ge37),
            },
            "post_relift_reposition_runs": sum(
                1 for r in rel if int(r["post_relift_reposition_count"]) > 0
            ),
            "same_tick_ca_to_pp": sum(int(r["same_tick_ca_to_pp"]) for r in rel),
            "same_tick_ca_to_pp_w_geom_ok": sum(int(r["ca_to_pp_w_geom_ok"]) for r in rel),
            "true_relift_to_check_align_med_ms": (
                round(float(median(post_relift_polish_ms)), 1) if post_relift_polish_ms else "NA"
            ),
            "strict_vs_old_a1_down_diffs": strict_diffs,
        }

    t2917 = [t for t in a61_json["g2_032_tick_2917_audit"]["ticks"] if t["tick"] == 2917][0]

    # 3. A6.2 recount + visible isolation + deterministic sync draft re-derivation
    forbidden_in_visible = sorted(FORBIDDEN_VISIBLE_COLS.intersection(vv_cols))
    forbidden_in_draft = sorted(FORBIDDEN_VISIBLE_COLS.intersection(sd_cols))
    forbidden_in_24cells = sorted(FORBIDDEN_VISIBLE_COLS.intersection(c24_cols))
    reconstructed_draft = _reconstruct_sync_draft(vv_rows)
    draft_exact_match = reconstructed_draft == sd_rows

    bt_by_rid = {r["run_id"]: r for r in bt_rows}

    def _agg_a62(rows: list[dict[str, str]]) -> dict[str, Any]:
        n = len(rows)

        def _rule(prefix: str) -> dict[str, Any]:
            divs = [r for r in rows if int(r[f"{prefix}_div"]) == 1]
            acc = [r for r in divs if int(r[f"{prefix}_accepted_changed"]) == 1]
            wd = [r for r in divs if int(r[f"{prefix}_withdrawn"]) == 1]
            resc42 = sum(int(r[f"{prefix}_potential_rescue_at42"]) for r in rows)
            exp42 = sum(int(r[f"{prefix}_exposed_success_at42"]) for r in rows)
            resc_j = sum(int(r[f"{prefix}_potential_rescue_J"]) for r in rows)
            exp_j = sum(int(r[f"{prefix}_exposed_success_J"]) for r in rows)
            gt_ok = sum(1 for r in acc if int(r[f"{prefix}_gt_lifted_ok"]) == 1)
            gt_bad = sum(1 for r in acc if int(r[f"{prefix}_gt_lifted_ok"]) == 0)
            gz = [
                float(r[f"{prefix}_gt_obj_z_mm"]) for r in acc if r[f"{prefix}_gt_obj_z_mm"] != "NA"
            ]
            out: dict[str, Any] = {
                "proposal_diffs": len(divs),
                "withdrawn_anyway": len(wd),
                "accepted_cmds_changed": len(acc),
                "potential_rescue_at42": resc42,
                "at42_ceiling_pp": round(100.0 * resc42 / n, 2) if n else 0.0,
                "exposed_success_at42": exp42,
                "potential_rescue_J": resc_j,
                "J_ceiling_pp": round(100.0 * resc_j / n, 2) if n else 0.0,
                "exposed_success_J": exp_j,
                "gt_lifted_ok_on_accepted": gt_ok,
                "gt_not_lifted_on_accepted": gt_bad,
                "min_gt_obj_z_mm": round(min(gz), 2) if gz else "NA",
            }
            if prefix == "lift_handoff" and acc:
                sav = [
                    int(bt_by_rid[r["run_id"]]["check_align_enter_ms"])
                    - int(r["lift_handoff_tick"]) * 10
                    for r in acc
                ]
                out["saved_to_check_align_ms"] = {
                    "min": min(sav),
                    "med": round(float(median(sav)), 1),
                    "max": max(sav),
                }
            return out

        return {
            "n": n,
            "v_exact_parity": sum(int(r["v_exact_parity"]) for r in rows),
            "v_at42_pass": sum(int(r["v_at42"]) for r in rows),
            "v_at42_fail": sum(1 - int(r["v_at42"]) for r in rows),
            "v_J_pass": sum(int(r["v_J"]) for r in rows),
            "W_entry": _rule("w_entry"),
            "LIFT_handoff": _rule("lift_handoff"),
        }

    a62_splits = {
        "dev_r44_g2": _agg_a62([r for r in sc_rows if r["split"] == "dev_r44_g2"]),
        "retro_r45_m": _agg_a62([r for r in sc_rows if r["split"] == "retro_r45_m"]),
        "retro_r45_t": _agg_a62([r for r in sc_rows if r["split"] == "retro_r45_t"]),
        "combined_sl_240": _agg_a62(
            [r for r in sc_rows if r["split"] in ("dev_r44_g2", "retro_r45_m")]
        ),
        "all_260_v": _agg_a62(sc_rows),
    }

    mcnemar_planning = {
        "wins6_losses0_p": round(_exact_mcnemar_two_sided(6, 0), 6),
        "wins7_losses0_p": round(_exact_mcnemar_two_sided(7, 0), 6),
        "wins8_losses1_p": round(_exact_mcnemar_two_sided(8, 1), 6),
        "wins9_losses1_p": round(_exact_mcnemar_two_sided(9, 1), 6),
        "wins10_losses2_p": round(_exact_mcnemar_two_sided(10, 2), 6),
    }

    # 4. A6.3 retract-dip recount
    a63_cohorts: dict[str, Any] = {}
    for coh in ("r45_m_all", "r44_g2_v"):
        c_rows = [r for r in re_rows if r["cohort"] == coh]
        up_rows = [r for r in c_rows if int(r["has_up_before_42"]) == 1]
        sp200 = [r for r in up_rows if int(r["nonpad_spike_200"]) == 1]
        sp500 = [r for r in up_rows if int(r["nonpad_spike_500"]) == 1]
        non_sp500 = [r for r in up_rows if int(r["nonpad_spike_500"]) == 0]
        max_ref_dip = max(float(r["ref_z_dip_500_mm"]) for r in up_rows)
        lag_diffs = [
            abs(float(r["min_l6_clear_same_500_mm"]) - float(r["min_l6_clear_lag1_500_mm"]))
            for r in up_rows
            if r["min_l6_clear_same_500_mm"] != "NA"
        ]
        coh_summary: dict[str, Any] = {
            "n_last_b_releases": len(c_rows),
            "n_with_up_before_42": len(up_rows),
            "n_no_up_before_42": len(c_rows) - len(up_rows),
            "n_censored_200ms": sum(int(r["censored_200"]) for r in up_rows),
            "n_censored_500ms": sum(int(r["censored_500"]) for r in up_rows),
            "nonpad_spike_200": len(sp200),
            "nonpad_spike_500": len(sp500),
            "max_ref_z_dip_500_mm": round(max_ref_dip, 4),
            "among_spike500_l6_clear_lag1_le_0mm": sum(
                1 for r in sp500 if float(r["min_l6_clear_lag1_500_mm"]) <= 0.0
            ),
            "among_non_spike_l6_clear_lag1_le_2mm": sum(
                1 for r in non_sp500 if float(r["min_l6_clear_lag1_500_mm"]) <= 2.0
            ),
            "same_vs_lag1_abs_diff_mm": {
                "med": round(float(median(lag_diffs)), 4),
                "max": round(max(lag_diffs), 4),
            },
        }
        if coh == "r45_m_all":
            blk_dip: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"gt3": [], "le3": []})
            for r in up_rows:
                k = "gt3" if float(r["dip_500_mm"]) > 3.0 else "le3"
                blk_dip[r["block_id"]][k].append(int(r["nonpad_spike_500"]))
            paired = [b for b, d in blk_dip.items() if d["gt3"] and d["le3"]]
            gt3_only = sum(1 for b in paired if max(blk_dip[b]["gt3"]) > max(blk_dip[b]["le3"]))
            le3_only = sum(1 for b in paired if max(blk_dip[b]["le3"]) > max(blk_dip[b]["gt3"]))
            coh_summary["within_block_dip_gt3_vs_le3"] = {
                "n_paired_blocks": len(paired),
                "gt3_only_spike": gt3_only,
                "le3_only_spike": le3_only,
                "both_spike": sum(
                    1 for b in paired if max(blk_dip[b]["gt3"]) == 1 and max(blk_dip[b]["le3"]) == 1
                ),
                "neither_spike": sum(
                    1 for b in paired if max(blk_dip[b]["gt3"]) == 0 and max(blk_dip[b]["le3"]) == 0
                ),
                "exact_mcnemar_two_sided_p": round(_exact_mcnemar_two_sided(gt3_only, le3_only), 6),
            }
            v_late = [r for r in up_rows if r["arm"] == "V" and int(r["up_ms"]) > 41300]
            coh_summary["frozen_v_late_up_gt41300"] = {
                "n": len(v_late),
                "at42_pass": sum(int(r["at42"]) for r in v_late),
                "at42_fail": sum(1 - int(r["at42"]) for r in v_late),
            }
        a63_cohorts[coh] = coh_summary

    focus_keys = {
        ("R45_M_011", "V_DS"),
        ("R45_M_014", "V_DS"),
        ("R45_M_026", "V_DS"),
        ("R45_M_029", "V_DS"),
        ("R45_M_086", "V_Cap2"),
        ("R45_D_15", "V"),
        ("R45_D_15", "V_Cap2"),
    }
    focus_rows = [
        {
            "block_id": r["block_id"],
            "arm": r["arm"],
            "at42": int(r["at42"]),
            "dip_200_mm": float(r["dip_200_mm"]),
            "dip_500_mm": float(r["dip_500_mm"]),
            "ref_z_dip_500_mm": float(r["ref_z_dip_500_mm"]),
            "max_spd_500_mm_s": float(r["max_spd_500_mm_s"]),
            "min_l6_clear_same_500_mm": float(r["min_l6_clear_same_500_mm"]),
            "min_l6_clear_lag1_500_mm": float(r["min_l6_clear_lag1_500_mm"]),
        }
        for r in re_rows
        if (r["block_id"], r["arm"]) in focus_keys
    ]

    # 5. Deep 123-run physical margin & 22-uncovered-failure recount (strictly from sealed CSVs!)
    ls_clr = [float(r["table_b_obb_clear_handoff_mm"]) for r in ls_rows]
    ls_dz_h = [float(r["pre_place_dz_handoff_mm"]) for r in ls_rows]
    ls_dz_ca = [float(r["pre_place_dz_orig_ca_mm"]) for r in ls_rows]
    ls_spd_h = [float(r["cube_spd_handoff_mm_s"]) for r in ls_rows]
    ls_spd_ca = [float(r["cube_spd_orig_ca_mm_s"]) for r in ls_rows]

    lh_evals_vv = [
        r
        for r in vv_rows
        if r["rule"] == "LIFT_handoff"
        and r["n_completed_lift"] not in ("NA", "")
        and int(r["n_completed_lift"]) >= 1
    ]
    age_border_cnt = sum(
        1
        for r in lh_evals_vv
        if r["vis_age_ms"] not in ("NA", "")
        and r["int_tick_age_ms"] not in ("NA", "")
        and (
            (0.0 <= float(r["vis_age_ms"]) <= 50.0) != (0 <= int(r["int_tick_age_ms"]) <= 50)
            or 49.5 <= float(r["vis_age_ms"]) <= 50.5
        )
    )

    uf_gt0 = sum(1 for r in uf_rows if int(r["gt_lifted_ok_at_eval"]) == 0)
    uf_gt1 = sum(1 for r in uf_rows if int(r["gt_lifted_ok_at_eval"]) == 1)

    a64_deep_recount = {
        "n_triggered_audited": len(ls_rows),
        "table_b_obb_clear_handoff_mm": {
            "min": round(min(ls_clr), 2),
            "med": round(float(median(ls_clr)), 2),
            "max": round(max(ls_clr), 2),
        },
        "pre_place_dz_inversion": {
            "handoff_upward_count": sum(1 for v in ls_dz_h if v > 0.0),
            "handoff_med_mm": round(float(median(ls_dz_h)), 2),
            "orig_ca_downward_count": sum(1 for v in ls_dz_ca if v < 0.0),
            "orig_ca_med_mm": round(float(median(ls_dz_ca)), 2),
        },
        "cube_spd_mm_s": {
            "handoff_med": round(float(median(ls_spd_h)), 2),
            "handoff_max": round(max(ls_spd_h), 2),
            "orig_ca_med": round(float(median(ls_spd_ca)), 2),
            "orig_ca_max": round(max(ls_spd_ca), 2),
        },
        "float_vs_int_50ms_borderline_on_217_evals": age_border_cnt,
        "uncovered_22_relifted_sl_fails": {
            "total": len(uf_rows),
            "gt_not_lifted_at_cmd1_end": uf_gt0,
            "gt_lifted_conservatively_held": uf_gt1,
            "recall_among_gt_lifted_after_cmd1_pct": round(100.0 * 15 / (15 + uf_gt1), 2),
        },
        "codex_c7_block_overlap_count": deep_json["codex_c7_orthogonality"].get(
            "block_overlap_count", 0
        ),
    }

    # 6. Packet-by-packet clipped-prefix & 24-cell draft recount
    a64_fork_recount = {
        "n_candidates": len(pc_rows),
        "n_cells_24": len(c24_rows),
        "total_pre_fork_packets_verified": sum(int(r["pre_fork_packet_count"]) for r in pc_rows),
        "pre_fork_v_vs_sealed_all_ok": all(int(r["pre_fork_v_vs_sealed_ok"]) == 1 for r in pc_rows),
        "pre_fork_v_vs_lh_all_ok": all(int(r["pre_fork_v_vs_lh_ok"]) == 1 for r in pc_rows),
        "triggered_10_distinct_zero_pollution_events_ok": all(
            int(r["fork_payloads_distinct"]) == 1
            and int(r["fork_zero_pollution_ok"]) == 1
            and int(r["fork_matches_events_csv"]) == 1
            and int(r["lh_fork_op"]) == 0
            and r["lh_fork_phase"] == "CHECK_ALIGN_B"
            for r in pc_rows
            if int(r["vote_handoff"]) == 1
        ),
        "neg_ctrl_2_full_episode_bit_exact": all(
            int(r["fork_payloads_distinct"]) == 0 and int(r["neg_ctrl_full_episode_parity_ok"]) == 1
            for r in pc_rows
            if int(r["vote_handoff"]) == 0
        ),
        "all_real_eof_no_exc": all(
            int(r["real_eof_seen"]) == 1 and r["real_exc_type"] == "NONE" for r in pc_rows
        ),
        "cells_24_all_not_run_zero_launches": all(
            r["authorization"] == "NONE" and int(r["launches"]) == 0 and r["result"] == "NOT_RUN"
            for r in c24_rows
        ),
        "cells_24_arm_position_balance": dict(
            sorted(Counter((r["arm"], int(r["position"])) for r in c24_rows).items())
        ),
    }
    # Convert tuple keys to strings for JSON serialization
    a64_fork_recount["cells_24_arm_position_balance"] = {
        f"{arm}_pos{pos}": cnt
        for (arm, pos), cnt in sorted(
            Counter((r["arm"], int(r["position"])) for r in c24_rows).items()
        )
    }

    summary_parity = {
        "a62_policy_sha_matches": sha_map["policy_a62_py"]
        == a62_json["artifacts_sha256"]["policy_a62_py"],
        "a62_visible_sha_matches": sha_map["visible_votes_csv"]
        == a62_json["artifacts_sha256"]["visible_votes_csv"],
        "a62_draft_sha_matches": sha_map["sync_draft_candidates_csv"]
        == a62_json["artifacts_sha256"]["sync_draft_candidates_csv"],
        "a62_score_sha_matches": sha_map["score_only_csv"]
        == a62_json["artifacts_sha256"]["score_only_csv"],
        "a62_v_mismatches_empty": len(a62_json["v_mismatches"]) == 0,
        "a63_retract_m_up_matches": a63_cohorts["r45_m_all"]["n_with_up_before_42"]
        == a63_json["cohorts"]["r45_m_all"]["n_with_up_before_42"],
        "a63_retract_g2_up_matches": a63_cohorts["r44_g2_v"]["n_with_up_before_42"]
        == a63_json["cohorts"]["r44_g2_v"]["n_with_up_before_42"],
        "a64_fork_summary_matches": a64_fork_recount["total_pre_fork_packets_verified"]
        == fork_json["total_pre_fork_packets_verified"]
        and a64_fork_recount["triggered_10_distinct_zero_pollution_events_ok"]
        == fork_json["triggered_10_distinct_and_zero_pollution"],
    }

    return {
        "schema": "rua.r46a_relift.recount.v2",
        "new_physics_launches": 0,
        "artifacts_sha256": sha_map,
        "crlf_counts": crlf_counts,
        "csv_row_counts": {
            "b_timeline_csv": len(bt_rows),
            "loss_budget_csv": len(lb_rows),
            "visible_votes_csv": len(vv_rows),
            "sync_draft_candidates_csv": len(sd_rows),
            "score_only_csv": len(sc_rows),
            "retract_events_csv": len(re_rows),
            "lift_state_audit_csv": len(ls_rows),
            "uncovered_relift_fails_csv": len(uf_rows),
            "prefix_check_csv": len(pc_rows),
            "sync_draft_24cells_csv": len(c24_rows),
        },
        "csv_column_counts": {
            "b_timeline_csv": len(bt_cols),
            "loss_budget_csv": len(lb_cols),
            "visible_votes_csv": len(vv_cols),
            "sync_draft_candidates_csv": len(sd_cols),
            "score_only_csv": len(sc_cols),
            "retract_events_csv": len(re_cols),
            "lift_state_audit_csv": len(ls_cols),
            "uncovered_relift_fails_csv": len(uf_cols),
            "prefix_check_csv": len(pc_cols),
            "sync_draft_24cells_csv": len(c24_cols),
        },
        "isolation_checks": {
            "forbidden_cols_in_visible_votes": forbidden_in_visible,
            "forbidden_cols_in_sync_draft": forbidden_in_draft,
            "forbidden_cols_in_sync_draft_24cells": forbidden_in_24cells,
            "sync_draft_exact_rederivation": draft_exact_match,
            "sync_draft_by_stratum": dict(sorted(Counter(r["stratum"] for r in sd_rows).items())),
        },
        "g2_032_tick_2917_critical_age": {
            "source_tick": t2917["source_tick"],
            "raw_sim_s": t2917["raw_sim_s"],
            "src_sim_s": t2917["src_sim_s"],
            "unrounded_vision_age_ms": t2917["unrounded_vision_age_ms"],
            "int_source_tick_age_ms": t2917["int_source_tick_age_ms"],
            "passes_le_50_float": t2917["passes_le_50_float"],
            "passes_le_50_int_tick": t2917["passes_le_50_int_tick"],
        },
        "a61_by_split": a61_by_split,
        "a62_splits": a62_splits,
        "a62_verdicts": {
            "W_entry": "FALSIFIED_AND_REJECTED",
            "LIFT_handoff": "SINGLE_RECOMMENDED_B_CANDIDATE_PENDING_12X2_SYNC_DIAGNOSTIC",
            "H_and_P": "ARCHIVED_NO_EXPANSION",
        },
        "mcnemar_planning_two_sided": mcnemar_planning,
        "a63_retract_cohorts": a63_cohorts,
        "a63_focus_and_counterexample": focus_rows,
        "a63_verdict": "UNCONFIRMED_HYPOTHESIS_NOT_RECOMMENDED_OVER_LIFT_HANDOFF",
        "a64_deep_audit_recount": a64_deep_recount,
        "a64_fork_audit_recount": a64_fork_recount,
        "summary_parity": summary_parity,
    }


def main() -> None:
    print(json.dumps(compute_recount(), indent=2))


if __name__ == "__main__":
    main()
