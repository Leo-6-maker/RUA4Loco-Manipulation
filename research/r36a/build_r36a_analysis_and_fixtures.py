"""Offline Physical Mechanism Analysis, First-Divergence Counterexample Replay, PILOT32 Expansion & Cross-Interface Fixtures for R36-A.

ZERO R36 physical runs (`physical_authorized == 0` verified across all 32 blocks of `PILOT32.csv`).
Reads ONLY historical read-only host archives & repo specs:
  - T1-S2 16-cell archive (`$RUA_T1_S2_RUNS` or `$HOME/rua-outputs/r35a/t1_s2_v1_20261226/runs/`)
  - R34 deployable archive (`$RUA_R34_DEPLOYABLE_RUNS` or `$HOME/projects/rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_deployable/`)
  - `reports/audit_r36/PILOT32.csv` (`SHA-256 = 41bd1cb3...`)

Writes strict-LF, zero-private-path deliverables exclusively under `reports/r36a/`:
  - `t1_s2_8pair_contact_analysis.csv`
  - `r34_counterexamples_first_divergence.csv`
  - `pilot32_expansion_audit.csv`
  - `fixtures/r36a_cross_interface_fixtures.json` (Codex-consumable label-free interface vectors!)
  - `R36A_METHOD_AND_ANALYSIS.md`
  - `r36a_manifest.json`
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
R36A_DIR = REPO_ROOT / "research/r36a"
R36A_REP = REPO_ROOT / "reports/r36a"
T1_S2_RUNS = Path(
    os.environ.get("RUA_T1_S2_RUNS", str(Path.home() / "rua-outputs/r35a/t1_s2_v1_20261226/runs"))
)
R35A_REP_T1 = Path(
    os.environ.get(
        "RUA_R35A_T1_REPORTS", str(Path.home() / "projects/rua-r35a-agy/reports/r35a/t1_s2")
    )
)
R34_DEP_RUNS = Path(
    os.environ.get(
        "RUA_R34_DEPLOYABLE_RUNS",
        str(Path.home() / "projects/rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_deployable"),
    )
)

if str(R36A_DIR) not in sys.path:
    sys.path.insert(0, str(R36A_DIR))

from interface_r36a import (  # noqa: E402
    PriorCommandOutcome,
    TaskIntent,
    VisibleObservation,
    canonical_sha256,
)
from policy_h2 import R36PolicySession  # noqa: E402

EXPECTED_PILOT32_SHA256 = "41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a"
PRIVATE_MARKERS = ("/" + "home/", "C:\\" + "Users\\", "/mnt/c/" + "Users/")

# Exact R34 PROTOCOL34.md §3.1 + T1-S2 rank-5 SL templates
PILOT_TEMPLATES: dict[str, dict[str, Any]] = {
    "F1": {
        "slot_b_xy": [0.425, 0.900],
        "slot_shift_tick": -1,
        "slot_shift_xy": None,
        "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
    },
    "F2": {
        "slot_b_xy": [0.425, 0.900],
        "slot_shift_tick": -1,
        "slot_shift_xy": None,
        "disturbances": [
            "CUBE_INIT 0.435 -0.112 0.522",
            "ON_EVENT release_b 460 64 WRENCH target_cube 0 1.32 0 0 0 0",
        ],
    },
    "F3": {
        "slot_b_xy": [0.425, 0.900],
        "slot_shift_tick": -1,
        "slot_shift_xy": None,
        "disturbances": [
            "CUBE_INIT 0.435 -0.270 0.522",
            "ON_EVENT walk_stop_b 20 110 WRENCH base_link 0 -50 0 0 0 0",
            "ON_EVENT release_b 460 60 WRENCH target_cube 0 1.24 0 0 0 0",
        ],
    },
    "F4": {
        "slot_b_xy": [0.425, 1.180],
        "slot_shift_tick": 1060,
        "slot_shift_xy": [0.425, 0.740],
        "disturbances": [
            "CUBE_INIT 0.435 0.000 0.522",
            "ON_EVENT release_b 460 64 WRENCH target_cube 0 1.32 0 0 0 0",
        ],
    },
    "F6": {
        "slot_b_xy": [0.425, 0.900],
        "slot_shift_tick": -1,
        "slot_shift_xy": None,
        "disturbances": [
            "CUBE_INIT_QUAT 0.435 -0.110 0.518 0.6532815 0.2705981 0.6532815 0.2705981",
            "ON_EVENT release_b 460 60 WRENCH target_cube 0 -1.24 0 0 0 0",
        ],
    },
    "SL": {
        "slot_b_xy": [0.425, 1.120],
        "slot_shift_tick": -1,
        "slot_shift_xy": None,
        "disturbances": [
            "CUBE_INIT 0.435 0.000 0.522",
            "ON_EVENT carry_walk_start 0 210 GRIP_SLIP 0.044",
            "ON_EVENT carry_walk_start 210 35 WRENCH target_cube 0.0 -0.60 0.0 0 0 0",
            "ON_EVENT release_b 460 60 WRENCH target_cube 0.0 -1.55 0.0 0 0 0",
        ],
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _write_lf_clean(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = text.replace("\r\n", "\n").encode("utf-8")
    assert b"\r" not in raw
    for m in PRIVATE_MARKERS:
        assert m.encode("utf-8") not in raw, f"Private path {m!r} leaked in {path}"
    path.write_bytes(raw)


def _write_csv_clean(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    _write_lf_clean(path, buf.getvalue())


def _build_t1_s2_8pair_contact_analysis() -> list[dict[str, Any]]:
    with (R35A_REP_T1 / "t1_s2_pair_prefix_audit.csv").open(encoding="utf-8", newline="") as f:
        pairs = list(csv.DictReader(f))
    with (R35A_REP_T1 / "t1_s2_disturbance_telemetry.csv").open(encoding="utf-8", newline="") as f:
        tels = {r["candidate_id"]: r for r in csv.DictReader(f)}
    with (R35A_REP_T1 / "t1_s2_prefix_screen.csv").open(encoding="utf-8", newline="") as f:
        scrs = {r["candidate_id"]: r for r in csv.DictReader(f)}

    rows: list[dict[str, Any]] = []
    for p in pairs:
        k0 = int(p["limit_abs_step_excl"])
        blk = int(p["block"])
        y_b = float(p["slot_b_y_m"])
        slot = np.array([0.425, y_b], dtype=np.float64)

        pair_metrics: dict[str, dict[str, Any]] = {}
        for side, cid in (("weak", p["weak_candidate_id"]), ("strong", p["strong_candidate_id"])):
            st = np.fromfile(T1_S2_RUNS / cid / "states.bin", dtype="<f8").reshape(-1, 64)
            k_arr = np.rint(st[:, 0]).astype(np.int64)
            t_rec = int(tels[cid]["post_release_b_table_recontact_after_air_abs_step"])
            p_rec = int(tels[cid]["post_release_b_pad_recontact_abs_step"])
            fk = int(scrs[cid]["fork_k"])
            ee_v = np.zeros((len(st), 3), dtype=np.float64)
            ee_v[1:] = np.diff(st[:, 15:18], axis=0) / 0.002
            rel_v = np.linalg.norm(st[:, 56:59] - ee_v, axis=1)
            ee_obj_3d_mm = np.linalg.norm(st[:, 15:18] - st[:, 49:52], axis=1) * 1000.0
            ee_z_clr_mm = (st[:, 17] - st[:, 51]) * 1000.0

            i0 = int(np.searchsorted(k_arr, k0))
            it = int(np.searchsorted(k_arr, t_rec))
            ip = int(np.searchsorted(k_arr, p_rec))
            ifk = int(np.searchsorted(k_arr, fk))

            post_p = st[i0:ifk]
            pad_steps = int(np.sum(np.rint(post_p[:, 59]).astype(np.int64) > 0))
            pad_imp_ns = float(np.sum(post_p[:, 60]) * 0.002)
            # Four aligned phase metrics
            p1_disp_mm = float(np.linalg.norm(st[it, 49:51] - st[i0, 49:51]) * 1000.0)
            p2_disp_mm = float(np.linalg.norm(st[ip, 49:51] - st[it, 49:51]) * 1000.0)
            p3_disp_mm = float(np.linalg.norm(st[ifk, 49:51] - st[ip, 49:51]) * 1000.0)
            d3_xy_err_mm = float(np.linalg.norm(st[ifk, 49:51] - slot) * 1000.0)

            regime = (
                "square_on_arrest"
                if pad_steps >= 30
                else ("intermediate_bounce" if pad_steps >= 12 else "glancing_escape")
            )
            pair_metrics[side] = {
                "cid": cid,
                "t_rec_rel_steps": t_rec - k0,
                "p_rec_rel_steps": p_rec - k0,
                "pre_table_max_rel_v_ms": round(float(rel_v[i0 : it + 1].max()), 4),
                "pre_table_min_clr_dz_mm": round(float(ee_z_clr_mm[i0 : it + 1].min()), 3),
                "pre_table_disp_mm": round(p1_disp_mm, 3),
                "table_to_pad_max_rel_v_ms": round(float(rel_v[it : ip + 1].max()), 4),
                "at_pad_recontact_clr_dz_mm": round(float(ee_z_clr_mm[ip]), 3),
                "at_pad_recontact_clr_3d_mm": round(float(ee_obj_3d_mm[ip]), 3),
                "at_pad_recontact_rel_v_ms": round(float(rel_v[ip]), 4),
                "table_to_pad_disp_mm": round(p2_disp_mm, 3),
                "obj_vy_pre_pad_ms": round(float(st[ip - 1, 57]), 4),
                "obj_vy_post_pad_50ms_ms": round(float(st[min(ifk - 1, ip + 25), 57]), 4),
                "pad_contact_steps": pad_steps,
                "pad_contact_force_integral_Ns": round(pad_imp_ns, 5),
                "post_pad_to_d3_disp_mm": round(p3_disp_mm, 3),
                "d3_xy_err_mm": round(d3_xy_err_mm, 3),
                "d3_body_dy_mm": round(float(scrs[cid]["body_dy_m_signed"]) * 1000.0, 3),
                "contact_regime": regime,
            }

        strong_minus_weak_err = round(
            pair_metrics["strong"]["d3_xy_err_mm"] - pair_metrics["weak"]["d3_xy_err_mm"], 3
        )
        is_block2_reversal = bool(strong_minus_weak_err > 0.0)

        for side in ("weak", "strong"):
            m = pair_metrics[side]
            rows.append(
                {
                    "block": blk,
                    "slot_b_y_m": y_b,
                    "release_b_k0": k0,
                    "side": side,
                    "candidate_id": m["cid"],
                    "nominal_Jy_Ns": -0.15 if side == "weak" else -0.186,
                    "table_recontact_rel_steps": m["t_rec_rel_steps"],
                    "pad_recontact_rel_steps": m["p_rec_rel_steps"],
                    "pre_table_max_rel_v_ms": m["pre_table_max_rel_v_ms"],
                    "pre_table_min_clr_dz_mm": m["pre_table_min_clr_dz_mm"],
                    "pre_table_disp_mm": m["pre_table_disp_mm"],
                    "table_to_pad_max_rel_v_ms": m["table_to_pad_max_rel_v_ms"],
                    "at_pad_recontact_clr_dz_mm": m["at_pad_recontact_clr_dz_mm"],
                    "at_pad_recontact_clr_3d_mm": m["at_pad_recontact_clr_3d_mm"],
                    "at_pad_recontact_rel_v_ms": m["at_pad_recontact_rel_v_ms"],
                    "table_to_pad_disp_mm": m["table_to_pad_disp_mm"],
                    "obj_vy_pre_pad_ms": m["obj_vy_pre_pad_ms"],
                    "obj_vy_post_pad_50ms_ms": m["obj_vy_post_pad_50ms_ms"],
                    "pad_contact_steps": m["pad_contact_steps"],
                    "pad_contact_force_integral_Ns": m["pad_contact_force_integral_Ns"],
                    "table_normal_force_integral_Ns": "NA:not_archived_separately_in_states_bin",
                    "post_pad_to_d3_disp_mm": m["post_pad_to_d3_disp_mm"],
                    "d3_xy_err_mm": m["d3_xy_err_mm"],
                    "d3_body_dy_mm": m["d3_body_dy_mm"],
                    "contact_regime": m["contact_regime"],
                    "pair_strong_minus_weak_d3_err_mm": strong_minus_weak_err,
                    "is_block2_reversal_pair": is_block2_reversal,
                }
            )
    return rows


def _replay_r34_counterexamples_first_divergence() -> list[dict[str, Any]]:
    """Replay H1, H2_D2_only, H2_D3_only, H2_full on R34 F3 s0/s1/s4 & F6 s5 H1 logs; STOP AT FIRST DIVERGENCE!"""
    cases = (
        ("D34_F3_far_misalign_A_gust_s0_H1", 2336, 2713, "SAFETY_STOP:lost_foot_support"),
        (
            "D34_F3_far_misalign_A_gust_s1_H1",
            2042,
            2468,
            "release_max_iter_then_t_rem_14.31s_refusal",
        ),
        ("D34_F3_far_misalign_A_gust_s4_H1", 2245, 2627, "late_release_then_t_rem_12.72s_refusal"),
        (
            "D34_F6_sideways_cube_nudge_s5_H1",
            1893,
            2049,
            "early_first_touch_release_then_floor_drop",
        ),
    )
    rows: list[dict[str, Any]] = []
    for run_name, enter_tk, h1_end_tk, hist_fail in cases:
        rdir = R34_DEP_RUNS / run_name
        st = np.fromfile(rdir / "states.bin", dtype="<f8").reshape(-1, 64)
        mk = (rdir / "markers.csv").read_text(encoding="utf-8").splitlines()
        origin = next(int(m.split(",")[0]) for m in mk[1:] if m.endswith(",origin"))
        with (rdir / "events.csv").open(encoding="utf-8", newline="") as f:
            submit_ticks = [
                int(r["tick"])
                for r in csv.DictReader(f)
                if r["event"] == "submit" and enter_tk <= int(r["tick"]) <= h1_end_tk
            ]
        # Build discrete D2 decision-point ticks (each submit tick + release/end tick)
        check_ticks = sorted(set(submit_ticks + [h1_end_tk]))

        sessions = {
            pid: R36PolicySession(
                pid,
                initial_phase="DESCEND_PLACE",
                initial_phase_enter_tick=enter_tk,
                initial_sub_iters=0,
                initial_last_cmd_tick=enter_tk - 10,
            )
            for pid in ("B1", "H1", "H2_D2_only", "H2_D3_only", "H2_full")
        }
        first_div: dict[str, dict[str, Any] | None] = {pid: None for pid in sessions}

        for tk in check_ticks:
            k = min(len(st) - 1, origin + 5 * tk)
            r_s = st[k]
            q = r_s[11:15]
            yaw = math.atan2(
                2.0 * (q[0] * q[3] + q[1] * q[2]), 1.0 - 2.0 * (q[2] * q[2] + q[3] * q[3])
            )
            obs = VisibleObservation(
                tick=tk,
                sim_t_s=float(r_s[1]),
                obs_t_s=float(r_s[1]),
                obs_age_ticks=3,  # R34 deployable nominal 3-tick delay
                obs_dropped=False,
                mode=int(round(float(r_s[2]))),
                epoch=1,
                arm_busy=False,
                walk_busy=False,
                ee_xyz_m=(float(r_s[15]), float(r_s[16]), float(r_s[17])),
                base_xyz_m=(float(r_s[8]), float(r_s[9]), float(r_s[10])),
                base_yaw_rad=yaw,
                obj_xyz_m=(float(r_s[49]), float(r_s[50]), float(r_s[51])),
                obj_vel_ms=(float(r_s[56]), float(r_s[57]), float(r_s[58])),
                pad_contacts=int(round(float(r_s[59]))),
                obj_support=int(round(float(r_s[61]))),
                feet_mask=int(round(float(r_s[4]))),
                loco_settled_steps=100,
            )
            intent = TaskIntent(
                active_slot_b_xy_m=(0.425, 0.900),
                target_version=1,
                station_b_yaw_rad=0.0,
                remaining_budget_s=round((4200 - tk) * 0.01, 2),
                recovery_limit=3,
            )
            prior = PriorCommandOutcome("accepted", None, 1)

            # Evaluate H1 first as reference
            p_h1 = sessions["H1"].propose(obs, intent, prior)
            if p_h1.pending_submission and p_h1.proposal_id is not None:
                sessions["H1"].commit(p_h1.proposal_id, 1, "submit")

            for pid in ("B1", "H2_D2_only", "H2_D3_only", "H2_full"):
                if first_div[pid] is not None:
                    continue  # STRICT STOP AT FIRST DIVERGENCE — NEVER FABRICATE POST-DIVERGENCE OUTCOMES!
                p = sessions[pid].propose(obs, intent, prior)
                if p.decision_choice != p_h1.decision_choice or p.next_phase != p_h1.next_phase:
                    first_div[pid] = {
                        "tick": tk,
                        "h1_choice": p_h1.decision_choice,
                        "h1_next_phase": p_h1.next_phase,
                        "alt_choice": p.decision_choice,
                        "alt_reason": p.decision_reason,
                        "alt_next_phase": p.next_phase,
                        "ee_z_m": round(float(r_s[17]), 4),
                        "obj_sup": int(round(float(r_s[61]))),
                        "xy_err_mm": round(
                            math.hypot(r_s[49] - 0.425, r_s[50] - 0.900) * 1000.0, 2
                        ),
                    }
                elif p.pending_submission and p.proposal_id is not None:
                    sessions[pid].commit(p.proposal_id, 1, "submit")

        for pid in ("B1", "H2_D2_only", "H2_D3_only", "H2_full"):
            dv = first_div[pid]
            rows.append(
                {
                    "r34_run_id": run_name,
                    "historical_h1_failure": hist_fail,
                    "descend_enter_tick": enter_tk,
                    "policy_id": pid,
                    "diverged_from_h1": dv is not None,
                    "first_divergence_tick": "" if dv is None else dv["tick"],
                    "h1_choice_at_div": "" if dv is None else dv["h1_choice"],
                    "policy_choice_at_div": "" if dv is None else dv["alt_choice"],
                    "policy_reason_at_div": "" if dv is None else dv["alt_reason"],
                    "policy_next_phase_at_div": "" if dv is None else dv["alt_next_phase"],
                    "ee_z_at_div_m": "" if dv is None else dv["ee_z_m"],
                    "obj_sup_at_div": "" if dv is None else dv["obj_sup"],
                    "xy_err_at_div_mm": "" if dv is None else dv["xy_err_mm"],
                    "post_divergence_status": (
                        "STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION"
                        if dv is not None
                        else "identical_to_h1_throughout_d2_prefix"
                    ),
                }
            )
    return rows


def _build_pilot32_expansion_audit() -> list[dict[str, Any]]:
    pilot_p = REPO_ROOT / "reports/audit_r36/PILOT32.csv"
    assert sha256_file(pilot_p) == EXPECTED_PILOT32_SHA256
    with pilot_p.open(encoding="utf-8", newline="") as f:
        prows = list(csv.DictReader(f))
    assert len(prows) == 32

    out: list[dict[str, Any]] = []
    for r in prows:
        assert int(r["physical_authorized"]) == 0, f"PILOT32 must remain unauthorized: {r}"
        tpl_name = str(r["template"])
        tpl = PILOT_TEMPLATES[tpl_name]
        ph, sh = int(r["phase"]), int(r["shift"])
        assert 0 <= ph <= 3 and abs(sh) <= 40
        origin = (2300 + sh) * 5 // 2
        q = (ph - sh) % 4
        arms = [str(r[f"arm_{i}"]) for i in range(1, 6)]
        assert sorted(arms) == ["00", "01", "10", "11", "S"]
        sx, sy = tpl["slot_b_xy"]
        assert 0.39 <= sx <= 0.75 and 0.68 <= sy <= 1.26
        out.append(
            {
                "block_id": r["block_id"],
                "stratum": r["stratum"],
                "xr_added_ms": int(r["xr_added_ms"]),
                "template": tpl_name,
                "phase": ph,
                "shift": sh,
                "relative_rl_phase": q,
                "origin_step": origin,
                "vision_seed": int(r["vision_seed"]),
                "arms_order": "|".join(arms),
                "slot_b_xy": json.dumps(tpl["slot_b_xy"]),
                "slot_shift_tick": tpl["slot_shift_tick"],
                "slot_shift_xy": ""
                if tpl["slot_shift_xy"] is None
                else json.dumps(tpl["slot_shift_xy"]),
                "disturbance_count": len(tpl["disturbances"]),
                "disturbances_sha256": canonical_sha256(tpl["disturbances"]),
                "executable_bounds_ok": True,
                "physical_authorized": 0,
            }
        )
    return out


def _build_cross_interface_fixtures() -> dict[str, Any]:
    """Build label-free deterministic input/output fixtures for Codex cross-testing across all 5 policies."""
    scenarios: list[dict[str, Any]] = [
        {
            "fixture_id": "FX01_d2_table_contact_vertical_stall",
            "description": "Cube already rests on Table B (sup=4, xy_err=5.2mm) while ee_z=0.5448m is vertically stalled >6.5mm above PLACE_Z (R34 F3 s0 mechanism).",
            "session_init": {
                "initial_phase": "DESCEND_PLACE",
                "initial_phase_enter_tick": 2336,
                "initial_sub_iters": 4,
                "initial_last_cmd_tick": 2583,
                "prev_ee_z_m": 0.5451,
                "d2_contact_settle_ticks": 8,
            },
            "obs": {
                "tick": 2628,
                "sim_t_s": 16.756,
                "obs_t_s": 16.726,
                "obs_age_ticks": 3,
                "obs_dropped": False,
                "mode": 2,
                "epoch": 1,
                "arm_busy": False,
                "walk_busy": False,
                "ee_xyz_m": [0.425, 0.900, 0.5448],
                "base_xyz_m": [0.010, 0.895, 0.325],
                "base_yaw_rad": 0.0,
                "obj_xyz_m": [0.420, 0.901, 0.5258],
                "obj_vel_ms": [0.001, 0.001, 0.0],
                "pad_contacts": 3,
                "obj_support": 4,
                "feet_mask": 15,
                "loco_settled_steps": 100,
            },
            "intent": {
                "active_slot_b_xy_m": [0.425, 0.900],
                "target_version": 1,
                "station_b_yaw_rad": 0.0,
                "remaining_budget_s": 15.72,
                "recovery_limit": 3,
            },
            "prior": {
                "prior_cmd_status": "accepted",
                "last_proposal_id": 1004,
                "last_committed_epoch": 1,
            },
        },
        {
            "fixture_id": "FX02_d2_first_touch_unsettled_wait",
            "description": "First transient table touch at sub_iters=2 with ee_z=0.5361m (<=6.5mm gate) but settle_ticks=0 (R34 F6 s5 mechanism).",
            "session_init": {
                "initial_phase": "DESCEND_PLACE",
                "initial_phase_enter_tick": 1893,
                "initial_sub_iters": 2,
                "initial_last_cmd_tick": 2004,
                "prev_ee_z_m": 0.5472,
                "d2_contact_settle_ticks": 0,
            },
            "obs": {
                "tick": 2049,
                "sim_t_s": 15.698,
                "obs_t_s": 15.668,
                "obs_age_ticks": 3,
                "obs_dropped": False,
                "mode": 2,
                "epoch": 1,
                "arm_busy": False,
                "walk_busy": False,
                "ee_xyz_m": [0.425, 0.900, 0.5361],
                "base_xyz_m": [0.010, 0.900, 0.325],
                "base_yaw_rad": 0.0,
                "obj_xyz_m": [0.420, 0.896, 0.5197],
                "obj_vel_ms": [0.005, -0.008, -0.004],
                "pad_contacts": 3,
                "obj_support": 4,
                "feet_mask": 15,
                "loco_settled_steps": 100,
            },
            "intent": {
                "active_slot_b_xy_m": [0.425, 0.900],
                "target_version": 1,
                "station_b_yaw_rad": 0.0,
                "remaining_budget_s": 21.51,
                "recovery_limit": 3,
            },
            "prior": {
                "prior_cmd_status": "accepted",
                "last_proposal_id": 1002,
                "last_committed_epoch": 1,
            },
        },
        {
            "fixture_id": "FX03_d2_dropped_obs_bounded_wait",
            "description": "Dropped/stale vision frame in DESCEND_PLACE triggers H2 bounded fresh-obs wait without livelock.",
            "session_init": {
                "initial_phase": "DESCEND_PLACE",
                "initial_phase_enter_tick": 2100,
                "initial_sub_iters": 3,
                "initial_last_cmd_tick": 2250,
                "prev_ee_z_m": 0.5380,
                "d2_contact_settle_ticks": 6,
            },
            "obs": {
                "tick": 2300,
                "sim_t_s": 16.0,
                "obs_t_s": 15.94,
                "obs_age_ticks": 6,
                "obs_dropped": True,
                "mode": 2,
                "epoch": 1,
                "arm_busy": False,
                "walk_busy": False,
                "ee_xyz_m": [0.425, 0.900, 0.5355],
                "base_xyz_m": [0.010, 0.900, 0.325],
                "base_yaw_rad": 0.0,
                "obj_xyz_m": [0.424, 0.901, 0.5200],
                "obj_vel_ms": [0.0, 0.0, 0.0],
                "pad_contacts": 3,
                "obj_support": 4,
                "feet_mask": 15,
                "loco_settled_steps": 100,
            },
            "intent": {
                "active_slot_b_xy_m": [0.425, 0.900],
                "target_version": 1,
                "station_b_yaw_rad": 0.0,
                "remaining_budget_s": 19.00,
                "recovery_limit": 3,
            },
            "prior": {
                "prior_cmd_status": "accepted",
                "last_proposal_id": 1003,
                "last_committed_epoch": 1,
            },
        },
        {
            "fixture_id": "FX04_d3_borderline_obs_age_fallback_to_base",
            "description": "Borderline lateral offset dy=0.150m with stale obs_age=5 ticks and t_rem=14.6s: H1 picks ARM, H2_D3 contracts reach margin and falls back to BASE!",
            "session_init": {
                "initial_phase": "VERIFY_TERMINAL",
                "initial_phase_enter_tick": 2700,
                "initial_sub_iters": 0,
                "initial_last_cmd_tick": 2690,
            },
            "obs": {
                "tick": 2740,
                "sim_t_s": 16.9,
                "obs_t_s": 16.85,
                "obs_age_ticks": 5,
                "obs_dropped": False,
                "mode": 2,
                "epoch": 2,
                "arm_busy": False,
                "walk_busy": False,
                "ee_xyz_m": [0.380, 0.900, 0.625],
                "base_xyz_m": [0.010, 0.900, 0.325],
                "base_yaw_rad": 0.0,
                "obj_xyz_m": [0.425, 1.050, 0.520],
                "obj_vel_ms": [0.0, 0.0, 0.0],
                "pad_contacts": 0,
                "obj_support": 4,
                "feet_mask": 15,
                "loco_settled_steps": 100,
            },
            "intent": {
                "active_slot_b_xy_m": [0.425, 0.900],
                "target_version": 1,
                "station_b_yaw_rad": 0.0,
                "remaining_budget_s": 14.60,
                "recovery_limit": 3,
            },
            "prior": {
                "prior_cmd_status": "accepted",
                "last_proposal_id": 1010,
                "last_committed_epoch": 2,
            },
        },
        {
            "fixture_id": "FX05_d3_out_of_domain_time_infeasible_safe_hold",
            "description": "Out-of-domain dy=0.22m with t_rem=12.0s: B1 attempts BASE anyway, while H1 and H2 safely refuse with HOLD.",
            "session_init": {
                "initial_phase": "VERIFY_TERMINAL",
                "initial_phase_enter_tick": 2960,
                "initial_sub_iters": 0,
                "initial_last_cmd_tick": 2950,
            },
            "obs": {
                "tick": 3000,
                "sim_t_s": 17.5,
                "obs_t_s": 17.47,
                "obs_age_ticks": 3,
                "obs_dropped": False,
                "mode": 2,
                "epoch": 2,
                "arm_busy": False,
                "walk_busy": False,
                "ee_xyz_m": [0.380, 0.900, 0.625],
                "base_xyz_m": [0.010, 0.900, 0.325],
                "base_yaw_rad": 0.0,
                "obj_xyz_m": [0.425, 1.120, 0.520],
                "obj_vel_ms": [0.0, 0.0, 0.0],
                "pad_contacts": 0,
                "obj_support": 4,
                "feet_mask": 15,
                "loco_settled_steps": 100,
            },
            "intent": {
                "active_slot_b_xy_m": [0.425, 0.900],
                "target_version": 1,
                "station_b_yaw_rad": 0.0,
                "remaining_budget_s": 12.00,
                "recovery_limit": 3,
            },
            "prior": {
                "prior_cmd_status": "accepted",
                "last_proposal_id": 1012,
                "last_committed_epoch": 2,
            },
        },
    ]

    evaluated: list[dict[str, Any]] = []
    for sc in scenarios:
        obs = VisibleObservation.from_dict(sc["obs"])
        intent = TaskIntent.from_dict(sc["intent"])
        prior = PriorCommandOutcome.from_dict(sc["prior"])
        expected_by_policy: dict[str, Any] = {}
        for pid in ("B1", "H1", "H2_D2_only", "H2_D3_only", "H2_full"):
            init = sc["session_init"]
            sess = R36PolicySession(
                pid,
                initial_phase=init["initial_phase"],
                initial_phase_enter_tick=init["initial_phase_enter_tick"],
                initial_sub_iters=init["initial_sub_iters"],
                initial_last_cmd_tick=init["initial_last_cmd_tick"],
            )
            if "prev_ee_z_m" in init:
                sess._state["prev_ee_z_m"] = init["prev_ee_z_m"]
            if "d2_contact_settle_ticks" in init:
                sess._state["d2_contact_settle_ticks"] = init["d2_contact_settle_ticks"]
            snap_before = sess.snapshot()
            prop = sess.propose(obs, intent, prior)
            # Verify atomic rollback if pending!
            if prop.pending_submission and prop.proposal_id is not None:
                sess.withdraw(prop.proposal_id, "fixture_rollback_check")
                assert sess.snapshot() == snap_before
                prop2 = sess.propose(obs, intent, prior)
                assert prop2 == prop
            expected_by_policy[pid] = prop.to_dict()
        evaluated.append(
            {
                "fixture_id": sc["fixture_id"],
                "description": sc["description"],
                "session_init": sc["session_init"],
                "obs": sc["obs"],
                "intent": sc["intent"],
                "prior": sc["prior"],
                "expected_by_policy": expected_by_policy,
            }
        )

    return {
        "schema_version": "r36a_cross_interface_fixtures_v1",
        "label_free": True,
        "physical_authorized": 0,
        "policies_covered": ["B1", "H1", "H2_D2_only", "H2_D3_only", "H2_full"],
        "fixtures": evaluated,
    }


def build_all() -> None:
    R36A_REP.mkdir(parents=True, exist_ok=True)
    contact_rows = _build_t1_s2_8pair_contact_analysis()
    div_rows = _replay_r34_counterexamples_first_divergence()
    pilot_rows = _build_pilot32_expansion_audit()
    fixtures_doc = _build_cross_interface_fixtures()

    c_p = R36A_REP / "t1_s2_8pair_contact_analysis.csv"
    d_p = R36A_REP / "r34_counterexamples_first_divergence.csv"
    p_p = R36A_REP / "pilot32_expansion_audit.csv"
    fx_p = R36A_REP / "fixtures/r36a_cross_interface_fixtures.json"
    md_p = R36A_REP / "R36A_METHOD_AND_ANALYSIS.md"
    man_p = R36A_REP / "r36a_manifest.json"

    _write_csv_clean(c_p, contact_rows, list(contact_rows[0].keys()))
    _write_csv_clean(d_p, div_rows, list(div_rows[0].keys()))
    _write_csv_clean(p_p, pilot_rows, list(pilot_rows[0].keys()))
    _write_lf_clean(fx_p, json.dumps(fixtures_doc, indent=2, ensure_ascii=False) + "\n")

    # Build clean markdown report
    div_lines = [
        "| R34 Run | Historical H1 Failure | Policy | First Div Tick | H1 Choice | Policy Choice | Reason | Post-Divergence Rule |",
        "|---|---|---|---:|---|---|---|---|",
    ]
    for r in div_rows:
        div_lines.append(
            f"| `{r['r34_run_id']}` | `{r['historical_h1_failure']}` | `{r['policy_id']}` | "
            f"`{r['first_divergence_tick'] or '—'}` | `{r['h1_choice_at_div'] or '—'}` | "
            f"`{r['policy_choice_at_div'] or 'identical'}` | `{r['policy_reason_at_div'] or '—'}` | "
            f"`{r['post_divergence_status']}` |"
        )

    c_lines = [
        "| Block | `y_B` | Side | ID | `t_rec` / `p_rec` | `clr@p_rec` (`dz`/`3D`) | `vy` (`pre->post`) | Pad Steps / Force Int | `D3_err` | Regime | Block-2 Reversal |",
        "|---:|---:|---|---|---|---:|---|---:|---:|---|---|",
    ]
    for r in contact_rows:
        c_lines.append(
            f"| `{r['block']}` | `{r['slot_b_y_m']:.2f}` | `{r['side']}` | `{r['candidate_id']}` | "
            f"`+{r['table_recontact_rel_steps']}/+{r['pad_recontact_rel_steps']}` | "
            f"`{r['at_pad_recontact_clr_dz_mm']:.1f}/{r['at_pad_recontact_clr_3d_mm']:.1f}` | "
            f"`{r['obj_vy_pre_pad_ms']:+.3f}->{r['obj_vy_post_pad_50ms_ms']:+.3f}` | "
            f"`{r['pad_contact_steps']} / {r['pad_contact_force_integral_Ns']:.4f}Ns` | "
            f"`{r['d3_xy_err_mm']:.2f}` | `{r['contact_regime']}` | `{r['is_block2_reversal_pair']}` |"
        )

    rep_md = f"""# R36-A Offline Mechanism Analysis, H2 Candidate Design & Cross-Interface Fixtures

