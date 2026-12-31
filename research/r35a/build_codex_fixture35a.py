"""Generate anonymous public action & event fixture for Codex G3 integration (reports/r35a/codex_g3_fixture.json).

Strictly writes ONLY under reports/r35a/ (never touches Codex's paths). Contains zero private
host paths, zero hidden ground-truth oracle labels, explicit coordinate frames, SI units,
quaternion conventions, signal sources, timestamps, and content SHA-256 digests.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = REPO_ROOT / "reports/r35a"
OUT_ROOT = Path.home() / "rua-outputs/r35a"


def _extract_public_actions(run_dir: Path, max_events: int = 160) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    with (run_dir / "events.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            actions.append(
                {
                    "tick": int(r["tick"]),
                    "sim_step": int(r["step"]),
                    "sim_time_s": round(float(r["sim_time"]), 6),
                    "op_event": r["event"],
                    "request_id": int(r["id"]),
                    "epoch": int(r["epoch"]),
                    "cmd_vec_si": [
                        round(float(r["dx"]), 6),
                        round(float(r["dy"]), 6),
                        round(float(r["dz"]), 6),
                    ],
                    "duration_s": round(float(r["dur"]), 6),
                    "grip_width_m": round(float(r["grip"]), 6),
                }
            )
            if len(actions) >= max_events:
                break
    return actions


def build_fixture(campaign_tag: str) -> Path:
    runs_dir = OUT_ROOT / f"campaign_{campaign_tag}" / "runs"
    eps = {
        r["run_id"]: r
        for r in csv.DictReader(
            (REPORTS_DIR / "episodes.csv").open(encoding="utf-8-sig", newline="")
        )
    }
    selected = [
        ("case_parallel_oracle_hold", "R35A_C34_F7_late_time_infeasible_b_s0_HOLD"),
        ("case_parallel_oracle_arm", "R35A_C34_F7_late_time_infeasible_b_s0_ARM"),
        ("case_parallel_oracle_base", "R35A_C34_F7_late_time_infeasible_b_s0_BASE"),
        ("case_lstation_oracle_hold", "R35A_L34_L3_late_time_infeasible_90deg_s0_HOLD"),
        ("case_lstation_oracle_arm", "R35A_L34_L3_late_time_infeasible_90deg_s0_ARM"),
        ("case_parallel_deployable_hold", "R35A_D34_F7_late_time_infeasible_b_s2_HOLD"),
        ("case_parallel_deployable_base", "R35A_D34_F7_late_time_infeasible_b_s2_BASE"),
    ]
    traces: list[dict[str, Any]] = []
    for anon_id, rid in selected:
        rdir = runs_dir / rid
        if not (rdir / "events.csv").exists() or rid not in eps:
            continue
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        sc = json.loads((rdir / "scenario.json").read_text(encoding="utf-8"))
        row = eps[rid]
        actions = _extract_public_actions(rdir)
        decisions = [
            {
                "tick": int(d["tick"]),
                "point": d["point"],
                "choice": d["choice"],
                "reason": d.get("reason", ""),
                "t_rem_s": d.get("t_rem_s"),
                "dy_m": d.get("dy_m"),
                "dx_m": d.get("dx_m"),
            }
            for d in rep.get("decisions", [])
        ]
        payload = {
            "fixture_id": anon_id,
            "source_run_id": rid,
            "public_task": sc["public_task"],
            "obs_mode": sc["obs_mode"],
            "duration_ticks": sc["duration_ticks"],
            "origin_step": int(row["origin_step"]),
            "fork_tick": int(row["fork_tick"]),
            "branch": row["branch"],
            "terminal_reason": row["terminal_reason"],
            "at42": row["at42"] == "True",
            "verified_claim42": row["verified_claim42"] == "True",
            "hold_to_42_stable": row["hold_to_42_stable"],
            "hold_to_44_stable": row["hold_to_44_stable"],
            "task_path_m": float(row["task_path_m"]),
            "evidence_sha256": row["evidence_sha256"],
            "action_count": len(actions),
            "actions": actions,
            "decisions": decisions,
        }
        payload["fixture_sha256"] = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode("utf-8")
        ).hexdigest()
        traces.append(payload)

    doc = {
        "schema_version": "r35a_codex_g3_fixture_v1",
        "route": "R35-A",
        "description": (
            "Anonymous public action & decision event fixtures exported by agy (R35-A) for "
            "Codex (R35-B) Gate G3 integration testing. Contains zero private host paths or hidden labels."
        ),
        "conventions": {
            "units": {"length": "m", "angle": "rad", "time": "s", "force": "N", "velocity": "m/s"},
            "clocks": {
                "physics_hz": 500,
                "control_ipc_hz": 100,
                "origin_alignment": "k = origin_step + 5 * tick",
                "strict_deadline_tick": 4200,
                "extended_obs_tail_s": 44.0,
            },
            "coordinate_frames": {
                "world": "MuJoCo Z-up inertial frame; Station A normal +X (yaw=0), Parallel Station B normal +X (yaw=0), L-Station B normal +Y (yaw=+pi/2)",
                "base_body": "Quadruped base_link body frame (+X forward, +Y left, +Z up); OP_WALK cmd_vec_si=[vx_body, vy_body, wyaw_rad_s]",
                "ee_site": "ARX-X5 site x5_ee in world frame; OP_MOVE_ARM cmd_vec_si=[dx_ref_world, dy_ref_world, dz_ref_world]",
                "cube_center": "target_cube freejoint CoM in world frame",
            },
            "quaternions": {
                "feed_ee_quat_indices_11_15": "xyzw",
                "feed_obj_quat_indices_48_52": "wxyz",
                "note_for_public_rua_api": "Convert obj_quat wxyz -> xyzw when mapping into public rua.core.types.Pose",
            },
            "signal_sources": {
                "oracle": "52-double FEED_STRUCT direct simulation truth (no vision noise/delay)",
                "deployable": "DeployableObsFilter35A (sigma_xy=2.5mm, sigma_z=1.5mm, vel_sigma=4mm/s, 30ms delay, 5% frame drop, encoder+force grip/support inference)",
            },
        },
        "traces": traces,
    }
    out_p = REPORTS_DIR / "codex_g3_fixture.json"
    out_p.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote Codex G3 fixture ({len(traces)} traces) -> {out_p}")
    return out_p


if __name__ == "__main__":
    import sys

    tag = sys.argv[1] if len(sys.argv) > 1 else "r35a_v1_20261226"
    build_fixture(tag)
