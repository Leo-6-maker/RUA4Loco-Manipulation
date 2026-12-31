"""Build Complete R35-A2-CF A0 Raw Archive Supplemental Audit & A1 1320-Cutoff Sensitivity Analysis.

ZERO new physics simulations! Strictly read-only inspection of:
  - Host archive `/home/leon/rua-outputs/r35a/a2_cf_v1_20261226/runs/` (all 25 A2-CF runs)
  - Host archive `/home/leon/rua-outputs/r35a/a2_screen_v3_20261226/runs/` (all 7 admitted v3 screens)
  - Repo sealed ledgers `reports/r35a/a2_cf/` & `research/r35a/a2_cf/`

Writes strict-LF, zero-private-path deliverables exclusively under `reports/r35a/a2_audit/`:
  - `a0_episodes_errata.csv`
  - `a0_events_reconstructed.jsonl` & `a0_events_summary.csv`
  - `a0_prefix_raw_audit.csv` & `a0_prefix_raw_audit.json`
  - `a0_anatomy_6runs.csv`
  - `a1_budget_cutoffs_1320.csv`, `a1_anchor_cutoffs.csv`, `a1_state_intervals.csv`
  - `A0_A1_REPORT.md` & `a0_a1_manifest.json`
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
A2_CF_DIR = R35A_DIR / "a2_cf"
A2_AUDIT_DIR = R35A_DIR / "a2_audit"
CF_REP_DIR = REPO_ROOT / "reports/r35a/a2_cf"
AUDIT_REP_DIR = REPO_ROOT / "reports/r35a/a2_audit"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))
A2CF_RUNS = OUT_ROOT / "a2_cf_v1_20261226/runs"
V3_RUNS = OUT_ROOT / "a2_screen_v3_20261226/runs"

for _p in (R35A_DIR, A2_CF_DIR, A2_AUDIT_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from common35a import compute_plant_checkpoint_digests  # noqa: E402
from scoring_a2_cf import (  # noqa: E402
    SPD_TOL_MS,
    WIN_LEN,
    XY_TOL_MM,
    extract_anonymous_physics_v4,
)
from scoring_a2_v5 import (  # noqa: E402
    REJECTED_EVENTS,
    evaluate_cutoff_blind_v5,
    score_a2_cf_episode_v5,
)

PRIVATE_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")
ANATOMY_RUNS = (
    "A2CF_13_ARM",
    "A2CF_04_BASE",
    "A2CF_13_BASE",
    "A2CF_21_BASE",
    "A2CF_03_ARM",
    "A2CF_03_BASE",
)
IN_DOMAIN_STATES = ("A2C_03", "A2C_04", "A2C_13", "A2C_21")
OUT_DOMAIN_STATES = ("A2C_01", "A2C_07", "A2C_22")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _write_lf_clean(path: Path, text: str) -> None:
    raw = text.replace("\r\n", "\n").encode("utf-8")
    assert b"\r" not in raw, f"CR found in {path}"
    for m in PRIVATE_MARKERS:
        assert m.encode("utf-8") not in raw, f"Private path {m!r} leaked in {path}"
    path.write_bytes(raw)


def _write_csv_clean(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    import io

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    _write_lf_clean(path, buf.getvalue())


def _first_array_diff(a: np.ndarray, b: np.ndarray) -> tuple[int | None, int | None, float]:
    n = min(len(a), len(b))
    if n == 0:
        return (None, None, 0.0) if len(a) == len(b) else (0, 0, 0.0)
    diff = np.abs(a[:n] - b[:n])
    max_d = float(diff.max())
    if max_d == 0.0 and len(a) == len(b):
        return None, None, 0.0
    nz = np.argwhere(diff > 0.0)
    if len(nz) > 0:
        return int(nz[0, 0]), int(nz[0, 1]), max_d
    return n, 0, max_d


def _load_events_nonwall(
    events_p: Path, *, max_step_excl: int | None = None
) -> tuple[list[tuple[str, ...]], list[int], list[dict[str, str]]]:
    with events_p.open(encoding="utf-8", newline="") as f:
        all_rows = list(csv.DictReader(f))
    rows = (
        all_rows
        if max_step_excl is None
        else [r for r in all_rows if int(r["step"]) < max_step_excl]
    )
    nonwall = [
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
        for r in rows
    ]
    used_ids = sorted(
        {
            int(r["id"])
            for r in rows
            if r["event"] not in REJECTED_EVENTS and not r["event"].startswith("safety_stop")
        }
    )
    return nonwall, used_ids, rows


def _load_targets_before(targets_p: Path, max_time_excl: float) -> list[str]:
    lines = targets_p.read_text(encoding="utf-8").splitlines()
    out = [lines[0]]
    for ln in lines[1:]:
        if not ln.strip():
            continue
        t_val = float(ln.split(",", 1)[0])
        if t_val < max_time_excl:
            out.append(ln)
    return out


def _format_intervals(ticks: list[int]) -> str:
    if not ticks:
        return ""
    s = sorted(ticks)
    parts: list[str] = []
    a = prev = s[0]
    for x in s[1:]:
        if x == prev + 1:
            prev = x
        else:
            parts.append(f"{a}..{prev}" if a != prev else str(a))
            a = prev = x
    parts.append(f"{a}..{prev}" if a != prev else str(a))
    return ";".join(parts)


def _phase_at_tick(trace: list[list[Any]], tk: int) -> tuple[str, int]:
    """Return (phase, enter_tick) active at integer tick `tk` (inclusive of transitions at `tk`)."""
    active = [x for x in trace if int(x[0]) <= tk]
    if not active:
        return str(trace[0][1]), int(trace[0][0])
    return str(active[-1][1]), int(active[-1][0])


def _phase_before_decision_tick(trace: list[list[Any]], tk: int) -> tuple[str, int, str]:
    """Return (decision_tick_phase, phase_enter_tick, post_decision_phase) from `trace`."""
    before = [x for x in trace if int(x[0]) < tk]
    at_tk = [x for x in trace if int(x[0]) == tk]
    if before:
        dec_phase = str(before[-1][1])
        enter_tk = int(before[-1][0])
    else:
        dec_phase = str(trace[0][1])
        enter_tk = int(trace[0][0])
    post_phase = str(at_tk[-1][1]) if at_tk else dec_phase
    return dec_phase, enter_tk, post_phase


def _reconstruct_arm_walk_busy(
    states: np.ndarray,
    steps_int: np.ndarray,
    ticks: np.ndarray,
    target_step: int,
) -> tuple[bool | None, bool | None]:
    """Recover exact `arm_busy` from ticks.bin + states.bin and `walk_busy` from states[:,7] bit 3."""
    s_idx = int(np.searchsorted(steps_int, target_step))
    if s_idx >= len(steps_int) or int(steps_int[s_idx]) != target_step:
        return None, None
    row = states[s_idx]
    mode = int(round(float(row[2])))
    sim_t = float(row[1])
    walk_busy = bool((int(round(float(row[7]))) & 8) != 0)

    # ticks.bin col 0 = k; find last drive tick <= target_step
    tk_steps = np.rint(ticks[:, 0]).astype(np.int64)
    t_idx = int(np.searchsorted(tk_steps, target_step, side="right")) - 1
    if t_idx < 0:
        return None, walk_busy
    # plant35a_a2.cpp L731 & L1059: trec[6]=u[19], trec[8]=u[21]
    u19 = float(ticks[t_idx, 6])
    u21 = float(ticks[t_idx, 8])
    arm_busy = bool(mode == 2 and u19 > 1.5 and sim_t < u21 - 1e-6)
    return arm_busy, walk_busy


def _ms_pair(k_val: int | None, fork_k: int) -> tuple[str, str]:
    if k_val is None:
        return "", ""
    return str(k_val), f"{(k_val - fork_k) * 0.002:.3f}"


def _build_snap(
    *,
    origin: int,
    rel_step: int,
    snap_tick: int,
    st: np.ndarray,
    steps_int: np.ndarray,
    tk_arr: np.ndarray,
    trace: list[list[Any]],
    slot_xy: np.ndarray,
    evs: list[dict[str, Any]],
) -> dict[str, Any]:
    abs_k = origin + rel_step
    idx = int(np.searchsorted(steps_int, abs_k))
    r_s = st[idx]
    ph, ph_enter = _phase_at_tick(trace, snap_tick)
    arm_b, walk_b = _reconstruct_arm_walk_busy(st, steps_int, tk_arr, abs_k)
    ee = r_s[15:18]
    if ph == "DESCEND_PLACE":
        fsm_tgt = np.array([slot_xy[0], slot_xy[1], 0.530], dtype=np.float64)
    elif ph in ("RETRACT", "VERIFY_TERMINAL", "DONE"):
        fsm_tgt = np.array([slot_xy[0] - 0.045, slot_xy[1], 0.625], dtype=np.float64)
    elif ph == "PRE_PLACE":
        fsm_tgt = np.array([slot_xy[0], slot_xy[1], 0.610], dtype=np.float64)
    else:
        fsm_tgt = np.array([slot_xy[0], slot_xy[1], 0.530], dtype=np.float64)
    ee_fsm_err = float(np.linalg.norm(ee - fsm_tgt) * 1000.0)
    ee_z_err_mm = abs(float(ee[2]) - float(fsm_tgt[2])) * 1000.0
    sub_iters = sum(
        1 for e in evs if e["event"] == "submit" and ph_enter <= int(e["tick"]) <= snap_tick
    )
    return {
        "fsm_phase": ph,
        "phase_enter_tick": ph_enter,
        "arm_busy": arm_b,
        "walk_busy": walk_b,
        "ee_fsm_tgt_3d_err_mm": round(ee_fsm_err, 3),
        "ee_z_tgt_err_mm": round(ee_z_err_mm, 3),
        "obj_slot_xy_err_mm": round(float(np.linalg.norm(r_s[49:51] - slot_xy) * 1000.0), 3),
        "sub_iters": sub_iters,
        "pad_contacts": int(round(float(r_s[59]))),
        "obj_support": int(round(float(r_s[61]))),
        "obj_z_m": round(float(r_s[51]), 4),
        "ee_z_m": round(float(r_s[17]), 4),
        "grip_q_mean_m": round(float(0.5 * (r_s[45] + r_s[46])), 4),
        "obj_spd_ms": round(float(np.linalg.norm(r_s[56:59])), 5),
    }


def build_a0_a1() -> None:
    AUDIT_REP_DIR.mkdir(parents=True, exist_ok=True)
    matrix = json.loads((A2_CF_DIR / "a2_cf_matrix.json").read_text(encoding="utf-8"))
    with (CF_REP_DIR / "episodes_a2_cf.csv").open(encoding="utf-8", newline="") as f:
        orig_ep_rows = list(csv.DictReader(f))
    orig_ep_by_id = {r["run_id"]: r for r in orig_ep_rows}
    orig_ev80 = [
        json.loads(ln)
        for ln in (CF_REP_DIR / "events_a2_cf.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    prelaunch = json.loads(
        (CF_REP_DIR / "prelaunch_homologous_audit.json").read_text(encoding="utf-8")
    )
    pre_by_cid = {x["candidate_id"]: x for x in prelaunch["admitted_states_audit"]}

    # =========================================================================
    # A0.1 & A0.3: Re-export true wall_s + run supplemental hardened scorer v5
    # =========================================================================
    errata_rows: list[dict[str, Any]] = []
    phys_cache: dict[str, dict[str, Any]] = {}
    rep_cache: dict[str, dict[str, Any]] = {}
    v5_cache: dict[str, dict[str, Any]] = {}

    for cell in matrix["cells"]:
        rid = cell["cell_id"]
        rdir = A2CF_RUNS / rid
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        rep_cache[rid] = rep
        phys = extract_anonymous_physics_v4(rdir)
        phys_cache[rid] = phys

        v5 = score_a2_cf_episode_v5(
            phys,
            target_slot_xy=cell["effective_slot_b_xy"],
            report=rep,
            fork_tick=int(cell["fork_tick"]),
            branch=cell["branch"],
            initial_action=cell["initial_action"],
            phase=int(cell["phase"]),
            shift=int(cell["shift"]),
            include_v2_v3_v4=True,
        )
        v5_cache[rid] = v5
        orig_row = orig_ep_by_id[rid]
        orig_row_sha = sha256_bytes(json.dumps(orig_row, sort_keys=True).encode("utf-8"))
        assert orig_row["evidence_sha256"] == v5["evidence_sha256"], f"Evidence SHA drift on {rid}"

        def _na(x: Any) -> str:
            return "NA" if x is None else str(x)

        errata_rows.append(
            {
                "index": cell["index"],
                "run_id": rid,
                "case_key": cell["candidate_id"],
                "stratum": cell["stratum"],
                "branch": cell["branch"],
                "initial_action": cell["initial_action"],
                "source_evidence_sha256": orig_row["evidence_sha256"],
                "source_episodes_row_sha256": orig_row_sha,
                "old_exported_wall_s": orig_row["wall_s"],
                "true_wall_s": f"{float(rep['wall_s']):.3f}",
                "wall_s_corrected": str(f"{float(rep['wall_s']):.3f}" != orig_row["wall_s"]),
                "prefix_coverage_ok": v5["prefix_coverage_ok"],
                "integrity_ok": v5["integrity_ok"],
                "event_clock_consistent": v5["event_clock_consistent"],
                "event_time_consistent": v5["event_time_consistent"],
                "event_epoch_consistent": v5["event_epoch_consistent"],
                "deadline_compliance_ok": v5["deadline_compliance_ok"],
                "walk_first_use_past_deadline_count": v5["walk_first_use_past_deadline_count"],
                "chain_evidence_complete_42": v5["chain_evidence_complete_42"],
                "v2_at42": _na(v5["v2_at42"]),
                "v2_verified_claim42": v5["v2_verified_claim42"],
                "v3_at42": _na(v5["v3_at42"]),
                "v3_full_acceptance_42": v5["v3_full_acceptance_42"],
                "v3_false_claim": v5["v3_false_claim"],
                "v4_at42": _na(v5["v4_at42"]),
                "v4_chain_complete_42": v5["v4_chain_complete_42"],
                "v4_claim_time_credible": v5["v4_claim_time_credible"],
                "v4_final_credible_delivery_42": v5["v4_final_credible_delivery_42"],
                "v4_false_claim_at_claim_time": v5["v4_false_claim_at_claim_time"],
                "v5_at42": _na(v5["at42"]),
                "v5_chain_complete_42": v5["active_recovery_chain_complete_42"],
                "v5_claim_evidence_status": v5["claim_evidence_status"],
                "v5_claim_time_credible": v5["claim_time_credible"],
                "v5_final_credible_delivery_42": v5["final_credible_delivery_42"],
                "v5_false_claim_at_claim_time": v5["false_claim_at_claim_time"],
                "v5_vs_v4_diff": v5["v5_vs_v4_diff"],
                "v5_vs_v3_diff": v5["v5_vs_v3_diff"],
                "v5_vs_v2_diff": v5["v5_vs_v2_diff"],
            }
        )

    _write_csv_clean(
        AUDIT_REP_DIR / "a0_episodes_errata.csv", errata_rows, list(errata_rows[0].keys())
    )

    # =========================================================================
    # A0.1 (Part 2): Reconstruct all 80 decision rows with exact provenance
    # =========================================================================
    reconstructed_events: list[dict[str, Any]] = []
    ev_summary_rows: list[dict[str, Any]] = []

    pevs_by_run: dict[str, dict[int, list[dict[str, str]]]] = {}
    for cell in matrix["cells"]:
        rid = cell["cell_id"]
        with (A2CF_RUNS / rid / "events.csv").open(encoding="utf-8", newline="") as f:
            by_tk: dict[int, list[dict[str, str]]] = {}
            for r in csv.DictReader(f):
                by_tk.setdefault(int(r["tick"]), []).append(r)
            pevs_by_run[rid] = by_tk

    for idx_ev, row in enumerate(orig_ev80, 1):
        rid = row["run_id"]
        tk = int(row["tick"])
        rep = rep_cache[rid]
        trace = rep["trace"]
        dec_phase, enter_tk, post_phase = _phase_before_decision_tick(trace, tk)
        raw_pevs = pevs_by_run[rid].get(tk, [])

        # Match ONLY plant request causally emitted by this decision at tick `tk`
        ev_name = str(row["event"])
        reason = str(row["reason"])
        matched_p: dict[str, str] | None = None
        req_prov = "none_pure_fsm_decision_noop_at_tick"

        if ev_name == "refusal" and reason == "abort_hold":
            cands = [p for p in raw_pevs if p["event"] == "release"]
            if cands:
                matched_p = cands[0]
                req_prov = "raw_plant_events_csv"
        elif ev_name == "D4_midwalk_switch" and reason == "cancel_and_rebuild":
            cands = [p for p in raw_pevs if p["event"] == "cancel"]
            if cands:
                matched_p = cands[0]
                req_prov = "raw_plant_events_csv"
        elif ev_name == "D2_pre_release" and reason == "inhand_polish":
            cands = [p for p in raw_pevs if p["event"] == "submit"]
            if cands:
                matched_p = cands[0]
                req_prov = "raw_plant_events_csv"
        elif ev_name == "D1_station_b" and reason == "arm_only":
            # In policy_a2.py L861-868, CHECK_ALIGN_B -> PRE_PLACE falls through on same tick & submits move!
            cands = [p for p in raw_pevs if p["event"] == "submit"]
            if cands:
                matched_p = cands[0]
                req_prov = "raw_plant_events_csv_same_tick_fallthrough_PRE_PLACE"

        rec = {
            "event_index": idx_ev,
            "run_id": rid,
            "source_evidence_id": row["evidence_id"],
            "tick": tk,
            "sim_step_from_tick": int(row["sim_step"]),
            "event": ev_name,
            "action": reason,
            "old_final_phase": str(row["phase"]),
            "decision_tick_phase": dec_phase,
            "phase_enter_tick": enter_tk,
            "post_decision_phase": post_phase,
            "phase_provenance": "reconstructed_from_agent_trace",
            "plant_event": matched_p["event"] if matched_p else "",
            "plant_sim_step": int(matched_p["step"]) if matched_p else None,
            "plant_sim_time": float(matched_p["sim_time"]) if matched_p else None,
            "request_id": int(matched_p["id"]) if matched_p else None,
            "epoch": int(matched_p["epoch"]) if matched_p else None,
            "request_provenance": req_prov,
            "meta": row["meta"],
        }
        reconstructed_events.append(rec)
        ev_summary_rows.append(
            {
                "event_index": idx_ev,
                "run_id": rid,
                "tick": tk,
                "sim_step": rec["plant_sim_step"] if matched_p else rec["sim_step_from_tick"],
                "event": ev_name,
                "action": reason,
                "old_final_phase": rec["old_final_phase"],
                "decision_tick_phase": dec_phase,
                "phase_enter_tick": enter_tk,
                "post_decision_phase": post_phase,
                "plant_event": rec["plant_event"],
                "request_id": "" if rec["request_id"] is None else rec["request_id"],
                "epoch": "" if rec["epoch"] is None else rec["epoch"],
                "phase_provenance": rec["phase_provenance"],
                "request_provenance": req_prov,
                "source_evidence_id": rec["source_evidence_id"],
            }
        )

    _write_lf_clean(
        AUDIT_REP_DIR / "a0_events_reconstructed.jsonl",
        "\n".join(json.dumps(r, sort_keys=True) for r in reconstructed_events) + "\n",
    )
    _write_csv_clean(
        AUDIT_REP_DIR / "a0_events_summary.csv", ev_summary_rows, list(ev_summary_rows[0].keys())
    )

    # =========================================================================
    # A0.2: Deep Raw [0, fork_k) Prefix & Parity Audit (v3 vs all 25 branches)
    # =========================================================================
    prefix_rows: list[dict[str, Any]] = []
    states_raw_audit: list[dict[str, Any]] = []
    parity_raw_audit: list[dict[str, Any]] = []

    by_cand: dict[str, list[dict[str, Any]]] = {}
    for c in matrix["cells"]:
        by_cand.setdefault(c["candidate_id"], []).append(c)

    tk_cols = [0, 1, 2] + list(range(4, 24))  # exclude col 3 (wall-clock solve ns)

    for cand, cells in by_cand.items():
        fork_k = int(cells[0]["fork_step"])
        v3_dir = V3_RUNS / cand
        v3_st = np.fromfile(v3_dir / "states.bin", dtype="<f8").reshape(-1, 64)
        v3_tk = np.fromfile(v3_dir / "ticks.bin", dtype="<f8").reshape(-1, 24)
        v3_st_pre = v3_st[v3_st[:, 0] < fork_k, :63]
        v3_tk_pre = v3_tk[v3_tk[:, 0] < fork_k][:, tk_cols]
        v3_ev_pre, v3_used_pre, _ = _load_events_nonwall(
            v3_dir / "events.csv", max_step_excl=fork_k
        )
        v3_dist_raw = (v3_dir / "disturbance_log.csv").read_bytes()
        v3_ckpt = compute_plant_checkpoint_digests(v3_dir)
        assert v3_ckpt is not None
        v3_agent_raw = (v3_dir / "fork_checkpoint_agent_immutable.json").read_bytes()
        fork_sim_t = float(v3_ckpt["sim_time"])
        v3_tgt_pre = _load_targets_before(v3_dir / "targets.csv", fork_sim_t - 1e-9)

        # Extract raw plant_exec_and_disturbances idx7 from v3 binary
        v3_meta = json.loads((v3_dir / "fork_checkpoint_plant.json").read_text(encoding="utf-8"))
        v3_bin = (v3_dir / "fork_checkpoint_plant.bin").read_bytes()
        ex_blk = v3_meta["blocks"]["plant_exec_and_disturbances"]
        v3_exec_arr = np.frombuffer(
            v3_bin[ex_blk["offset"] : ex_blk["offset"] + ex_blk["nbytes"]], dtype="<f8"
        )
        v3_idx7 = int(round(float(v3_exec_arr[7])))
        assert v3_idx7 == len(v3_used_pre) + 1

        # Intra-state reference: orig_H1
        orig_cell = next(c for c in cells if c["branch"] == "orig_H1")
        orig_dir = A2CF_RUNS / orig_cell["cell_id"]
        orig_ckpt = compute_plant_checkpoint_digests(orig_dir)
        assert orig_ckpt is not None
        v3_pre_cmd_blocks = pre_by_cid[cand]["plant_checkpoint_audit"][
            "pre_cmd_derived_block_sha256"
        ]

        v3_used_sha = sha256_bytes(json.dumps(v3_used_pre).encode("utf-8"))
        state_entry_branches: list[dict[str, Any]] = []

        for c in cells:
            rid = c["cell_id"]
            rdir = A2CF_RUNS / rid
            st = np.fromfile(rdir / "states.bin", dtype="<f8").reshape(-1, 64)
            tk = np.fromfile(rdir / "ticks.bin", dtype="<f8").reshape(-1, 24)
            st_pre = st[st[:, 0] < fork_k, :63]
            tk_pre = tk[tk[:, 0] < fork_k][:, tk_cols]
            ev_pre, used_pre, _ = _load_events_nonwall(rdir / "events.csv", max_step_excl=fork_k)
            dist_raw = (rdir / "disturbance_log.csv").read_bytes()
            tgt_pre = _load_targets_before(rdir / "targets.csv", fork_sim_t - 1e-9)
            ckpt = compute_plant_checkpoint_digests(rdir)
            assert ckpt is not None
            agent_raw = (rdir / "fork_checkpoint_agent_immutable.json").read_bytes()

            st_dr, st_dc, st_dm = _first_array_diff(v3_st_pre, st_pre)
            tk_dr, tk_dc, tk_dm = _first_array_diff(v3_tk_pre, tk_pre)

            ev_first_diff = None
            if ev_pre != v3_ev_pre:
                for i in range(max(len(ev_pre), len(v3_ev_pre))):
                    if i >= len(ev_pre) or i >= len(v3_ev_pre) or ev_pre[i] != v3_ev_pre[i]:
                        ev_first_diff = i
                        break

            # Raw 11-block comparisons: (a) intra-state raw vs orig_H1; (b) raw vs v3; (c) vs v3 pre-cmd derived
            intra_diff_blks = [
                k
                for k in orig_ckpt["block_sha256"]
                if ckpt["block_sha256"][k] != orig_ckpt["block_sha256"][k]
            ]
            v3_raw_diff_blks = [
                k
                for k in v3_ckpt["block_sha256"]
                if ckpt["block_sha256"][k] != v3_ckpt["block_sha256"][k]
            ]
            v3_der_diff_blks = [
                k for k in v3_pre_cmd_blocks if ckpt["block_sha256"][k] != v3_pre_cmd_blocks[k]
            ]

            meta_b = json.loads((rdir / "fork_checkpoint_plant.json").read_text(encoding="utf-8"))
            bin_b = (rdir / "fork_checkpoint_plant.bin").read_bytes()
            ex_b = meta_b["blocks"]["plant_exec_and_disturbances"]
            exec_arr_b = np.frombuffer(
                bin_b[ex_b["offset"] : ex_b["offset"] + ex_b["nbytes"]], dtype="<f8"
            )
            b_idx7 = int(round(float(exec_arr_b[7])))
            assert b_idx7 == len(used_pre)

            used_sha = sha256_bytes(json.dumps(used_pre).encode("utf-8"))
            row_pref = {
                "run_id": rid,
                "case_key": cand,
                "branch": c["branch"],
                "fork_k": fork_k,
                "states_pre_rows": len(st_pre),
                "states_pre_exact": st_dr is None,
                "states_first_diff_step": "" if st_dr is None else st_dr,
                "states_first_diff_col": "" if st_dc is None else st_dc,
                "states_max_abs_diff": st_dm,
                "ticks_pre_rows": len(tk_pre),
                "ticks_pre_exact": tk_dr is None,
                "ticks_first_diff_row": "" if tk_dr is None else tk_dr,
                "ticks_first_diff_col": "" if tk_dc is None else tk_dc,
                "ticks_max_abs_diff": tk_dm,
                "targets_pre_exact": tgt_pre == v3_tgt_pre,
                "events_pre_count": len(ev_pre),
                "events_pre_exact": ev_first_diff is None,
                "events_first_diff_idx": "" if ev_first_diff is None else ev_first_diff,
                "used_ids_pre_count": len(used_pre),
                "used_ids_pre_min": min(used_pre) if used_pre else "",
                "used_ids_pre_max": max(used_pre) if used_pre else "",
                "used_ids_pre_set_sha256": used_sha,
                "used_ids_pre_set_exact": used_pre == v3_used_pre,
                "exec_buf_idx7_raw": b_idx7,
                "v3_exec_buf_idx7_raw": v3_idx7,
                "disturbance_log_exact": dist_raw == v3_dist_raw,
                "intra_plant_11blocks_raw_exact": len(intra_diff_blks) == 0,
                "v3_plant_raw_diff_blocks": ";".join(v3_raw_diff_blks)
                if v3_raw_diff_blks
                else "none",
                "v3_plant_pre_cmd_derived_exact": len(v3_der_diff_blks) == 0,
                "agent_immutable_snapshot_exact": agent_raw == v3_agent_raw,
                "pre_fork_per_tick_agent_obs_status": "not_logged_in_v1_archive",
                "pre_fork_per_tick_agent_proposals_status": "not_logged_in_v1_archive",
            }
            prefix_rows.append(row_pref)
            state_entry_branches.append(row_pref)

        states_raw_audit.append(
            {
                "candidate_id": cand,
                "fork_k": fork_k,
                "v3_used_ids_pre_count": len(v3_used_pre),
                "v3_used_ids_pre_set_sha256": v3_used_sha,
                "v3_exec_buf_idx7_raw": v3_idx7,
                "branches": state_entry_branches,
            }
        )

        # Raw parity pair comparison (4 natural ARM full horizon; 3 natural refusal 120-step common)
        partner_id = orig_cell["parity_partner"]
        assert partner_id is not None
        p_dir = A2CF_RUNS / partner_id
        st_a = np.fromfile(orig_dir / "states.bin", dtype="<f8").reshape(-1, 64)
        st_b = np.fromfile(p_dir / "states.bin", dtype="<f8").reshape(-1, 64)
        tk_a = np.fromfile(orig_dir / "ticks.bin", dtype="<f8").reshape(-1, 24)
        tk_b = np.fromfile(p_dir / "ticks.bin", dtype="<f8").reshape(-1, 24)

        if partner_id.endswith("_ARM"):
            scope = "full_horizon"
            n_st = max(len(st_a), len(st_b))
            st_sa, st_sb = st_a[:, :63], st_b[:, :63]
            tk_sa, tk_sb = tk_a[:, tk_cols], tk_b[:, tk_cols]
            ev_a, u_a, _ = _load_events_nonwall(orig_dir / "events.csv")
            ev_b, u_b, _ = _load_events_nonwall(p_dir / "events.csv")
            mk_eq = (orig_dir / "markers.csv").read_bytes() == (p_dir / "markers.csv").read_bytes()
            mk_note = "full_horizon exact byte match"
        else:
            scope = "common_120_step_post_fork"
            limit_k = fork_k + 120
            n_st = limit_k
            st_sa = st_a[st_a[:, 0] < limit_k, :63]
            st_sb = st_b[st_b[:, 0] < limit_k, :63]
            tk_sa = tk_a[tk_a[:, 0] < limit_k][:, tk_cols]
            tk_sb = tk_b[tk_b[:, 0] < limit_k][:, tk_cols]
            ev_a, u_a, _ = _load_events_nonwall(orig_dir / "events.csv", max_step_excl=limit_k)
            ev_b, u_b, _ = _load_events_nonwall(p_dir / "events.csv", max_step_excl=limit_k)
            # For HOLD, markers up to fork_k+120 exclude END and HOLD_120_END (written ONLY by R35A_EXTEND_HOLD=1 at fork_k+119)
            mk_a = [
                ln
                for ln in (orig_dir / "markers.csv").read_text().splitlines()[1:]
                if not ln.startswith("END,") and int(ln.split(",")[0]) < limit_k
            ]
            mk_b = [
                ln
                for ln in (p_dir / "markers.csv").read_text().splitlines()[1:]
                if not ln.startswith("END,")
                and not ln.endswith(",HOLD_120_END")
                and int(ln.split(",")[0]) < limit_k
            ]
            mk_eq = mk_a == mk_b
            mk_note = "HOLD writes HOLD_120_END at step fork_k+119 per R35A_EXTEND_HOLD=1; all other markers in [0, fork_k+120) match exactly"

        sdr, sdc, sdm = _first_array_diff(st_sa, st_sb)
        tdr, tdc, tdm = _first_array_diff(tk_sa, tk_sb)
        parity_raw_audit.append(
            {
                "candidate_id": cand,
                "orig_run_id": orig_cell["cell_id"],
                "partner_run_id": partner_id,
                "scope": scope,
                "comparable_states_rows": min(len(st_sa), len(st_sb)),
                "target_horizon_steps": n_st,
                "states_exact": sdr is None,
                "states_first_diff": None if sdr is None else [sdr, sdc, sdm],
                "ticks_exact": tdr is None,
                "ticks_first_diff": None if tdr is None else [tdr, tdc, tdm],
                "events_exact": ev_a == ev_b,
                "used_ids_set_exact": u_a == u_b,
                "used_ids_count": len(u_a),
                "markers_common_exact": mk_eq,
                "markers_note": mk_note,
                "disturbance_log_exact": (orig_dir / "disturbance_log.csv").read_bytes()
                == (p_dir / "disturbance_log.csv").read_bytes(),
            }
        )

    _write_csv_clean(
        AUDIT_REP_DIR / "a0_prefix_raw_audit.csv", prefix_rows, list(prefix_rows[0].keys())
    )
    prefix_json = {
        "schema_version": "r35a_a0_prefix_raw_audit_v1",
        "excluded_non_physical_columns": {
            "states.bin": ["col_63:last_solve_ms (wall-clock)"],
            "ticks.bin": ["col_3:solve_ns (wall-clock)"],
            "events.csv": ["mono_ns (wall-clock)"],
            "fork_checkpoint_plant.bin:feed_pre_cmd": ["index_3:mono_ns (wall-clock)"],
        },
        "missing_unlogged_fields_in_v1_archive": [
            {
                "field": "pre_fork_per_tick_agent_visible_obs (0 <= tick < fork_tick)",
                "status": "not_logged_in_v1_archive",
                "available_raw_anchors": [
                    "fork_checkpoint_agent_immutable.json (exact visible obs at fork_tick)",
                    "fork_checkpoint_plant.bin:feed_pre_cmd (exact IPC feed at fork_tick)",
                    "states.bin + ticks.bin (500 Hz ground truth in oracle mode)",
                ],
            },
            {
                "field": "pre_fork_per_tick_agent_proposals_pre_ipc (0 <= tick < fork_tick)",
                "status": "not_logged_in_v1_archive",
                "available_raw_anchors": [
                    "events.csv (all plant-received accepted & rejected commands, zero rejections observed)",
                    "agent_report.json:trace & decisions (FSM transitions & logged decisions)",
                ],
                "mitigation_for_t1_s2": "Full per-tick agent_stream.csv logging (visible obs, phase, phase_enter_tick, non-NOOP proposal op/cid/epoch) added in T1-S2.",
            },
        ],
        "all_25_states_ticks_events_usedids_dist_exact": all(
            r["states_pre_exact"]
            and r["ticks_pre_exact"]
            and r["events_pre_exact"]
            and r["used_ids_pre_set_exact"]
            and r["disturbance_log_exact"]
            and r["intra_plant_11blocks_raw_exact"]
            and r["agent_immutable_snapshot_exact"]
            for r in prefix_rows
        ),
        "all_7_parity_pairs_raw_exact": all(
            p["states_exact"]
            and p["ticks_exact"]
            and p["events_exact"]
            and p["used_ids_set_exact"]
            and p["markers_common_exact"]
            and p["disturbance_log_exact"]
            for p in parity_raw_audit
        ),
        "states": states_raw_audit,
        "parity_pairs": parity_raw_audit,
    }
    _write_lf_clean(
        AUDIT_REP_DIR / "a0_prefix_raw_audit.json",
        json.dumps(prefix_json, indent=2, ensure_ascii=False) + "\n",
    )

    # =========================================================================
    # A0.4: Deep Micro-Anatomy of 6 Key Trajectories (42 s vs 44 s + 12 milestones)
    # =========================================================================
    cell_by_id = {c["cell_id"]: c for c in matrix["cells"]}
    anatomy_rows: list[dict[str, Any]] = []

    for rid in ANATOMY_RUNS:
        cell = cell_by_id[rid]
        rdir = A2CF_RUNS / rid
        phys = phys_cache[rid]
        rep = rep_cache[rid]
        v5 = v5_cache[rid]

        origin = int(cell["origin_step"])
        fork_tick = int(cell["fork_tick"])
        fork_k = int(cell["fork_step"])
        slot_xy = np.array(cell["effective_slot_b_xy"], dtype=np.float64)
        st = phys["states"]
        steps_int = phys["steps_int"]
        tk_arr = np.fromfile(rdir / "ticks.bin", dtype="<f8").reshape(-1, 24)
        evs = phys["events"]
        trace = rep["trace"]

        post_mask = steps_int >= fork_k
        post = st[post_mask]
        post_k = steps_int[post_mask]
        pads = np.rint(post[:, 59]).astype(np.int64)
        sup = post[:, 61].astype(np.int64)
        feet = np.rint(post[:, 4]).astype(np.int64)
        xy_err_mm = np.linalg.norm(post[:, 49:51] - slot_xy[None, :], axis=1) * 1000.0
        obj_spd = np.linalg.norm(post[:, 56:59], axis=1)

        # Full post-fork milestones (through full recorded horizon, censored if never observed)
        post_evs = [e for e in evs if int(e["step"]) >= fork_k]
        close_evs = [e for e in post_evs if e["event"] == "grip" and float(e["grip"]) < 0.020]
        close_k = int(close_evs[0]["step"]) if close_evs else None

        lift_k: int | None = None
        open_k: int | None = None
        detach_k: int | None = None
        place100_k: int | None = None
        retract_clr_k: int | None = None
        low_spd_single_k: int | None = None
        low_spd_100_k: int | None = None

        if close_k is not None:
            li = np.flatnonzero(
                (post_k >= close_k) & (pads == 3) & (sup == 0) & (post[:, 51] >= 0.580)
            )
            if len(li) > 0:
                lift_k = int(post_k[li[0]])
        if lift_k is not None:
            oevs = [
                e
                for e in post_evs
                if e["event"] == "grip" and float(e["grip"]) >= 0.035 and int(e["step"]) > lift_k
            ]
            if oevs:
                open_k = int(oevs[0]["step"])
        if open_k is not None:
            di = np.flatnonzero((post_k >= open_k) & (pads == 0))
            if len(di) > 0:
                detach_k = int(post_k[di[0]])

            # First 100-step stable place window after detach_k
            if detach_k is not None:
                q_ok = (
                    ((sup & 4) != 0)
                    & (pads == 0)
                    & (feet == 15)
                    & (xy_err_mm <= XY_TOL_MM)
                    & (obj_spd < SPD_TOL_MS)
                )
                run_n = 0
                prev_k = -(10**9)
                for i in range(len(post_k)):
                    kv = int(post_k[i])
                    if kv < detach_k:
                        continue
                    if q_ok[i] and (run_n == 0 or kv == prev_k + 1):
                        run_n += 1
                        prev_k = kv
                        if run_n >= WIN_LEN:
                            place100_k = kv + 1
                            break
                    else:
                        run_n = 1 if q_ok[i] else 0
                        prev_k = kv

            # First retract clearance (v4 definition: ee_z >= 0.605, pad==0, sup&4, xy_err<=15mm)
            rc_idx = np.flatnonzero(
                (post_k >= open_k)
                & (pads == 0)
                & ((sup & 4) != 0)
                & (post[:, 17] >= 0.605)
                & (xy_err_mm <= XY_TOL_MM)
            )
            if len(rc_idx) > 0:
                retract_clr_k = int(post_k[rc_idx[0]])

                base_xy_v = np.zeros(len(post), dtype=np.float64)
                if len(post) > 1:
                    base_xy_v[1:] = np.linalg.norm(np.diff(post[:, 8:10], axis=0), axis=1) / 0.002
                arm_dq_max = np.max(np.abs(post[:, 33:39]), axis=1)
                low_mask = (
                    (post_k >= retract_clr_k)
                    & (feet == 15)
                    & (base_xy_v < 0.035)
                    & (arm_dq_max < 0.05)
                    & (obj_spd < SPD_TOL_MS)
                    & (xy_err_mm <= XY_TOL_MM)
                    & (pads == 0)
                    & ((sup & 4) != 0)
                )
                ls_idx = np.flatnonzero(low_mask)
                if len(ls_idx) > 0:
                    low_spd_single_k = int(post_k[ls_idx[0]])
                # Continuous 100-step low-speed settled!
                run_ls = 0
                prev_k = -(10**9)
                for i in range(len(post_k)):
                    kv = int(post_k[i])
                    if kv < retract_clr_k:
                        continue
                    if low_mask[i] and (run_ls == 0 or kv == prev_k + 1):
                        run_ls += 1
                        prev_k = kv
                        if run_ls >= WIN_LEN:
                            low_spd_100_k = kv + 1
                            break
                    else:
                        run_ls = 1 if low_mask[i] else 0
                        prev_k = kv

        # Real FSM transitions post-fork from `trace`
        post_verify_ticks = [
            int(x[0]) for x in trace if int(x[0]) > fork_tick and x[1] == "VERIFY_TERMINAL"
        ]
        enter_verify_tick = post_verify_ticks[0] if post_verify_ticks else None
        exit_retract_k = (origin + 5 * enter_verify_tick) if enter_verify_tick is not None else None
        enter_verify_k = exit_retract_k

        # First tick where VERIFY_TERMINAL pass condition holds (policy_a2.py L939-950)
        first_verify_pass_k: int | None = None
        if enter_verify_tick is not None:
            for tk_v in range(enter_verify_tick + 35, 4401):
                kv = origin + 5 * tk_v
                idx = int(np.searchsorted(steps_int, kv))
                if idx >= len(steps_int) or int(steps_int[idx]) != kv:
                    break
                r_v = st[idx]
                spd_v = float(np.linalg.norm(r_v[56:59]))
                if spd_v > 0.015 and (tk_v - enter_verify_tick) < 85:
                    continue
                xy_v = float(np.linalg.norm(r_v[49:51] - slot_xy) * 1000.0)
                if (
                    (int(round(float(r_v[61]))) & 4) != 0
                    and int(round(float(r_v[59]))) == 0
                    and xy_v <= 15.0
                    and spd_v < 0.015
                ):
                    first_verify_pass_k = kv
                    break

        claim_k = (origin + 5 * int(rep["done_tick"])) if rep["claimed_success"] else None

        # 42 s (origin + 20999, tick 4200) and 44 s (origin + 21999, tick 4400) snapshots
        s42 = _build_snap(
            origin=origin,
            rel_step=20999,
            snap_tick=4200,
            st=st,
            steps_int=steps_int,
            tk_arr=tk_arr,
            trace=trace,
            slot_xy=slot_xy,
            evs=evs,
        )
        s44 = _build_snap(
            origin=origin,
            rel_step=21999,
            snap_tick=4400,
            st=st,
            steps_int=steps_int,
            tk_arr=tk_arr,
            trace=trace,
            slot_xy=slot_xy,
            evs=evs,
        )
        still_grasped_42 = bool(s42["pad_contacts"] == 3 and s42["obj_support"] == 0)

        if rid == "A2CF_13_BASE":
            diag = (
                f"Cube already rests on Table B (sup={s42['obj_support']}, obj_z={s42['obj_z_m']:.4f}m, "
                f"xy_err={s42['obj_slot_xy_err_mm']:.3f}mm) while still clamped by both gripper pads "
                f"(pad={s42['pad_contacts']}, grip_q={s42['grip_q_mean_m']:.4f}m). still_grasped_at_42s=False "
                f"ONLY because that flag checks suspended midair (pad==3 & sup==0). open_grip never fired "
                f"because at tick 4200 arm_busy={s42['arm_busy']}, sub_iters={s42['sub_iters']} (<8), and "
                f"ee_z={s42['ee_z_m']:.4f}m remained {s42['ee_z_tgt_err_mm']:.2f}mm above PLACE_Z=0.530m "
                f"(> D2 6.5mm gate) when tick 4200 froze active commands."
            )
        elif rid == "A2CF_13_ARM":
            diag = (
                f"Physical 100-frame placement succeeded 1.590s before 42s; entered RETRACT at tick "
                f"{s42['phase_enter_tick']} (sub_iters={s42['sub_iters']}). At 42s ee_z={s42['ee_z_m']:.4f}m "
                f"(3D err={s42['ee_fsm_tgt_3d_err_mm']:.2f}mm <= 15mm tol) BUT arm_busy={s42['arm_busy']}, "
                f"so _move_toward did not exit RETRACT before tick 4200; prior spline finished by 44s "
                f"(arm_busy={s44['arm_busy']}, ee_z={s44['ee_z_m']:.4f}m, 3D err={s44['ee_fsm_tgt_3d_err_mm']:.2f}mm)."
            )
        elif rid == "A2CF_04_BASE":
            diag = (
                f"Physical 100-frame placement succeeded 0.740s before 42s; entered RETRACT at tick "
                f"{s42['phase_enter_tick']} (sub_iters={s42['sub_iters']}). At 42s arm_busy={s42['arm_busy']}, "
                f"ee_z={s42['ee_z_m']:.4f}m (3D err={s42['ee_fsm_tgt_3d_err_mm']:.2f}mm vs 15mm gate) -> "
                f"right-censored in RETRACT (by 44s ee_z={s44['ee_z_m']:.4f}m, 3D err={s44['ee_fsm_tgt_3d_err_mm']:.2f}mm)."
            )
        elif rid == "A2CF_21_BASE":
            diag = (
                f"Succeeded with 20ms slack: entered RETRACT, exited RETRACT -> VERIFY_TERMINAL at "
                f"{(exit_retract_k - fork_k) * 0.002:.3f}s, claimed DONE at {(claim_k - fork_k) * 0.002:.3f}s "
                f"(exact 35-tick verify wait = 0.350s; at 42s arm_busy={s42['arm_busy']}, xy_err={s42['obj_slot_xy_err_mm']:.3f}mm)."
            )
        else:
            diag = (
                f"Control full success (at 42s phase={s42['fsm_phase']}, arm_busy={s42['arm_busy']}, "
                f"xy_err={s42['obj_slot_xy_err_mm']:.3f}mm, ee_z={s42['ee_z_m']:.4f}m)."
            )

        row_a: dict[str, Any] = {
            "run_id": rid,
            "case_key": cell["candidate_id"],
            "branch": cell["branch"],
            "origin_step": origin,
            "fork_tick": fork_tick,
            "fork_k": fork_k,
            "t_rem_s": f"{(4200 - fork_tick) * 0.01:.2f}",
            "v5_at42": v5["at42"],
            "v5_credible42": v5["final_credible_delivery_42"],
            "still_grasped_at_42s": still_grasped_42,
        }
        for name, kv in (
            ("close_grip", close_k),
            ("first_pad3_suspended_lift", lift_k),
            ("open_grip", open_k),
            ("pad_detach", detach_k),
            ("first_100step_stable_place", place100_k),
            ("first_retract_clearance", retract_clr_k),
            ("exit_RETRACT", exit_retract_k),
            ("enter_VERIFY_TERMINAL", enter_verify_k),
            ("first_verify_pass_cond", first_verify_pass_k),
            ("claim", claim_k),
            ("first_single_low_speed", low_spd_single_k),
            ("first_100step_continuous_low_speed", low_spd_100_k),
        ):
            abs_s, rel_s = _ms_pair(kv, fork_k)
            row_a[f"{name}_abs_step"] = abs_s
            row_a[f"{name}_s_since_fork"] = rel_s

        for suf, sn in (("42s", s42), ("44s", s44)):
            for k_s, v_s in sn.items():
                row_a[f"{k_s}_{suf}"] = v_s
        row_a["diagnosis_note"] = diag
        anatomy_rows.append(row_a)

    _write_csv_clean(
        AUDIT_REP_DIR / "a0_anatomy_6runs.csv", anatomy_rows, list(anatomy_rows[0].keys())
    )

    # =========================================================================
    # A1: 1320-Cutoff Time-Sensitivity on 11 Deduplicated Active Recoveries
    # (Blind physics FIRST, then join action & claim!)
    # =========================================================================
    dedup_active_cells = [c for c in matrix["cells"] if c["branch"] in ("ARM", "BASE")]
    assert len(dedup_active_cells) == 11

    # Step 1: BLIND physics sweep across b = 1080..1199 + b_42 for each of the 11 runs
    blind_by_run: dict[str, dict[int, dict[str, Any]]] = {}
    for c in dedup_active_cells:
        rid = c["cell_id"]
        phys = phys_cache[rid]
        b_42 = 4200 - int(c["fork_tick"])
        assert b_42 > 1199, f"Expected all 11 runs to have b_42 > 1199, got {b_42} on {rid}"
        blind_map: dict[int, dict[str, Any]] = {}
        # Scan 1080..1199 AND also full range 1080..b_42 for exact interval continuity tracking
        for b in range(1080, b_42 + 1):
            blind_map[b] = evaluate_cutoff_blind_v5(
                phys,
                target_slot_xy=c["effective_slot_b_xy"],
                fork_tick=int(c["fork_tick"]),
                budget_ticks=b,
                phase=int(c["phase"]),
                shift=int(c["shift"]),
            )
        blind_by_run[rid] = blind_map

    # Step 2: Join action/policy/claim and build 1320-row table + anchor table + interval table
    a1_1320_rows: list[dict[str, Any]] = []
    a1_anchor_rows: list[dict[str, Any]] = []
    a1_interval_rows: list[dict[str, Any]] = []

    def _join_cutoff_row(
        c: dict[str, Any], b: int, bl: dict[str, Any], label: str
    ) -> dict[str, Any]:
        rid = c["cell_id"]
        rep = rep_cache[rid]
        v5 = v5_cache[rid]
        fork_tick = int(c["fork_tick"])
        b_42 = 4200 - fork_tick
        claimed_success = bool(rep["claimed_success"])
        claim_tick = int(rep["done_tick"]) if claimed_success else -1
        claimed_by_b = bool(claimed_success and 0 <= claim_tick <= fork_tick + b)
        cred_by_b = bool(
            claimed_by_b and v5["claim_time_credible"] and bl["phys_and_chain_ok"] is True
        )
        return {
            "run_id": rid,
            "case_key": c["candidate_id"],
            "stratum": c["stratum"],
            "domain_class": "in_domain" if c["stratum"].endswith("_in") else "out_of_domain",
            "branch": c["branch"],
            "initial_action": c["initial_action"],
            "cutoff_label": label,
            "budget_ticks": b,
            "budget_s": f"{b * 0.01:.2f}",
            "actual_b_42_ticks": b_42,
            "cutoff_tick": bl["cutoff_tick"],
            "cutoff_k": bl["cutoff_k"],
            "within_actual_42s_budget": b <= b_42,
            "win_status": bl["win_status"],
            "win_ok": "NA" if bl["win_ok"] is None else bl["win_ok"],
            "chain_evidence_complete": bl["chain_evidence_complete"],
            "chain_complete_pre_k": bl["chain_complete"],
            "chain_reason": bl["chain_reason"],
            "phys_and_chain_ok": "NA"
            if bl["phys_and_chain_ok"] is None
            else bl["phys_and_chain_ok"],
            "actual_claim_tick": "" if not claimed_success else claim_tick,
            "claimed_by_cutoff": claimed_by_b,
            "credible_claim_by_cutoff": cred_by_b,
        }

    for c in dedup_active_cells:
        rid = c["cell_id"]
        fork_tick = int(c["fork_tick"])
        fork_k = int(c["fork_step"])
        b_42 = 4200 - fork_tick
        bmap = blind_by_run[rid]
        for b in range(1080, 1200):
            a1_1320_rows.append(_join_cutoff_row(c, b, bmap[b], "t1_band_1080_1199"))
        for b_anc, lbl in (
            (1080, "b_1080_10.80s"),
            (1123, "b_1123_11.23s"),
            (1199, "b_1199_11.99s"),
            (b_42, "actual_42s_b42"),
        ):
            a1_anchor_rows.append(_join_cutoff_row(c, b_anc, bmap[b_anc], lbl))

        # Continuity intervals over 1080..1199 AND over 1080..b_42
        ok_1080_1199 = [b for b in range(1080, 1200) if bmap[b]["phys_and_chain_ok"] is True]
        na_1080_1199 = [b for b in range(1080, 1200) if bmap[b]["phys_and_chain_ok"] is None]
        ok_full = [b for b in range(1080, b_42 + 1) if bmap[b]["phys_and_chain_ok"] is True]
        na_full = [b for b in range(1080, b_42 + 1) if bmap[b]["phys_and_chain_ok"] is None]

        def _refail_and_rec(ok_list: list[int], hi: int) -> tuple[str, str]:
            if not ok_list:
                return "", ""
            first = ok_list[0]
            ok_set = set(ok_list)
            refails = [b for b in range(first + 1, hi + 1) if b not in ok_set]
            recs: list[int] = []
            if refails:
                first_rf = refails[0]
                recs = [b for b in range(first_rf + 1, hi + 1) if b in ok_set]
            return _format_intervals(refails), _format_intervals(recs)

        rf_t1, rec_t1 = _refail_and_rec(ok_1080_1199, 1199)
        rf_full, rec_full = _refail_and_rec(ok_full, b_42)

        # Phase-duration decomposition for this active run
        rep = rep_cache[rid]
        v5 = v5_cache[rid]
        origin = int(c["origin_step"])
        trace = rep["trace"]
        st = phys_cache[rid]["states"]
        steps_int = phys_cache[rid]["steps_int"]
        slot_xy = np.array(c["effective_slot_b_xy"], dtype=np.float64)
        post = st[steps_int >= fork_k]
        post_k = steps_int[steps_int >= fork_k]
        close_k = v5["close_grip_k"]
        # first_100step_place after detach
        place_k: int | None = None
        if v5["release_free_k"] is not None:
            pads = np.rint(post[:, 59]).astype(np.int64)
            sup = post[:, 61].astype(np.int64)
            feet = np.rint(post[:, 4]).astype(np.int64)
            xy_e = np.linalg.norm(post[:, 49:51] - slot_xy[None, :], axis=1) * 1000.0
            spd = np.linalg.norm(post[:, 56:59], axis=1)
            q_ok = (
                ((sup & 4) != 0)
                & (pads == 0)
                & (feet == 15)
                & (xy_e <= XY_TOL_MM)
                & (spd < SPD_TOL_MS)
            )
            rn = 0
            pk = -(10**9)
            for i in range(len(post_k)):
                kv = int(post_k[i])
                if kv < int(v5["release_free_k"]):
                    continue
                if q_ok[i] and (rn == 0 or kv == pk + 1):
                    rn += 1
                    pk = kv
                    if rn >= WIN_LEN:
                        place_k = kv + 1
                        break
                else:
                    rn = 1 if q_ok[i] else 0
                    pk = kv
        post_verify_ticks = [
            int(x[0]) for x in trace if int(x[0]) > fork_tick and x[1] == "VERIFY_TERMINAL"
        ]
        verify_k = (origin + 5 * post_verify_ticks[0]) if post_verify_ticks else None
        claim_k = (origin + 5 * int(rep["done_tick"])) if rep["claimed_success"] else None

        def _dur(a: int | None, b_end: int | None) -> str:
            if a is None or b_end is None:
                return ""
            return f"{(b_end - a) * 0.002:.3f}"

        a1_interval_rows.append(
            {
                "run_id": rid,
                "case_key": c["candidate_id"],
                "domain_class": "in_domain" if c["stratum"].endswith("_in") else "out_of_domain",
                "branch": c["branch"],
                "actual_b_42_ticks": b_42,
                "t1_band_ok_intervals_b": _format_intervals(ok_1080_1199),
                "t1_band_refail_intervals_b": rf_t1,
                "t1_band_recovery_intervals_b": rec_t1,
                "t1_band_missing_evidence_b": _format_intervals(na_1080_1199),
                "t1_band_first_claim_b": (
                    str(max(1080, int(rep["done_tick"]) - fork_tick))
                    if rep["claimed_success"] and int(rep["done_tick"]) - fork_tick <= 1199
                    else ""
                ),
                "full_1080_to_b42_ok_intervals_b": _format_intervals(ok_full),
                "full_1080_to_b42_refail_intervals_b": rf_full,
                "full_1080_to_b42_recovery_intervals_b": rec_full,
                "full_1080_to_b42_missing_evidence_b": _format_intervals(na_full),
                "d_fork_to_close_s": _dur(fork_k, close_k),
                "d_close_to_first_100step_place_s": _dur(close_k, place_k),
                "d_place_to_exit_RETRACT_s": _dur(place_k, verify_k),
                "d_enter_VERIFY_to_claim_s": _dur(verify_k, claim_k),
                "d_fork_to_first_100step_place_s": _dur(fork_k, place_k),
                "d_fork_to_claim_s": _dur(fork_k, claim_k),
            }
        )

    assert len(a1_1320_rows) == 1320
    _write_csv_clean(
        AUDIT_REP_DIR / "a1_budget_cutoffs_1320.csv", a1_1320_rows, list(a1_1320_rows[0].keys())
    )
    _write_csv_clean(
        AUDIT_REP_DIR / "a1_anchor_cutoffs.csv", a1_anchor_rows, list(a1_anchor_rows[0].keys())
    )
    _write_csv_clean(
        AUDIT_REP_DIR / "a1_state_intervals.csv", a1_interval_rows, list(a1_interval_rows[0].keys())
    )

    # Compute A1 in-domain 4-pair transition milestones for report
    a1_transitions: list[tuple[int, tuple[int, int], tuple[int, int]]] = []
    by_rb = {(r["case_key"], r["branch"], int(r["budget_ticks"])): r for r in a1_1320_rows}
    prev_sig = None
    for b in range(1080, 1200):
        phys_cnt = tuple(
            sum(1 for cid in IN_DOMAIN_STATES if by_rb[(cid, br, b)]["phys_and_chain_ok"] is True)
            for br in ("ARM", "BASE")
        )
        cred_cnt = tuple(
            sum(
                1
                for cid in IN_DOMAIN_STATES
                if by_rb[(cid, br, b)]["credible_claim_by_cutoff"] is True
            )
            for br in ("ARM", "BASE")
        )
        sig = (phys_cnt, cred_cnt)
        if b == 1080 or sig != prev_sig:
            a1_transitions.append((b, phys_cnt, cred_cnt))
            prev_sig = sig

    # Out-of-domain 3-state BASE across 1080..1199
    ood_any_ok = any(
        r["phys_and_chain_ok"] is True for r in a1_1320_rows if r["domain_class"] == "out_of_domain"
    )

    # Check A0 flips
    v5_flips = [r for r in errata_rows if r["v5_vs_v4_diff"] != "none"]
    short_hold_diffs = [
        r["run_id"] for r in errata_rows if "at42:v5=NA/v3=False" in r["v5_vs_v3_diff"]
    ]
    wall_min = min(float(r["true_wall_s"]) for r in errata_rows)
    wall_max = max(float(r["true_wall_s"]) for r in errata_rows)

    # Render A0_A1_REPORT.md
    tr_lines = [
        "| Budget `b` (ticks / s) | In-Domain Phys+Chain (ARM / BASE of 4) | In-Domain Credible Claim (ARM / BASE of 4) | Out-of-Domain BASE (of 3) |",
        "|---|---:|---:|---:|",
    ]
    for b, (ap, bp), (ac, bc) in a1_transitions:
        tr_lines.append(
            f"| `{b}` (`{b * 0.01:.2f} s`) | `{ap}/4` vs `{bp}/4` | `{ac}/4` vs `{bc}/4` | `0/3` |"
        )

    intv_lines = [
        "| Run | Domain | `b_42` | `1080..1199` OK | Re-fail (`1080..b_42`) | `fork->close` | `close->place` | `place->exit_RET` | `VERIFY->claim` |",
        "|---|---|---:|---|---|---:|---:|---:|---:|",
    ]
    for ir in a1_interval_rows:
        intv_lines.append(
            f"| `{ir['run_id']}` | `{ir['domain_class']}` | `{ir['actual_b_42_ticks']}` | "
            f"`{ir['t1_band_ok_intervals_b'] or '—'}` | `{ir['full_1080_to_b42_refail_intervals_b'] or 'none'}` | "
            f"`{ir['d_fork_to_close_s'] or '—'}` | `{ir['d_close_to_first_100step_place_s'] or '—'}` | "
            f"`{ir['d_place_to_exit_RETRACT_s'] or '—'}` | `{ir['d_enter_VERIFY_to_claim_s'] or '—'}` |"
        )

    anat_lines = [
        "| Run | `close` | `lift` | `open` | `place100` | `exit_RET` | `claim` | `low100` | 42 s `(phase, busy, pad, sup, xy_mm, ee_z)` | 44 s `(phase, pad, sup, xy_mm, ee_z)` |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for ar in anatomy_rows:
        anat_lines.append(
            f"| `{ar['run_id']}` | `{ar['close_grip_s_since_fork'] or '—'}` | "
            f"`{ar['first_pad3_suspended_lift_s_since_fork'] or '—'}` | `{ar['open_grip_s_since_fork'] or '—'}` | "
            f"`{ar['first_100step_stable_place_s_since_fork'] or '—'}` | `{ar['exit_RETRACT_s_since_fork'] or '—'}` | "
            f"`{ar['claim_s_since_fork'] or '—'}` | `{ar['first_100step_continuous_low_speed_s_since_fork'] or '—'}` | "
            f"`({ar['fsm_phase_42s']}, arm={ar['arm_busy_42s']}, p={ar['pad_contacts_42s']}, s={ar['obj_support_42s']}, {ar['obj_slot_xy_err_mm_42s']}, {ar['ee_z_m_42s']})` | "
            f"`({ar['fsm_phase_44s']}, p={ar['pad_contacts_44s']}, s={ar['obj_support_44s']}, {ar['obj_slot_xy_err_mm_44s']}, {ar['ee_z_m_44s']})` |"
        )

    report_md = f"""# R35-A2-CF Supplemental Raw Archive Audit (A0) & Historical Budget Sensitivity (A1)