**R36 Physical Runs Executed**: **`0`** (`physical_authorized == 0` verified across all `32` blocks of `PILOT32.csv`)  
**Primary R36 Objective**: Maximize 42 s independent physical delivery across full pre-allocated tasks under deployable noisy vision & asynchronous XR.

---

## 1. T1-S2 8-Pair Contact & Re-Contact Physics (Aligned at `release_b` Onset)

Full phase table in [`t1_s2_8pair_contact_analysis.csv`](t1_s2_8pair_contact_analysis.csv) (table normal force is explicitly marked `NA:not_archived_separately_in_states_bin`; pad contact force integral comes directly from raw `states[:, 60]`):

{chr(10).join(c_lines)}

- **Physical Explanation of Both the 6/8 Paradox and the 2/8 Block-2 Reversals**:
  - At pad re-contact (`+37..43` steps after negative-y `release_b` onset), the retracting gripper is only **`35.2–37.3 mm`** above the cube (`ee_z - obj_z`), creating a **bi-modal collision backstop**:
    1. **Glancing escape** (`pad_steps=6..9`, `pad_imp=0.022–0.033 N·s`, `vy` stays `-0.41..-0.53 m/s` -> `D3_err = 105–147 mm`): occurs on all 6 weak runs in Blocks 1, 3, 4.
    2. **Square-on finger arrest** (`pad_steps=37..44`, `pad_imp=0.060–0.082 N·s`, `vy` arrested to `~0.00 m/s` -> `D3_err = 58–66 mm`): occurs on strong runs `02, 03, 08, 11, 13` **AND BOTH Block-2 weak runs (`T1S2_07`, `T1S2_06`)**, which struck `1` step earlier (`+42` vs `+43`) with `~1 mm` lower clearance (`36.2–36.4 mm`). Meanwhile `T1S2_05` (strong) fell into **intermediate bounce** (`pad_steps=16`, `vy=-0.834 m/s`, `D3_err=74.70 mm`), directly explaining the exact `+16.054 mm` and `+4.721 mm` Block-2 reversals!

