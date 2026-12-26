"""Pre-Launch Source Archive Verification & Old 25-Cell v6 Re-Audit for R35-A3 (ZERO New Physics).

Per `docs/plans/R35A_CLOSEOUT.md` §2.1 & §2.2:
  1. Verifies verbatim `a3_approval.json` (`SHA-256 = b513785b...`, `grant_id = r35-a3-t1-03-05-v1`)
     and all 5 upstream screen ledger/lock/binary SHA bindings.
  2. Re-audits raw T1-S2 host archives for `T1S2_03` and `T1S2_05`:
     - Exact D3 first eligibility, body-frame `dx/dy`, `yaw`, `feet_mask`, `obj_support`, `pad_contacts`,
       `obj_z`, `recovery_attempts_before`, `base_dock_feasible`, natural `permit_ARM`.
     - Exact pre-decision FSM snapshot (`1de7c242...`, `f67a8e06...`), all 11 raw plant checkpoint
       blocks (`38bccdce...`, `57976254...`), exact pre-RELEASE `used_ids` SET & count.
     - Independent-copy `-1` derivation at `plant_exec_and_disturbances` index 7 (`used_ids.size()`)
       AND exact `+1` reverse-reconstruction proving bit-for-bit restoration of `screen_plant_sha256`!
  3. Runs hardened v6 judge read-only across all 25 historical A2-CF trajectories (`a2_cf_v1_20261226`),
     verifying `0/25` real endpoint flips, `0` busy/outside ID reuses, `0` unanchored epoch jumps,
     and honestly marking missing historical raw 52d/12d binary streams as `NA`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
A2_CF_DIR = R35A_DIR / "a2_cf"
A3_DIR = R35A_DIR / "a3"
A3_REP_DIR = REPO_ROOT / "reports/r35a/a3"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))
T1_S2_RUNS = OUT_ROOT / "t1_s2_v1_20261226/runs"
A2_CF_RUNS = OUT_ROOT / "a2_cf_v1_20261226/runs"

for _p in (R35A_DIR, A2_CF_DIR, A3_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from common35a import FEED_STRUCT, compute_plant_checkpoint_digests  # noqa: E402
from scoring_a3_v6 import (  # noqa: E402
    ALL_POST_USED_IDS_EVENTS,
    extract_anonymous_physics_v6,
    score_a3_episode_v6,
)

EXPECTED_APPROVAL_SHA256 = "b513785bd7af2ea9e286e698cacea89175092e896ac30d1b5e70219dfc2760b9"
PRIVATE_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_lf_clean(path: Path, text: str) -> None:
    raw = text.replace("\r\n", "\n").encode("utf-8")
    assert b"\r" not in raw
    for m in PRIVATE_MARKERS:
        assert m.encode("utf-8") not in raw, f"Private path leaked: {m}"
    path.write_bytes(raw)


def _derive_pre_cmd_plant_checkpoint(run_dir: Path) -> dict[str, Any]:
    """Derive pre-command 11-block hashes by ONLY subtracting 1 from exec_buf[7] and reverse-verify +1!"""
    ckpt = compute_plant_checkpoint_digests(run_dir)
    assert ckpt is not None
    meta = json.loads((run_dir / "fork_checkpoint_plant.json").read_text(encoding="utf-8"))
    raw_bin = (run_dir / "fork_checkpoint_plant.bin").read_bytes()

    ex_info = meta["blocks"]["plant_exec_and_disturbances"]
    off, nb = int(ex_info["offset"]), int(ex_info["nbytes"])
    exec_orig = np.frombuffer(raw_bin[off : off + nb], dtype="<f8").copy()
    orig_idx7 = int(round(float(exec_orig[7])))
    orig_epoch = int(round(float(exec_orig[5])))

    # Subtract 1 ONLY at index 7 in an independent copy
    exec_pre = exec_orig.copy()
    exec_pre[7] = float(orig_idx7 - 1)
    pre_exec_bytes = exec_pre.tobytes()

    # Reverse-add +1 to verify bit-for-bit restoration of raw T1-S2 checkpoint!
    exec_rev = exec_pre.copy()
    exec_rev[7] = float(orig_idx7)
    rev_exec_bytes = exec_rev.tobytes()
    assert rev_exec_bytes == raw_bin[off : off + nb], "Reverse +1 did NOT restore exact raw bytes!"

    pre_blocks = dict(ckpt["block_sha256"])
    pre_blocks["plant_exec_and_disturbances"] = sha256_bytes(pre_exec_bytes)
    pre_all_sha = sha256_bytes(json.dumps(pre_blocks, sort_keys=True).encode("utf-8"))

    rev_blocks = dict(pre_blocks)
    rev_blocks["plant_exec_and_disturbances"] = sha256_bytes(rev_exec_bytes)
    rev_all_sha = sha256_bytes(json.dumps(rev_blocks, sort_keys=True).encode("utf-8"))
    assert rev_all_sha == ckpt["all_blocks_sha256"], "Reverse all-blocks SHA mismatch!"

    # Also inspect feed_pre_cmd epoch & tick
    f_info = meta["blocks"]["feed_pre_cmd"]
    f_vals = FEED_STRUCT.unpack(raw_bin[f_info["offset"] : f_info["offset"] + f_info["nbytes"]])
    return {
        "k": int(meta["k"]),
        "tick": int(meta["tick"]),
        "drive": int(meta["drive"]),
        "sim_time": float(meta["sim_time"]),
        "exec_buf_epoch": orig_epoch,
        "exec_buf_idx7_screen_raw": orig_idx7,
        "exec_buf_idx7_pre_cmd_derived": orig_idx7 - 1,
        "feed_pre_cmd_tick": int(round(f_vals[0])),
        "feed_pre_cmd_epoch": int(round(f_vals[5])),
        "screen_raw_block_sha256": ckpt["block_sha256"],
        "screen_raw_all_blocks_sha256": ckpt["all_blocks_sha256"],
        "pre_cmd_derived_block_sha256": pre_blocks,
        "pre_cmd_derived_all_blocks_sha256": pre_all_sha,
        "reverse_plus1_restores_raw_exact": True,
    }


def build_prelaunch_a3() -> None:
    A3_REP_DIR.mkdir(parents=True, exist_ok=True)
    app_p = A3_DIR / "a3_approval.json"
    actual_app_sha = sha256_file(app_p)
    assert actual_app_sha == EXPECTED_APPROVAL_SHA256, f"Approval SHA drift: {actual_app_sha}"
    approval = json.loads(app_p.read_text(encoding="utf-8"))

    # 1. Verify upstream repo hashes bound by A3_APPROVAL.json
    assert (
        sha256_file(REPO_ROOT / "research/r35a/t1_s2/t1_s2_matrix.json")
        == approval["screen_matrix_sha256"]
    )
    assert (
        sha256_file(REPO_ROOT / "research/r35a/t1_s2/t1_s2_lock_manifest.json")
        == approval["screen_lock_sha256"]
    )
    assert (
        sha256_file(REPO_ROOT / "reports/r35a/t1_s2/t1_s2_candidates_selected.json")
        == approval["screen_selection_sha256"]
    )
    assert (
        sha256_file(REPO_ROOT / "reports/r35a/t1_s2/t1_s2_prefix_screen.csv")
        == approval["screen_ledger_sha256"]
    )

    # 2. Re-audit raw T1-S2 host archives for T1S2_03 and T1S2_05
    states_audit: list[dict[str, Any]] = []
    for st_cfg in approval["states"]:
        cid = st_cfg["candidate_id"]
        rdir = T1_S2_RUNS / cid
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        snap_bytes = (rdir / "fork_checkpoint_agent_immutable.json").read_bytes()
        snap = json.loads(snap_bytes.decode("utf-8"))
        fr = rep["fork_record"]
        fork_k = int(st_cfg["fork_k"])
        fork_tick = int(st_cfg["fork_tick"])

        st_arr = np.fromfile(rdir / "states.bin", dtype="<f8").reshape(-1, 64)
        ev_sha = sha256_bytes(np.ascontiguousarray(st_arr[:, :63], dtype="<f8").tobytes())
        pre_sha = sha256_bytes(
            np.ascontiguousarray(
                st_arr[(st_arr[:, 0] >= 0) & (st_arr[:, 0] < fork_k), :63], dtype="<f8"
            ).tobytes()
        )
        fsm_sha = sha256_bytes(snap_bytes)
        stream_sha = sha256_file(rdir / "agent_stream.csv")
        plant_audit = _derive_pre_cmd_plant_checkpoint(rdir)

        assert ev_sha == st_cfg["screen_evidence_sha256"]
        assert pre_sha == st_cfg["prefix_sha256"]
        assert fsm_sha == st_cfg["fsm_snapshot_sha256"]
        assert plant_audit["screen_raw_all_blocks_sha256"] == st_cfg["screen_plant_sha256"]
        assert stream_sha == st_cfg["screen_stream_projection_sha256"]

        # Recompute body-frame dx, dy independently from world obs at fork_tick
        obs = snap["obs"]
        yaw = float(obs["base_yaw"])
        wx = float(obs["obj_pos"][0]) - float(obs["base_pos"][0])
        wy = float(obs["obj_pos"][1]) - float(obs["base_pos"][1])
        dx = wx * math.cos(yaw) + wy * math.sin(yaw)
        dy = wy * math.cos(yaw) - wx * math.sin(yaw)
        assert abs(dx - float(fr["dx_b_m"])) < 1e-12
        assert abs(dy - float(fr["dy_b_m_signed"])) < 1e-12
        assert 0.360 <= dx <= 0.460 and abs(dy) <= 0.165 and abs(yaw) <= 0.35
        assert fr["h1_natural_action"] == "permit_ARM"
        assert fr["eligible_for_a2"] is True and fr["true_stratum_cell"] == "T1_in"
        assert (
            (int(fr["sup_mask"]) & 4) != 0
            and int(fr["pad_contacts"]) == 0
            and int(fr["feet_mask"]) == 15
        )
        assert float(fr["obj_z_m"]) >= 0.45 and bool(fr["base_dock_feasible"]) is True

        # Exact pre-RELEASE used_ids SET from raw events.csv
        with (rdir / "events.csv").open(encoding="utf-8", newline="") as f:
            evs = list(csv.DictReader(f))
        pre_used_ids = sorted(
            {
                int(e["id"])
                for e in evs
                if int(e["step"]) < fork_k and e["event"] in ALL_POST_USED_IDS_EVENTS
            }
        )
        at_fork_evs = [e for e in evs if int(e["step"]) == fork_k]
        assert len(at_fork_evs) == 1 and at_fork_evs[0]["event"] == "release"
        assert len(pre_used_ids) == plant_audit["exec_buf_idx7_pre_cmd_derived"]
        assert len(pre_used_ids) + 1 == plant_audit["exec_buf_idx7_screen_raw"]

        states_audit.append(
            {
                "candidate_id": cid,
                "rank": int(st_cfg["rank"]),
                "block": int(st_cfg["block"]),
                "phase": int(st_cfg["phase"]),
                "shift": int(st_cfg["shift"]),
                "relative_rl_phase": int(st_cfg["relative_rl_phase"]),
                "origin_step": int(st_cfg["origin_step"]),
                "fork_tick": fork_tick,
                "fork_k": fork_k,
                "remaining_ticks": int(st_cfg["remaining_ticks"]),
                "effective_slot_b_xy": fr["effective_slot_b_xy"],
                "world_base_xyz": obs["base_pos"],
                "world_base_yaw_rad": yaw,
                "world_obj_xyz": obs["obj_pos"],
                "body_dx_m": dx,
                "body_dy_m_signed": dy,
                "xy_err_mm": float(fr["xy_err_mm"]),
                "obj_support": int(fr["sup_mask"]),
                "pad_contacts": int(fr["pad_contacts"]),
                "feet_mask": int(fr["feet_mask"]),
                "recovery_attempts_before": int(fr["recovery_attempts_before"]),
                "base_dock_feasible": bool(fr["base_dock_feasible"]),
                "h1_natural_action": fr["h1_natural_action"],
                "screen_evidence_sha256": ev_sha,
                "prefix_sha256": pre_sha,
                "fsm_snapshot_sha256": fsm_sha,
                "screen_stream_projection_sha256": stream_sha,
                "pre_fork_used_ids_count": len(pre_used_ids),
                "pre_fork_used_ids_set_sha256": sha256_bytes(
                    json.dumps(pre_used_ids).encode("utf-8")
                ),
                "at_fork_screen_release_event": {
                    "tick": int(at_fork_evs[0]["tick"]),
                    "step": int(at_fork_evs[0]["step"]),
                    "event": at_fork_evs[0]["event"],
                    "id": int(at_fork_evs[0]["id"]),
                    "epoch": int(at_fork_evs[0]["epoch"]),
                },
                "plant_checkpoint_audit": plant_audit,
            }
        )

    # 3. Read-only v6 re-audit of all 25 historical A2-CF trajectories
    a2_mat = json.loads((A2_CF_DIR / "a2_cf_matrix.json").read_text(encoding="utf-8"))
    recheck_rows: list[dict[str, Any]] = []
    for cell in a2_mat["cells"]:
        rid = cell["cell_id"]
        rdir = A2_CF_RUNS / rid
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        ph = extract_anonymous_physics_v6(rdir)
        v6 = score_a3_episode_v6(
            ph,
            target_slot_xy=cell["effective_slot_b_xy"],
            report=rep,
            fork_tick=int(cell["fork_tick"]),
            branch=cell["branch"],
            initial_action=cell["initial_action"],
            phase=int(cell["phase"]),
            shift=int(cell["shift"]),
            include_v4_v5=True,
        )
        recheck_rows.append(
            {
                "run_id": rid,
                "case_key": cell["candidate_id"],
                "branch": cell["branch"],
                "initial_action": cell["initial_action"],
                "prefix_coverage_ok": v6["prefix_coverage_ok"],
                "integrity_ok": v6["integrity_ok"],
                "event_clock_consistent": v6["event_clock_consistent"],
                "event_schema_consistent": v6["event_schema_consistent"],
                "event_time_consistent": v6["event_time_consistent"],
                "event_epoch_consistent": v6["event_epoch_consistent"],
                "event_cid_consistent": v6["event_cid_consistent"],
                "event_params_consistent": v6["event_params_consistent"],
                "raw_stream_audit_status": v6["raw_stream_audit_status"],
                "deadline_compliance_ok": v6["deadline_compliance_ok"],
                "walk_past_deadline_applied_count": v6["walk_past_deadline_applied_count"],
                "v6_at42": "NA" if v6["at42"] is None else v6["at42"],
                "v6_primary_phys_delivery_42": v6["primary_phys_delivery_42"],
                "v6_claim_time_credible": v6["claim_time_credible"],
                "v6_final_credible_delivery_42": v6["final_credible_delivery_42"],
                "v5_final_credible_delivery_42": v6["v5_final_credible_delivery_42"],
                "v6_vs_v5_diff": v6["v6_vs_v5_diff"],
            }
        )

    flips = [r["run_id"] for r in recheck_rows if r["v6_vs_v5_diff"] != "none"]
    bad_cid = [r["run_id"] for r in recheck_rows if not r["event_cid_consistent"]]
    bad_ep = [r["run_id"] for r in recheck_rows if not r["event_epoch_consistent"]]
    assert len(flips) == 0, f"Unexpected real v6 flips on A2-CF: {flips}"
    assert len(bad_cid) == 0, f"Unexpected CID violation on A2-CF: {bad_cid}"
    assert len(bad_ep) == 0, f"Unexpected epoch violation on A2-CF: {bad_ep}"

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(recheck_rows[0].keys()), lineterminator="\n")
    w.writeheader()
    w.writerows(recheck_rows)
    recheck_csv_p = A3_REP_DIR / "a2_cf_25_v6_recheck.csv"
    _write_lf_clean(recheck_csv_p, buf.getvalue())

    audit_doc = {
        "schema_version": "r35a_a3_prelaunch_audit_v1",
        "grant_id": approval["grant_id"],
        "approval_sha256": actual_app_sha,
        "states_count": len(states_audit),
        "all_2_states_screen_hashes_exact": True,
        "all_2_states_reverse_plus1_exact": all(
            s["plant_checkpoint_audit"]["reverse_plus1_restores_raw_exact"] for s in states_audit
        ),
        "a2_cf_25_v6_recheck": {
            "episodes_checked": len(recheck_rows),
            "v6_vs_v5_flip_count": len(flips),
            "cid_violation_count": len(bad_cid),
            "epoch_violation_count": len(bad_ep),
            "raw_52d_12d_stream_status": "NA:not_logged_in_historical_archive",
            "csv_sha256": sha256_file(recheck_csv_p),
        },
        "states_audit": states_audit,
    }
    _write_lf_clean(
        A3_REP_DIR / "prelaunch_a3_audit.json",
        json.dumps(audit_doc, indent=2, ensure_ascii=False) + "\n",
    )
    print(
        f"A3 PRE-LAUNCH AUDIT COMPLETE: T1S2_03/05 exact (reverse +1 verified), "
        f"A2-CF 25-cell v6 flips={len(flips)}/25 cid_bad=0 ep_bad=0."
    )


if __name__ == "__main__":
    build_prelaunch_a3()