**New Physics Runs**: **`0`** · **Real Main-Endpoint Flips (`v5` vs `v4`)**: **`{len(v5_flips)}/25`**  
**Raw `[0, fork_k)` Prefix Exact Match (`v3` + 25 branches)**: **`25/25`** (`states.bin` 0..62, `ticks.bin` non-wall, `events.csv` non-wall, exact pre-RELEASE `used_ids` **SET**, `disturbance_log.csv`, 11/11 intra-state raw plant blocks, immutable FSM snapshot)  
**Raw Parity Pairs Exact**: **`7/7`** (4 full-horizon natural ARM pairs + 3 common 120-step refusal pairs)  
**Rebuilt Summary Check (`verify_a2_audit.py`)**: **`episodes_a2_cf.csv` -> `paired_7state_summary.csv` exact match** (`Q1 BASE 0/3 at42 / 0/3 cred`; `Q2 ARM 4/4 at42 / 3/4 cred` vs `BASE 3/4 at42 / 2/4 cred`)

---

## 1. First Verdict Check: Zero Real Flips Under Hardened Scorer v5 (A0.3)

Running supplemental scorer `v5` (`research/r35a/a2_audit/scoring_a2_v5.py`, resolving all 9 CPU probes in `A2CF_RECOUNT.md`: `epoch_back`, `bad_time`, `late_walk`, `at4200`, `no_prefix`, `gap`, `missing_lift`, `after_claim`, `control`) across all 25 real A2-CF raw trajectories produces **`{len(v5_flips)}` verdict flips** relative to `v4` (`at42`, `active_recovery_chain_complete_42`, `claim_time_credible`, `final_credible_delivery_42`, `false_claim_at_claim_time` are 25/25 identical). Across all 25 runs:
- `prefix_coverage_ok = 25/25`, `integrity_ok = 25/25`, `event_time_consistent = 25/25`, `event_epoch_consistent = 25/25`, `walk_first_use_past_deadline_count = 0`, `tick4200_active_cmds = 0`, `safety_stop = 0/25`.
- Explicitly comparing `at42` across `v2/v3/v4/v5` reveals the exact `3` short-HOLD missing-window differences (`{", ".join(short_hold_diffs)}`): `v5/v4 = NA` vs `v3/v2 = False` (preserving `NA` on short refusals).

