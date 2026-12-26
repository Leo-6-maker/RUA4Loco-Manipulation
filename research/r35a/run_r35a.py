"""Pre-Registered Execution & Prefix-Verification Driver for SYS0-R35-A (Gates G1 & G2).

Must be launched under the shared physical experiment lock:
  flock -n "$HOME/.cache/rua/r35-physics.lock" uv run --locked python research/r35a/run_r35a.py --campaign <tag> --gate G1

Never overwrites an existing run directory. Reads historical R34 outputs strictly read-only
for anchor verification, executes independent cold-start counterfactual branches, checks full
pre-fork hidden-state SHA256 digests, scores anonymously via scoring35a.py, and exports
reports/r35a/{manifest.json, episodes.csv, branches.csv, prefix_checks.csv, events.jsonl}.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
from common35a import (
    OUT_ROOT,
    REPO_ROOT,
    ensure_isolated_cache_template,
    run_isolated_r35a_episode,
    sha256_file,
    verify_r35a_build_and_assets,
)
from policies35a import CounterfactualR35AController
from scoring35a import extract_anonymous_physics, score_r35a_episode

R35A_DIR = REPO_ROOT / "research/r35a"
REPORTS_DIR = REPO_ROOT / "reports/r35a"
LOCK_MANIFEST = R35A_DIR / "lock_manifest.json"
MATRIX_JSON = R35A_DIR / "matrix.json"
R34_HIST_ROOT = Path("/home/leon/projects/rua-sys0-r34-decision/outputs/SYS0-R34")


def verify_g0_lock() -> dict[str, Any]:
    if not LOCK_MANIFEST.exists():
        raise RuntimeError(f"Missing G0 lock manifest: {LOCK_MANIFEST}; run lock_g0.py first.")
    lock = json.loads(LOCK_MANIFEST.read_text(encoding="utf-8"))
    for rel, expected in lock["locked_files_sha256"].items():
        actual = sha256_file(REPO_ROOT / rel)
        if actual != expected:
            raise RuntimeError(f"G0 lock mismatch on {rel}: actual={actual} != expected={expected}")
    return lock


def _git_info() -> dict[str, Any]:
    def _run(args: list[str]) -> str:
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()

    return {
        "head_sha": _run(["rev-parse", "HEAD"]),
        "branch": _run(["rev-parse", "--abbrev-ref", "HEAD"]),
        "baseline_main_sha": _run(["rev-parse", "origin/main"]),
        "codex_branch_sha": _run(["rev-parse", "origin/engineering/r35b-codex"]),
        "dirty": bool(_run(["status", "--porcelain"])),
    }


def _compare_states_prefix(path_a: Path, path_b: Path, stop_k_exclusive: int) -> dict[str, Any]:
    """Compare deterministic physics cols 0..62 of two states.bin files strictly for k < stop_k_exclusive."""
    if not path_a.exists() or not path_b.exists():
        return {"comparable": False, "reason": "missing_file"}
    a = np.fromfile(path_a, dtype=np.float64).reshape(-1, 64)
    b = np.fromfile(path_b, dtype=np.float64).reshape(-1, 64)
    sa = a[a[:, 0] < stop_k_exclusive, :63]
    sb = b[b[:, 0] < stop_k_exclusive, :63]
    n_min = min(len(sa), len(sb))
    if len(sa) != len(sb) or n_min == 0:
        return {
            "comparable": False,
            "reason": f"len_mismatch:{len(sa)}_vs_{len(sb)}",
            "n_steps_a": len(sa),
            "n_steps_b": len(sb),
        }
    diff = np.abs(sa - sb)
    max_diff = float(np.max(diff))
    if max_diff == 0.0:
        return {
            "comparable": True,
            "exact_match": True,
            "n_steps": n_min,
            "max_abs_diff": 0.0,
            "first_diff_step": None,
            "first_diff_col": None,
        }
    nz = np.argwhere(diff > 0.0)
    r0, c0 = int(nz[0, 0]), int(nz[0, 1])
    return {
        "comparable": True,
        "exact_match": False,
        "n_steps": n_min,
        "max_abs_diff": max_diff,
        "first_diff_step": int(round(sa[r0, 0])),
        "first_diff_col": c0,
    }


def _compare_states_window(
    path_a: Path, path_b: Path, start_k: int, n_steps: int
) -> dict[str, Any]:
    if not path_a.exists() or not path_b.exists():
        return {"comparable": False, "reason": "missing_file"}
    a = np.fromfile(path_a, dtype=np.float64).reshape(-1, 64)
    b = np.fromfile(path_b, dtype=np.float64).reshape(-1, 64)
    sa = a[(a[:, 0] >= start_k) & (a[:, 0] < start_k + n_steps), :63]
    sb = b[(b[:, 0] >= start_k) & (b[:, 0] < start_k + n_steps), :63]
    if len(sa) != n_steps or len(sb) != n_steps:
        return {"comparable": False, "reason": f"window_len:{len(sa)}_vs_{len(sb)}"}
    diff = np.abs(sa - sb)
    max_diff = float(np.max(diff))
    if max_diff == 0.0:
        return {
            "comparable": True,
            "exact_match": True,
            "n_steps": n_steps,
            "max_abs_diff": 0.0,
            "first_diff_step": None,
            "first_diff_col": None,
        }
    nz = np.argwhere(diff > 0.0)
    r0, c0 = int(nz[0, 0]), int(nz[0, 1])
    return {
        "comparable": True,
        "exact_match": False,
        "n_steps": n_steps,
        "max_abs_diff": max_diff,
        "first_diff_step": int(round(sa[r0, 0])),
        "first_diff_col": c0,
    }


def _compare_events_prefix(path_a: Path, path_b: Path, stop_tick_exclusive: int) -> bool:
    def _load(p: Path) -> list[tuple[str, ...]]:
        out = []
        with p.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if int(r["tick"]) < stop_tick_exclusive:
                    # Exclude wall-clock mono_ns column
                    out.append(
                        (
                            r["tick"],
                            r["step"],
                            r["sim_time"],
                            r["event"],
                            r["id"],
                            r["epoch"],
                            r["dx"],
                            r["dy"],
                            r["dz"],
                            r["dur"],
                            r["grip"],
                        )
                    )
        return out

    return _load(path_a) == _load(path_b)


def _execute_cell(args: tuple[str, dict[str, Any], dict[str, Any]]) -> dict[str, Any]:
    campaign_runs_str, cell, state = args
    run_dir = Path(campaign_runs_str) / cell["run_id"]
    eval_path = run_dir / "eval_r35a.json"
    if (
        eval_path.exists()
        and (run_dir / "states.bin").exists()
        and (run_dir / "agent_report.json").exists()
    ):
        # Clean resume of already-finished cell inside this campaign (NEVER overwrites!)
        return json.loads(eval_path.read_text(encoding="utf-8"))

    scenario = {
        "run_id": cell["run_id"],
        "case_key": cell["case_key"],
        "batch": cell["batch"],
        "gate": cell["gate"],
        "branch": cell["branch"],
        "arm": cell["arm"],
        "orig_id": cell["orig_id"],
        "family": state["family"],
        "seed_idx": state["seed_idx"],
        "phase": state["phase"],
        "shift": state["shift"],
        "obs_mode": state["obs_mode"],
        "duration_ticks": state["duration_ticks"],
        "disturbances": state["disturbances"],
        "expect_refusal": state["expect_refusal"],
        "public_task": state["public_task"],
        "init_grip": 0.044,
        "expected_origin_step": cell["expected_origin_step"],
        "expected_fork_k": cell["expected_fork_k"],
        "expected_fork_tick": cell["expected_fork_tick"],
    }
    scene_path = REPO_ROOT / state["scene_rel"]
    rep = run_isolated_r35a_episode(
        run_dir,
        scenario,
        scene_path,
        CounterfactualR35AController,
        extend_hold=bool(cell["extend_hold"]),
        extra_cycles=int(cell["extra_cycles"]),
        freeze_task_tick=int(cell["freeze_task_tick"]),
        checkpoint_tick=int(cell["expected_fork_tick"]),
    )
    phys = extract_anonymous_physics(run_dir)
    scored = score_r35a_episode(
        phys,
        target_slot_xy=state["public_task"]["slot_b_xy"],
        layout=str(state["public_task"].get("layout", "two_station_parallel")),
        report=rep,
        fork_tick=int(cell["expected_fork_tick"]),
        branch=cell["branch"],
    )
    out = {
        "run_id": cell["run_id"],
        "case_key": cell["case_key"],
        "batch": cell["batch"],
        "gate": cell["gate"],
        "route": "r35a",
        "condition": f"{state['suite_prefix']}_{state['obs_mode']}",
        "policy": f"R35A_{cell['branch']}",
        "branch": cell["branch"],
        "arm": cell["arm"],
        "orig_id": cell["orig_id"],
        "transport": "direct_testbed35a",
        "seed": f"s{state['seed_idx']}(p{state['phase']},sh{state['shift']})",
        "obs_mode": state["obs_mode"],
        "layout": str(state["public_task"].get("layout", "two_station_parallel")),
        "expected_origin_step": cell["expected_origin_step"],
        "expected_fork_k": cell["expected_fork_k"],
        "expected_fork_tick": cell["expected_fork_tick"],
        "actual_fork_tick": rep.get("fork_tick_actual"),
        "fork_record": rep.get("fork_record"),
        "plant_checkpoint_sha256": rep.get("plant_checkpoint_sha256"),
        "agent_checkpoint_sha256": rep.get("agent_checkpoint_sha256"),
        "wall_s": rep.get("wall_s"),
        "rc": rep.get("rc"),
        **scored,
    }
    eval_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def build_prefix_checks(
    campaign_runs: Path,
    states_by_key: dict[str, dict[str, Any]],
    results_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for case_key, st in states_by_key.items():
        orig_h1_id = f"R35A_{case_key}_orig_H1"
        orig_b1_id = f"R35A_{case_key}_orig_B1"
        if orig_h1_id not in results_by_id:
            continue
        fork_k = int(st["expected_fork_k"])
        fork_tick = int(st["expected_fork_tick"])
        h1_dir = campaign_runs / orig_h1_id
        b1_dir = campaign_runs / orig_b1_id

        # 1. Historical R34 anchor checks (orig_H1 vs hist H1, orig_B1 vs hist B1)
        for anchor_branch, rid, hist_name in (
            ("orig_H1", orig_h1_id, st["hist_H1_id"]),
            ("orig_B1", orig_b1_id, st["hist_B1_id"]),
        ):
            rdir = campaign_runs / rid
            hist_dir = R34_HIST_ROOT / st["hist_suite"] / hist_name
            pre_cmp = _compare_states_prefix(rdir / "states.bin", hist_dir / "states.bin", fork_k)
            full_cmp = _compare_states_prefix(rdir / "states.bin", hist_dir / "states.bin", 999999)
            rows.append(
                {
                    "case_key": case_key,
                    "batch": st["batch"],
                    "comparison": f"{anchor_branch}_vs_hist_R34",
                    "ref_run_id": hist_name,
                    "test_run_id": rid,
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "prefix_exact_to_k_minus_1": pre_cmp.get("exact_match", False),
                    "prefix_max_abs_diff": pre_cmp.get("max_abs_diff"),
                    "prefix_first_diff_step": pre_cmp.get("first_diff_step"),
                    "prefix_first_diff_col": pre_cmp.get("first_diff_col"),
                    "full_episode_exact": full_cmp.get("exact_match", False),
                    "full_max_abs_diff": full_cmp.get("max_abs_diff"),
                    "events_prefix_exact": _compare_events_prefix(
                        rdir / "events.csv", hist_dir / "events.csv", fork_tick
                    )
                    if (hist_dir / "events.csv").exists()
                    else None,
                    "plant_hidden_ckpt_match": None,
                    "agent_hidden_ckpt_match": None,
                    "hold_120_exact": None,
                    "notes": pre_cmp.get("reason", ""),
                }
            )

        # 2. Counterfactual branches (HOLD, ARM, BASE) vs orig_H1 at fork_k and full hidden state!
        h1_p_sha = results_by_id[orig_h1_id].get("plant_checkpoint_sha256")
        h1_a_sha = results_by_id[orig_h1_id].get("agent_checkpoint_sha256")
        for br in ("HOLD", "ARM", "BASE"):
            rid = f"R35A_{case_key}_{br}"
            if rid not in results_by_id:
                continue
            rdir = campaign_runs / rid
            pre_cmp = _compare_states_prefix(rdir / "states.bin", h1_dir / "states.bin", fork_k)
            ev_exact = _compare_events_prefix(rdir / "events.csv", h1_dir / "events.csv", fork_tick)
            p_match = bool(
                h1_p_sha and results_by_id[rid].get("plant_checkpoint_sha256") == h1_p_sha
            )
            a_match = bool(
                h1_a_sha and results_by_id[rid].get("agent_checkpoint_sha256") == h1_a_sha
            )
            h120_exact = None
            h120_note = ""
            if br == "HOLD":
                h120 = _compare_states_window(
                    rdir / "states.bin", h1_dir / "states.bin", fork_k, 120
                )
                h120_exact = h120.get("exact_match", False)
                if not h120_exact:
                    h120_note = f"hold120_diff={h120.get('max_abs_diff')}@{h120.get('first_diff_step')}:{h120.get('first_diff_col')}"
            rows.append(
                {
                    "case_key": case_key,
                    "batch": st["batch"],
                    "comparison": f"{br}_vs_orig_H1",
                    "ref_run_id": orig_h1_id,
                    "test_run_id": rid,
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "prefix_exact_to_k_minus_1": pre_cmp.get("exact_match", False),
                    "prefix_max_abs_diff": pre_cmp.get("max_abs_diff"),
                    "prefix_first_diff_step": pre_cmp.get("first_diff_step"),
                    "prefix_first_diff_col": pre_cmp.get("first_diff_col"),
                    "full_episode_exact": None,
                    "full_max_abs_diff": None,
                    "events_prefix_exact": ev_exact,
                    "plant_hidden_ckpt_match": p_match,
                    "agent_hidden_ckpt_match": a_match,
                    "hold_120_exact": h120_exact,
                    "notes": h120_note or pre_cmp.get("reason", ""),
                }
            )

        # 3. Also compare orig_B1 vs orig_H1 up to fork_k - 1!
        if orig_b1_id in results_by_id:
            pre_bh = _compare_states_prefix(b1_dir / "states.bin", h1_dir / "states.bin", fork_k)
            rows.append(
                {
                    "case_key": case_key,
                    "batch": st["batch"],
                    "comparison": "orig_B1_vs_orig_H1",
                    "ref_run_id": orig_h1_id,
                    "test_run_id": orig_b1_id,
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "prefix_exact_to_k_minus_1": pre_bh.get("exact_match", False),
                    "prefix_max_abs_diff": pre_bh.get("max_abs_diff"),
                    "prefix_first_diff_step": pre_bh.get("first_diff_step"),
                    "prefix_first_diff_col": pre_bh.get("first_diff_col"),
                    "full_episode_exact": None,
                    "full_max_abs_diff": None,
                    "events_prefix_exact": None,
                    "plant_hidden_ckpt_match": None,
                    "agent_hidden_ckpt_match": None,
                    "hold_120_exact": None,
                    "notes": pre_bh.get("reason", ""),
                }
            )
    return rows


def export_reports(
    campaign_tag: str,
    campaign_dir: Path,
    matrix: dict[str, Any],
    lock: dict[str, Any],
    build_manifest: dict[str, str],
    results_by_id: dict[str, dict[str, Any]],
    prefix_rows: list[dict[str, Any]],
    cmd_invoked: str,
    gates_run: list[str],
) -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    campaign_runs = campaign_dir / "runs"

    # 1. episodes.csv (full planned rows in deterministic matrix order, incl. ineligible ARM rows!)
    ep_cols = [
        "run_id",
        "case_key",
        "batch",
        "gate",
        "route",
        "condition",
        "policy",
        "branch",
        "transport",
        "seed",
        "origin_step",
        "fork_tick",
        "actual_fork_tick",
        "terminal_reason",
        "safety_stop",
        "at42",
        "streak42",
        "at44",
        "claim_tick",
        "verified_claim42",
        "late_claim",
        "false_claim",
        "active_regrasp_verified_42",
        "regrasp_dual_pad_lift_580",
        "first_qual_win_end_s",
        "retract_done_s",
        "whole_body_settled_s",
        "dt_fork_to_close_s",
        "dt_close_to_win_s",
        "dt_win_to_retract_s",
        "dt_win_to_claim_s",
        "post_fork_walk_cmds",
        "hybrid_walk_after_arm",
        "pure_arm_only",
        "hold_120_stable",
        "hold_to_42_stable",
        "hold_to_44_stable",
        "hold_natural_at42",
        "ticks_hold_u_verified",
        "task_path_m",
        "post_fork_path_m",
        "tail_42_44_path_m",
        "end42_xy_err_mm",
        "end42_sup",
        "end42_pad",
        "min_table_clearance_m",
        "evidence_sha256",
    ]
    ep_rows: list[dict[str, Any]] = []
    for cell in matrix["cells"]:
        rid = cell["run_id"]
        if rid in results_by_id:
            r = results_by_id[rid]
            ep_rows.append({k: r.get(k, "") for k in ep_cols})
        else:
            ep_rows.append(
                {
                    "run_id": rid,
                    "case_key": cell["case_key"],
                    "batch": cell["batch"],
                    "gate": cell["gate"],
                    "route": "r35a",
                    "branch": cell["branch"],
                    "policy": f"R35A_{cell['branch']}",
                    "transport": "direct_testbed35a",
                    "terminal_reason": "pending_not_executed",
                }
            )
    for ic in matrix["ineligible_cells"]:
        ep_rows.append(
            {
                "run_id": ic["run_id"],
                "case_key": ic["case_key"],
                "batch": ic["batch"],
                "gate": ic["gate"],
                "route": "r35a",
                "branch": ic["branch"],
                "policy": f"R35A_{ic['branch']}",
                "transport": "direct_testbed35a",
                "terminal_reason": f"ineligible:{ic['reason']}",
            }
        )
    with (REPORTS_DIR / "episodes.csv").open("w", encoding="utf-8", newline="") as cf:
        w = csv.DictWriter(cf, fieldnames=ep_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(ep_rows)

    # 2. branches.csv (15-state side-by-side counterfactual summary!)
    br_cols = [
        "rank",
        "batch",
        "case_key",
        "obs_mode",
        "layout",
        "expected_remain_s",
        "expected_dy_B_m",
        "orig_B1_at42",
        "orig_B1_reason",
        "orig_H1_reason",
        "HOLD_120_stable",
        "HOLD_42_stable",
        "HOLD_44_stable",
        "HOLD_natural_at42",
        "HOLD_obj_drift_mm",
        "HOLD_path_m",
        "ARM_status",
        "ARM_at42",
        "ARM_claim42",
        "ARM_first_win_s",
        "ARM_retract_s",
        "ARM_settle_s",
        "ARM_pure",
        "ARM_hybrid_walk",
        "ARM_path_m",
        "ARM_reason",
        "BASE_at42",
        "BASE_claim42",
        "BASE_first_win_s",
        "BASE_retract_s",
        "BASE_settle_s",
        "BASE_path_m",
        "BASE_reason",
    ]
    br_rows: list[dict[str, Any]] = []
    for st in matrix["states"]:
        ck = st["case_key"]
        ob = results_by_id.get(f"R35A_{ck}_orig_B1", {})
        oh = results_by_id.get(f"R35A_{ck}_orig_H1", {})
        ho = results_by_id.get(f"R35A_{ck}_HOLD", {})
        ar = results_by_id.get(f"R35A_{ck}_ARM", {})
        ba = results_by_id.get(f"R35A_{ck}_BASE", {})
        arm_status = (
            "ineligible_dy_gt_165mm" if st["batch"] == "B" else ("executed" if ar else "pending")
        )
        br_rows.append(
            {
                "rank": st["rank"],
                "batch": st["batch"],
                "case_key": ck,
                "obs_mode": st["obs_mode"],
                "layout": str(st["public_task"].get("layout", "two_station_parallel")),
                "expected_remain_s": st["expected_remain_s"],
                "expected_dy_B_m": st["expected_dy_B_m"],
                "orig_B1_at42": ob.get("at42", ""),
                "orig_B1_reason": ob.get("terminal_reason", ""),
                "orig_H1_reason": oh.get("terminal_reason", ""),
                "HOLD_120_stable": ho.get("hold_120_stable", ""),
                "HOLD_42_stable": ho.get("hold_to_42_stable", ""),
                "HOLD_44_stable": ho.get("hold_to_44_stable", ""),
                "HOLD_natural_at42": ho.get("hold_natural_at42", ""),
                "HOLD_obj_drift_mm": ho.get("hold_obj_drift_mm", ""),
                "HOLD_path_m": ho.get("task_path_m", ""),
                "ARM_status": arm_status,
                "ARM_at42": ar.get("at42", ""),
                "ARM_claim42": ar.get("verified_claim42", ""),
                "ARM_first_win_s": ar.get("first_qual_win_end_s", ""),
                "ARM_retract_s": ar.get("retract_done_s", ""),
                "ARM_settle_s": ar.get("whole_body_settled_s", ""),
                "ARM_pure": ar.get("pure_arm_only", ""),
                "ARM_hybrid_walk": ar.get("hybrid_walk_after_arm", ""),
                "ARM_path_m": ar.get("task_path_m", ""),
                "ARM_reason": ar.get("terminal_reason", ""),
                "BASE_at42": ba.get("at42", ""),
                "BASE_claim42": ba.get("verified_claim42", ""),
                "BASE_first_win_s": ba.get("first_qual_win_end_s", ""),
                "BASE_retract_s": ba.get("retract_done_s", ""),
                "BASE_settle_s": ba.get("whole_body_settled_s", ""),
                "BASE_path_m": ba.get("task_path_m", ""),
                "BASE_reason": ba.get("terminal_reason", ""),
            }
        )
    with (REPORTS_DIR / "branches.csv").open("w", encoding="utf-8", newline="") as cf:
        w = csv.DictWriter(cf, fieldnames=br_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(br_rows)

    # 3. prefix_checks.csv
    if prefix_rows:
        with (REPORTS_DIR / "prefix_checks.csv").open("w", encoding="utf-8", newline="") as cf:
            w = csv.DictWriter(cf, fieldnames=list(prefix_rows[0].keys()), lineterminator="\n")
            w.writeheader()
            w.writerows(prefix_rows)

    # 4. events.jsonl (decision, fork, safety, and anomaly summary events per executed run)
    ev_lines: list[str] = []
    for cell in matrix["cells"]:
        rid = cell["run_id"]
        if rid not in results_by_id:
            continue
        rdir = campaign_runs / rid
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        res = results_by_id[rid]
        origin_k = int(res["origin_step"])
        for idx, dec in enumerate(rep.get("decisions", [])):
            ev_lines.append(
                json.dumps(
                    {
                        "run_id": rid,
                        "sim_step": origin_k + 5 * int(dec["tick"]),
                        "tick": int(dec["tick"]),
                        "event": dec["point"],
                        "request_id": f"{rid}:dec:{idx}",
                        "epoch": None,
                        "phase": dec.get("choice", ""),
                        "reason": dec.get("reason", ""),
                        "evidence_id": res["evidence_sha256"][:16],
                        "meta": {
                            k: v
                            for k, v in dec.items()
                            if k not in ("tick", "point", "policy", "choice", "reason")
                        },
                    }
                )
            )
        if res.get("safety_stop") or res.get("indep_phys_violation"):
            ev_lines.append(
                json.dumps(
                    {
                        "run_id": rid,
                        "sim_step": origin_k + int(res["n_post_steps"]),
                        "tick": int(res["n_post_steps"] // 5),
                        "event": "SAFETY_STOP",
                        "request_id": f"{rid}:safety",
                        "epoch": None,
                        "phase": rep.get("final_phase", ""),
                        "reason": res.get("stop_reason", ""),
                        "evidence_id": res["evidence_sha256"][:16],
                    }
                )
            )
    (REPORTS_DIR / "events.jsonl").write_text(
        "\n".join(ev_lines) + ("\n" if ev_lines else ""), encoding="utf-8"
    )

    # 5. manifest.json (ALL common minimum fields required by NEXT.md!)
    git_inf = _git_info()
    executed_ids = [c["run_id"] for c in matrix["cells"] if c["run_id"] in results_by_id]
    manifest = {
        "route": "R35-A",
        "owner": "agy",
        "campaign_tag": campaign_tag,
        "gates_completed": gates_run,
        "git": git_inf,
        "protocol_sha256": lock["locked_files_sha256"]["research/r35a/PROTOCOL.md"],
        "matrix_sha256": lock["locked_files_sha256"]["research/r35a/matrix.json"],
        "scorer_sha256": lock["locked_files_sha256"]["research/r35a/scoring35a.py"],
        "lock_manifest_sha256": sha256_file(LOCK_MANIFEST),
        "build_assets_sha256": build_manifest,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "numpy": np.__version__,
        },
        "rng_streams": {
            "deployable_obs_seed_formula": "int(sha256(f'obs_{case_key}')[:8], 16)",
            "command_token_formula": "int(sha256(f'{orig_id}_{arm}')[:7], 16)",
        },
        "command": cmd_invoked,
        "planned_counts": matrix["counts"],
        "actual_counts": {
            "executed_cells": len(executed_ids),
            "pending_cells": len(matrix["cells"]) - len(executed_ids),
            "ineligible_arm_cells": len(matrix["ineligible_cells"]),
            "safety_stops": sum(1 for r in results_by_id.values() if r.get("safety_stop")),
            "false_claims": sum(1 for r in results_by_id.values() if r.get("false_claim")),
        },
        "exceptions_and_reruns": [],
        "artifacts_sha256": {
            "episodes.csv": sha256_file(REPORTS_DIR / "episodes.csv"),
            "branches.csv": sha256_file(REPORTS_DIR / "branches.csv"),
            "prefix_checks.csv": sha256_file(REPORTS_DIR / "prefix_checks.csv")
            if prefix_rows
            else None,
            "events.jsonl": sha256_file(REPORTS_DIR / "events.jsonl"),
        },
    }
    (REPORTS_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--campaign",
        required=True,
        help="Unique campaign tag under ~/rua-outputs/r35a/ (never reuses old R34 dirs)",
    )
    ap.add_argument("--gate", choices=["G1", "G2", "ALL"], default="G1")
    ap.add_argument(
        "--case",
        default="",
        help="Optional single case_key filter (e.g. C34_F7_late_time_infeasible_b_s0)",
    )
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()

    build_manifest = verify_r35a_build_and_assets()
    lock = verify_g0_lock()
    ensure_isolated_cache_template()

    matrix = json.loads(MATRIX_JSON.read_text(encoding="utf-8"))
    states_by_key = {s["case_key"]: s for s in matrix["states"]}

    campaign_dir = OUT_ROOT / f"campaign_{args.campaign}"
    campaign_runs = campaign_dir / "runs"
    campaign_runs.mkdir(parents=True, exist_ok=True)

    target_gates = ["G1"] if args.gate == "G1" else (["G2"] if args.gate == "G2" else ["G1", "G2"])
    selected = [
        c
        for c in matrix["cells"]
        if c["gate"] in target_gates and (not args.case or c["case_key"] == args.case)
    ]

    t0 = time.monotonic()
    print(
        f"[SYS0-R35-A] campaign={args.campaign} gate={args.gate} case={args.case or 'ALL'} | "
        f"selected={len(selected)} cells (workers={args.workers}) | lock_sha={sha256_file(LOCK_MANIFEST)[:12]}",
        flush=True,
    )

    # Load any already-completed cells in this campaign (so G2 appends cleanly to G1 without overwriting!)
    results_by_id: dict[str, dict[str, Any]] = {}
    for cell in matrix["cells"]:
        ev_p = campaign_runs / cell["run_id"] / "eval_r35a.json"
        if ev_p.exists():
            results_by_id[cell["run_id"]] = json.loads(ev_p.read_text(encoding="utf-8"))

    to_run = [c for c in selected if c["run_id"] not in results_by_id]
    print(
        f"  already_done={len(selected) - len(to_run)} | launching={len(to_run)} fresh cold-start runs...",
        flush=True,
    )

    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(_execute_cell, (str(campaign_runs), c, states_by_key[c["case_key"]])): c[
                "run_id"
            ]
            for c in to_run
        }
        done_n = 0
        for fut in as_completed(futs):
            res = fut.result()
            results_by_id[res["run_id"]] = res
            done_n += 1
            print(
                f"  [{done_n:2d}/{len(to_run)}] {res['run_id']:<44} at42={int(res['at42'])} "
                f"claim42={int(res['verified_claim42'])} safe={int(res['safety_ok'])} "
                f"win={res['first_qual_win_end_s']} path={res['task_path_m']:.2f}m "
                f"reason={res['terminal_reason']}",
                flush=True,
            )

    prefix_rows = build_prefix_checks(campaign_runs, states_by_key, results_by_id)
    gates_done = sorted({r["gate"] for r in results_by_id.values()})
    cmd_str = " ".join(sys.argv)
    export_reports(
        args.campaign,
        campaign_dir,
        matrix,
        lock,
        build_manifest,
        results_by_id,
        prefix_rows,
        cmd_str,
        gates_done,
    )
    print(
        f"\n[DONE] Wall={time.monotonic() - t0:.1f}s | Exported reports/r35a/ ({len(results_by_id)}/67 cells completed)."
    )


if __name__ == "__main__":
    main()