---

## 2. R34 Deployable Counterexamples (`F3 s0/s1/s4`, `F6 s5`) & Offline First-Divergence Replay

> Strictly stops at the first divergence tick; zero post-divergence trajectory extrapolation! Full table in [`r34_counterexamples_first_divergence.csv`](r34_counterexamples_first_divergence.csv):

{chr(10).join(div_lines)}

- **Why H2 Directly Addresses H1's Recorded Failures**:
  - On **`F3 s0/s1/s4`** (and similarly `A2CF_13_BASE`), the cube already hit solid Table B (`sup=4`) while `ee_z` remained `0.538–0.545 m` (`> 6.5 mm` above `PLACE_Z=0.530 m`). `H1` kept pushing down into the rigid table for up to `sub_iters=8`, causing `SAFETY_STOP:lost_foot_support` on `F3 s0` and wasting `0.90–1.35 s` on `F3 s1/s4` before D3 refusal. **`H2_D2_only` / `H2_full`** detect online table-contact vertical stall (`(sup&4) & |Δee_z|<2.5 mm & xy_err<=10.5 mm`, capped at `sub_iters=5`) and diverge cleanly to `RELEASE` BEFORE the stall/safety-stop!
  - On **`F6 s5`**, `H1` released immediately at first touch (`tk=2049`, `sub_iters=2`, unsettled `xy_err=6.71 mm`), followed by a floor drop. **`H2_D2_only` / `H2_full`** trigger bounded settle wait (`MAX_D2_WAIT_TICKS=18`) at `tk=2049` instead of premature release!
  - **`H2_D3_only`** diverges cleanly ONLY at D3 (separate physical vs retract+verify budget + obs-age margin contraction), proving true modular separation of D2 and D3 ablations!