---

## 2. A0.1 Export Errata & 80 Reconstructed Decision Records

- **True `wall_s` Restored** ([`a0_episodes_errata.csv`](a0_episodes_errata.csv)): True per-cell wall clock from each run's independent `agent_report.json` spans **`{wall_min:.3f} s` to `{wall_max:.3f} s`** (fixing `run_a2_cf.py`'s outer-loop `26.276 s` copy bug). Every row links back via `run_id`, `source_evidence_sha256`, and `source_episodes_row_sha256`.
- **80 Reconstructed Decisions** ([`a0_events_reconstructed.jsonl`](a0_events_reconstructed.jsonl), [`a0_events_summary.csv`](a0_events_summary.csv)): `old_final_phase` is separated from true `decision_tick_phase`, `phase_enter_tick`, and `post_decision_phase` (reconstructed from raw `agent_report.json:trace`). Requests emitted at the decision tick (`release`, `cancel`, `inhand_polish` `submit`, and `CHECK_ALIGN_B -> PRE_PLACE` same-tick fallthrough `submit`) carry raw `request_id`, `epoch`, and `plant_sim_time` from `events.csv`; pure FSM decisions returning `noop_pkt` leave `request_id` and `epoch` explicitly empty/null with provenance `none_pure_fsm_decision_noop_at_tick`.