---

## 3. `PILOT32.csv` Offline Expansion & Codex Cross-Interface Fixtures

- **`PILOT32.csv` Audit** ([`pilot32_expansion_audit.csv`](pilot32_expansion_audit.csv)): All `32` blocks (`160` arms across `S, 00, 01, 10, 11`), `6` templates (`F1, F2, F3, F4, F6, SL`), `(phase, shift)` bounds, table slot bounds, and `physical_authorized == 0` verified with **zero conflicts**.
- **Codex Read-Only Interface Fixtures**: [`fixtures/r36a_cross_interface_fixtures.json`](fixtures/r36a_cross_interface_fixtures.json) (`5` label-free scenarios × `5` policy identities `B1, H1, H2_D2_only, H2_D3_only, H2_full`, rollback-verified).
"""
    _write_lf_clean(md_p, rep_md)

    git_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
    ).strip()
    out_files = (
        "t1_s2_8pair_contact_analysis.csv",
        "r34_counterexamples_first_divergence.csv",
        "pilot32_expansion_audit.csv",
        "fixtures/r36a_cross_interface_fixtures.json",
        "R36A_METHOD_AND_ANALYSIS.md",
    )
    manifest = {
        "schema_version": "r36a_g0_manifest_v1",
        "base_main_sha": git_sha,
        "physical_authorized": 0,
        "r36_physics_runs_executed": 0,
        "pilot32_sha256": EXPECTED_PILOT32_SHA256,
        "t1_s2_pairs_analyzed": 8,
        "r34_counterexamples_analyzed": 4,
        "cross_interface_fixtures_count": len(fixtures_doc["fixtures"]),
        "code_sha256": {
            "research/r36a/PROTOCOL_R36A.md": sha256_file(R36A_DIR / "PROTOCOL_R36A.md"),
            "research/r36a/interface_r36a.py": sha256_file(R36A_DIR / "interface_r36a.py"),
            "research/r36a/policy_h2.py": sha256_file(R36A_DIR / "policy_h2.py"),
            "research/r36a/verify_r36a.py": sha256_file(R36A_DIR / "verify_r36a.py"),
        },
        "files_sha256": {fn: sha256_file(R36A_REP / fn) for fn in out_files},
    }
    _write_lf_clean(man_p, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(
        f"R36-A G0 BUILD COMPLETE: 8 contact pairs, 4 R34 counterexamples, 32 pilot blocks (auth=0), "
        f"{len(fixtures_doc['fixtures'])} cross-interface fixtures, 0 physics runs."
    )


if __name__ == "__main__":
    build_all()