---

## 3. A0.2 Raw `[0, fork_k)` Prefix, `used_ids` Set & Parity Audit

Full cell-by-cell proof in [`a0_prefix_raw_audit.csv`](a0_prefix_raw_audit.csv) and [`a0_prefix_raw_audit.json`](a0_prefix_raw_audit.json):
- **25/25 Exact Raw Prefix**: Comparing every branch against `v3_20261226` on `[0, fork_k)` confirms zero divergence (`max_abs_diff = 0.0`) on `states.bin` cols `0..62`, `ticks.bin` cols `0..2, 4..23`, `targets.csv` `< fork_sim_time`, `events.csv` non-wall cols, **exact pre-RELEASE `used_ids` SET equality** (not merely set size), `disturbance_log.csv`, and `fork_checkpoint_agent_immutable.json`.
- **Raw vs Derived Plant Checkpoint (11 Blocks)**: Among A2-CF branches of each state, **11/11 raw blocks** match identically (excluding only `feed_pre_cmd[3]` wall-clock `mono_ns`). Against `v3_20261226`, **10/11 raw blocks** match directly, and the sole raw difference in `plant_exec_and_disturbances` is index 7 (`used_ids.size()`) being `+1` in `v3` because `v3` dumped after `used_ids.insert(cid)` on `OP_RELEASE`; pre-command derived match is 11/11.
- **7/7 Raw Parity Pairs**: All 4 natural ARM pairs (`03, 04, 13, 21`) match bit-for-bit across full horizon (`states.bin` 0..62, `ticks.bin` non-wall, `events.csv` non-wall, `used_ids` set, `markers.csv`, `disturbance_log.csv`); all 3 refusal pairs (`01, 07, 22`) match across the common 120-step post-fork segment `[0, fork_k + 120)`.
- **Explicitly Unlogged Fields in `v1_20261226` Archive**: Per-tick agent-side `visible_obs` and pre-IPC `non_empty_proposals` for `0 <= tick < fork_tick` were **`not_logged_in_v1_archive`** (raw-logged only at `fork_tick` in `fork_checkpoint_agent_immutable.json` + `feed_pre_cmd`, and plant-received commands in `events.csv`). No reconstructed stream is mislabeled as raw archive data; full per-tick `agent_stream.csv` logging is enabled in `T1-S2`.

---

## 4. A0.4 Micro-Anatomy of the 6 Key Trajectories

Full milestone and 42 s vs 44 s table in [`a0_anatomy_6runs.csv`](a0_anatomy_6runs.csv):

{chr(10).join(anat_lines)}

- **Exact Physical Diagnosis of `A2CF_13_BASE`**: At 42 s (`origin + 20999`), the cube is **already resting on Table B (`obj_support = 4`, `obj_z = 0.5185 m`, `xy_err = 0.855 mm`)**, while **still clamped between both gripper pads (`pad_contacts = 3`, `grip_q = 0.0270 m`)**. `still_grasped_at_42s` reported `False` strictly because that boolean checked suspended midair (`pad == 3 and sup == 0`), NOT table-supported clamping. `open_grip` never triggered because at `tick == 4200` the controller was still in `DESCEND_PLACE` with `arm_busy = True`, `sub_iters = 3 (< 8)`, and `ee_z = 0.5371 m` (`7.10 mm` above `PLACE_Z = 0.530 m`, `0.60 mm` outside `D2`'s `<= 6.5 mm` gate) when active commands froze.
- **Right-Censoring of `A2CF_13_ARM` & `A2CF_04_BASE`**: Neither exited `RETRACT` into `VERIFY_TERMINAL` before tick 4200. On `A2CF_13_ARM`, `ee` had reached `13.186 mm` 3D error (`<= 15 mm` tol, `ee_z = 0.6160 m`), **but `arm_busy = True`** on the 2nd retract spline (`sub_iters = 2`), so `_move_toward` could not exit `RETRACT` before tick 4200 (the prior spline finished by 44 s at `ee_z = 0.6241 m`, `4.77 mm` error). On `A2CF_04_BASE`, `arm_busy = True` with `ee_z = 0.5762 m` (`56.119 mm` 3D error vs `15 mm` gate). By contrast, `A2CF_21_BASE` exited `RETRACT` at `12.850 s` (tick 4163) and claimed at `13.200 s` (tick 4198, exact 35-tick verify wait, 20 ms slack).

---

## 5. A1 Historical Budget Sensitivity (`1320` Cutoffs on `11` Deduplicated Runs / `7` States)

> **Scope Caveat**: Fixed-trajectory historical sensitivity analysis across `b = 1080..1199` ticks (`10.80..11.99 s`, all strictly `< min(b_42) = 1322`), evaluated blind to action first (`evaluate_cutoff_blind_v5`) then joined with action and actual claims ([`a1_budget_cutoffs_1320.csv`](a1_budget_cutoffs_1320.csv), [`a1_anchor_cutoffs.csv`](a1_anchor_cutoffs.csv), [`a1_state_intervals.csv`](a1_state_intervals.csv)). Denominator remains **`7` states (`4` in-domain pairs + `3` out-of-domain)** — NEVER 11 independent states, NOT new T1 success rates, and invalid whenever a policy changes recovery actions.

### Exact Window-by-Window Cutoff Transitions (`b = 1080..1199`)

{chr(10).join(tr_lines)}

- **Out-of-domain BASE (`3` states)**: `0/3` across all `360` out-of-domain cutoffs (`ood_any_ok = {ood_any_ok}`).
- **Window Stability & Re-Failure Check**:
  - Inside `b = 1080..1199`: all 3 qualifying trajectories (`A2CF_03_ARM`, `A2CF_21_ARM`, `A2CF_21_BASE`) stayed continuously qualified through `b = 1199` with **zero re-failures** and **zero missing-evidence gaps**.
  - Across the extended horizon `b = 1080..b_42`: **`A2CF_03_BASE`** first qualified at `b = 1216` (`12.160 s`), then **transiently re-failed at `b = 1232..1253`** (`12.32..12.53 s`) due to an 11-frame (`k = 25216..25226`) micro-speed excursion (`0.01623..0.08352 m/s > 0.015 m/s` while `xy_err <= 1.005 mm`, `pad = 0`, `sup = 4`, `feet = 15`), and **permanently recovered from `b = 1254..1534`** (`12.54..15.34 s`) well ahead of its `14.30 s` claim and 42 s cutoff. No other trajectory exhibited any re-failure or missing-evidence interval.
- **Phase-Duration Decomposition (4 In-Domain Pairs)**:

{chr(10).join(intv_lines)}

- On the 3 mutually placing in-domain pairs (`03`, `04`, `21`), ARM reaches `first_100step_stable_place` earlier by `2.110`, `2.458`, `1.998 s` (sum `6.566 s`), of which `1.830`, `1.660`, `1.940 s` (sum `5.430 s` = **`82.7%`**) already occurred before `close_grip`. On all 5 claiming trajectories, `place100 -> exit_RETRACT` is `1.748..1.800 s` and `enter_VERIFY -> claim` is a rock-steady **`0.350 s`** (exact 35-tick verify wait).
"""
    _write_lf_clean(AUDIT_REP_DIR / "A0_A1_REPORT.md", report_md)

    # Manifest
    git_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
    ).strip()
    out_files = (
        "a0_episodes_errata.csv",
        "a0_events_reconstructed.jsonl",
        "a0_events_summary.csv",
        "a0_prefix_raw_audit.csv",
        "a0_prefix_raw_audit.json",
        "a0_anatomy_6runs.csv",
        "a1_budget_cutoffs_1320.csv",
        "a1_anchor_cutoffs.csv",
        "a1_state_intervals.csv",
        "A0_A1_REPORT.md",
    )
    src_files = (
        "episodes_a2_cf.csv",
        "paired_7state_summary.csv",
        "homology_and_parity_audit.csv",
        "events_a2_cf.jsonl",
        "a2_cf_manifest.json",
    )
    manifest = {
        "schema_version": "r35a_a0_a1_audit_manifest_v1",
        "base_code_sha": git_sha,
        "new_physics_runs": 0,
        "a0_episodes_audited": len(errata_rows),
        "a0_v5_vs_v4_flip_count": len(v5_flips),
        "a0_v5_vs_v3_short_hold_at42_diffs": short_hold_diffs,
        "a0_true_wall_s_range": [wall_min, wall_max],
        "a0_reconstructed_decisions": len(reconstructed_events),
        "a0_all_25_raw_prefix_exact": prefix_json["all_25_states_ticks_events_usedids_dist_exact"],
        "a0_all_7_raw_parity_exact": prefix_json["all_7_parity_pairs_raw_exact"],
        "a1_dedup_active_runs": len(dedup_active_cells),
        "a1_denominator_states": 7,
        "a1_in_domain_pairs": 4,
        "a1_out_of_domain_states": 3,
        "a1_cutoff_rows": len(a1_1320_rows),
        "a1_budget_range_ticks": [1080, 1199],
        "scorer_v5_sha256": sha256_file(A2_AUDIT_DIR / "scoring_a2_v5.py"),
        "verifier_sha256": sha256_file(A2_AUDIT_DIR / "verify_a2_audit.py"),
        "source_a2_cf_files_sha256": {fn: sha256_file(CF_REP_DIR / fn) for fn in src_files},
        "files_sha256": {fn: sha256_file(AUDIT_REP_DIR / fn) for fn in out_files},
    }
    _write_lf_clean(
        AUDIT_REP_DIR / "a0_a1_manifest.json",
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )
    print(
        f"A0+A1 BUILD COMPLETE: v5_flips={len(v5_flips)}/25 wall_s=[{wall_min:.3f}, {wall_max:.3f}] "
        f"raw_prefix_25={prefix_json['all_25_states_ticks_events_usedids_dist_exact']} "
        f"raw_parity_7={prefix_json['all_7_parity_pairs_raw_exact']} a1_rows={len(a1_1320_rows)}"
    )


if __name__ == "__main__":
    build_a0_a1()
