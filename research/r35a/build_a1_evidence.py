"""Read-Only A1.2, A1.3, and A2-Historical Evidence Builder for SYS0-R35-A.

Reads ONLY untouched physical archives:
  - R35-A G2 archive: ~/rua-outputs/r35a/campaign_r35a_v1_20261226/runs/
  - Historical R34 archive: ../rua-sys0-r34-decision/outputs/SYS0-R34/

Strictly preserves:
  - All 12 G0-locked files (research/r35a/lock_manifest.json)
  - Original reports/r35a/manifest.json (byte-for-byte identical to 63e31653)
  - Existing physical run directories (zero re-runs, zero overwrites)

Outputs all CSVs with explicit UTF-8, newline="", lineterminator="\\n" first into a new staging
directory (~/rua-outputs/r35a/export_a1_v2/), verifies exact LF parity against Git commit 63e31653
for legacy G2 CSVs, and writes revised public evidence under reports/r35a/.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
REPORTS_DIR = REPO_ROOT / "reports/r35a"
G3_V2_DIR = REPORTS_DIR / "g3_v2"
CAMPAIGN_TAG = "r35a_v1_20261226"
LEGACY_G2_COMMIT = "63e3165356f6c0236a58b0e4326d15a4e66d7e21"
CODEX_REVIEWED_SHA = "3e1ef948f1b02eaeb658642f348551ee163fccc4"
BASELINE_MAIN_SHA = "f56f27d4dbbbdd56c860f34ba8a39629f308632b"
GENERATOR_VERSION = "r35a_a1_rev1"

RUNS_DIR = Path.home() / "rua-outputs/r35a" / f"campaign_{CAMPAIGN_TAG}" / "runs"
STAGING_DIR = Path.home() / "rua-outputs/r35a/export_a1_v2"
R34_OUT_ROOT = REPO_ROOT.parent / "rua-sys0-r34-decision/outputs/SYS0-R34"

if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from scoring35a_v2 import (  # noqa: E402
    extract_anonymous_physics_v2,
    score_r35a_episode_v2,
    sha256_file,
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_csv_lf(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow({k: "" if row.get(k) is None else row.get(k) for k in fieldnames})
    raw = path.read_bytes()
    assert b"\r" not in raw, f"CR found in LF CSV export: {path}"
    return _sha256_bytes(raw)


def _write_json_lf(path: Path, obj: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    raw = text.encode("utf-8")
    assert b"\r" not in raw, f"CR found in LF JSON export: {path}"
    path.write_bytes(raw)
    return _sha256_bytes(raw)


def _git_blob(ref: str, rel: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{ref}:{rel}"], cwd=REPO_ROOT)


def _load_states(path: Path) -> np.ndarray:
    raw = np.fromfile(path, dtype=np.float64)
    if raw.size == 0 or raw.size % 64 != 0:
        raise ValueError(f"Malformed states.bin: {path}")
    return raw.reshape(-1, 64)


def _hist_r34_dir(orig_id: str) -> Path:
    if orig_id.startswith("C34_"):
        return R34_OUT_ROOT / "confirm34_oracle" / orig_id
    if orig_id.startswith("D34_"):
        return R34_OUT_ROOT / "confirm34_deployable" / orig_id
    if orig_id.startswith("L34_"):
        return R34_OUT_ROOT / "lstation34_oracle" / orig_id
    raise ValueError(f"Unknown R34 orig_id prefix: {orig_id}")


def _canonical_phys_bytes_sha(arr: np.ndarray) -> str:
    # Little-endian IEEE-754 float64 canonical bytes of cols 0..62
    c = np.ascontiguousarray(arr[:, :63], dtype="<f8")
    return _sha256_bytes(c.tobytes())


def _canonical_events_prefix_sha(events_csv: Path, fork_tick: int) -> tuple[int, str]:
    rows = []
    with events_csv.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            t = int(r["tick"])
            if t < fork_tick:
                rows.append(
                    (
                        t,
                        int(r["step"]),
                        r["event"],
                        int(r["id"]),
                        int(r["epoch"]),
                        r["dx"],
                        r["dy"],
                        r["dz"],
                        r["dur"],
                        r["grip"],
                    )
                )
    payload = json.dumps(rows, separators=(",", ":")).encode("utf-8")
    return len(rows), _sha256_bytes(payload)


def _compare_states_slice(
    lhs: np.ndarray, rhs: np.ndarray, start_step: int, end_step_exclusive: int
) -> dict[str, Any]:
    """Compare cols 0..62 strictly by step range [start_step, end_step_exclusive)."""
    l_mask = (lhs[:, 0] >= start_step) & (lhs[:, 0] < end_step_exclusive)
    r_mask = (rhs[:, 0] >= start_step) & (rhs[:, 0] < end_step_exclusive)
    ls = lhs[l_mask]
    rs = rhs[r_mask]
    n_expected = end_step_exclusive - start_step
    l_contig = bool(
        len(ls) == n_expected
        and int(ls[0, 0]) == start_step
        and int(ls[-1, 0]) == end_step_exclusive - 1
        and np.all(np.diff(ls[:, 0]) == 1.0)
    )
    r_contig = bool(
        len(rs) == n_expected
        and int(rs[0, 0]) == start_step
        and int(rs[-1, 0]) == end_step_exclusive - 1
        and np.all(np.diff(rs[:, 0]) == 1.0)
    )
    l_sha = _canonical_phys_bytes_sha(ls) if len(ls) > 0 else ""
    r_sha = _canonical_phys_bytes_sha(rs) if len(rs) > 0 else ""
    n_cmp = min(len(ls), len(rs))
    first_diff_step: int | None = None
    first_diff_col: int | None = None
    max_abs_diff = math.nan
    if n_cmp > 0:
        diff = np.abs(ls[:n_cmp, :63] - rs[:n_cmp, :63])
        max_abs_diff = float(np.max(diff))
        nz = np.argwhere(diff > 0.0)
        if len(nz) > 0:
            i0, c0 = int(nz[0, 0]), int(nz[0, 1])
            first_diff_step = int(ls[i0, 0])
            first_diff_col = c0
    bytes_equal = bool(l_contig and r_contig and len(ls) == len(rs) and l_sha == r_sha)
    return {
        "lhs_start_step": int(ls[0, 0]) if len(ls) > 0 else None,
        "lhs_end_step": int(ls[-1, 0]) if len(ls) > 0 else None,
        "rhs_start_step": int(rs[0, 0]) if len(rs) > 0 else None,
        "rhs_end_step": int(rs[-1, 0]) if len(rs) > 0 else None,
        "compared_steps": n_cmp,
        "lhs_step_contiguous": l_contig,
        "rhs_step_contiguous": r_contig,
        "first_diff_step": first_diff_step,
        "first_diff_col": first_diff_col,
        "max_abs_diff": max_abs_diff,
        "lhs_canonical_sha256": l_sha,
        "rhs_canonical_sha256": r_sha,
        "canonical_bytes_equal": bytes_equal,
    }


def _reexport_legacy_csvs_lf() -> dict[str, dict[str, Any]]:
    """Re-export legacy G2 CSVs with explicit LF into STAGING_DIR and verify exact match to 63e31653."""
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    legacy_manifest = json.loads(_git_blob(LEGACY_G2_COMMIT, "reports/r35a/manifest.json"))
    info: dict[str, dict[str, Any]] = {}
    for fname in ("episodes.csv", "branches.csv", "prefix_checks.csv"):
        git_blob = _git_blob(LEGACY_G2_COMMIT, f"reports/r35a/{fname}")
        assert b"\r" not in git_blob, f"Unexpected CR in Git blob {fname}"
        git_sha = _sha256_bytes(git_blob)
        legacy_sha = legacy_manifest["artifacts_sha256"][fname]
        # Verify root cause: CRLF re-encoding matches legacy_manifest!
        assert _sha256_bytes(git_blob.replace(b"\n", b"\r\n")) == legacy_sha, (
            f"Legacy CRLF root cause check failed for {fname}"
        )
        # Re-serialize cleanly via csv.DictWriter(lineterminator='\n', newline='', encoding='utf-8')
        reader = csv.DictReader(git_blob.decode("utf-8").splitlines())
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
        staged_p = STAGING_DIR / fname
        staged_sha = _write_csv_lf(staged_p, fieldnames, rows)
        assert staged_sha == git_sha, (
            f"LF re-export mismatch vs Git blob on {fname}: {staged_sha} != {git_sha}"
        )
        # Write exact LF bytes to working tree reports/r35a/<fname>
        (REPORTS_DIR / fname).write_bytes(staged_p.read_bytes())
        assert sha256_file(REPORTS_DIR / fname) == git_sha
        info[fname] = {
            "legacy_g2_manifest_sha256": legacy_sha,
            "runtime_export_sha256": staged_sha,
            "git_published_sha256": git_sha,
            "line_ending": "LF",
            "encoding": "utf-8",
            "generator_version": GENERATOR_VERSION,
            "legacy_mismatch_root_cause": (
                "G2 writer omitted lineterminator='\\n' (Python csv default '\\r\\n'); "
                "Git normalized CRLF->LF on commit; exact LF re-export matches Git blob byte-for-byte with zero numeric change."
            ),
        }
    return info


def build_a1_2_prefix_and_hidden_audits(
    matrix: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    prefix_rows: list[dict[str, Any]] = []
    hidden_rows: list[dict[str, Any]] = []
    block_layout_ref: dict[str, Any] | None = None

    for st in matrix["states"]:
        ck = st["case_key"]
        fork_k = int(st["expected_fork_k"])
        fork_tick = int(st["expected_fork_tick"])
        h1_dir = RUNS_DIR / f"R35A_{ck}_orig_H1"
        b1_dir = RUNS_DIR / f"R35A_{ck}_orig_B1"
        h1_st = _load_states(h1_dir / "states.bin")
        b1_st = _load_states(b1_dir / "states.bin")
        h1_ev_n, h1_ev_sha = _canonical_events_prefix_sha(h1_dir / "events.csv", fork_tick)
        h1_p_dig = json.loads((h1_dir / "fork_checkpoint_plant_digests.json").read_text())
        h1_p_meta = json.loads((h1_dir / "fork_checkpoint_plant.json").read_text())
        h1_a_ckpt = json.loads((h1_dir / "fork_checkpoint_agent.json").read_text())
        if block_layout_ref is None:
            block_layout_ref = h1_p_meta["blocks"]

        # 1. Historical anchor comparisons (30 rows: 15 orig_B1 + 15 orig_H1 vs read-only R34 archive)
        for arm_tag, run_st, run_dir, orig_id in [
            ("orig_B1", b1_st, b1_dir, st["hist_B1_id"]),
            ("orig_H1", h1_st, h1_dir, st["hist_H1_id"]),
        ]:
            hist_dir = R34_OUT_ROOT / st["hist_suite"] / orig_id
            hist_st = _load_states(hist_dir / "states.bin")
            pre = _compare_states_slice(run_st, hist_st, 0, fork_k)
            full_end = max(int(run_st[-1, 0]), int(hist_st[-1, 0])) + 1
            full = _compare_states_slice(run_st, hist_st, 0, full_end)
            ev_l_n, ev_l_sha = _canonical_events_prefix_sha(run_dir / "events.csv", fork_tick)
            ev_r_n, ev_r_sha = _canonical_events_prefix_sha(hist_dir / "events.csv", fork_tick)
            prefix_rows.append(
                {
                    "case_key": ck,
                    "batch": st["batch"],
                    "comparison": f"{arm_tag}_vs_hist_R34",
                    "comparison_group": "historical_anchor_30",
                    "is_hold_120_subcheck_of_37": False,
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "compared_columns": "0..62 (phys; col 63 solve_ms excluded)",
                    **pre,
                    "events_prefix_count_lhs": ev_l_n,
                    "events_prefix_count_rhs": ev_r_n,
                    "events_prefix_sha256_lhs": ev_l_sha,
                    "events_prefix_sha256_rhs": ev_r_sha,
                    "events_prefix_equal": ev_l_sha == ev_r_sha,
                    "full_episode_steps": full["compared_steps"],
                    "full_episode_lhs_sha256": full["lhs_canonical_sha256"],
                    "full_episode_rhs_sha256": full["rhs_canonical_sha256"],
                    "full_episode_bytes_equal": full["canonical_bytes_equal"],
                    "hold_120_lhs_sha256": "",
                    "hold_120_rhs_sha256": "",
                    "hold_120_bytes_equal": "",
                    "plant_all_blocks_lhs_sha256": "",
                    "plant_all_blocks_rhs_sha256": "",
                    "agent_all_lhs_sha256": "",
                    "agent_all_rhs_sha256": "",
                    "hidden_ckpt_status": "NA:legacy_r34_no_binary_checkpoint",
                }
            )

        # 2. Historical orig_B1 vs orig_H1 pre-fork parity (15 rows)
        b1_vs_h1 = _compare_states_slice(b1_st, h1_st, 0, fork_k)
        b1_ev_n, b1_ev_sha = _canonical_events_prefix_sha(b1_dir / "events.csv", fork_tick)
        b1_p_dig = json.loads((b1_dir / "fork_checkpoint_plant_digests.json").read_text())
        prefix_rows.append(
            {
                "case_key": ck,
                "batch": st["batch"],
                "comparison": "orig_B1_vs_orig_H1",
                "comparison_group": "orig_B1_vs_orig_H1_15",
                "is_hold_120_subcheck_of_37": False,
                "fork_k": fork_k,
                "fork_tick": fork_tick,
                "compared_columns": "0..62 (phys; col 63 solve_ms excluded)",
                **b1_vs_h1,
                "events_prefix_count_lhs": b1_ev_n,
                "events_prefix_count_rhs": h1_ev_n,
                "events_prefix_sha256_lhs": b1_ev_sha,
                "events_prefix_sha256_rhs": h1_ev_sha,
                "events_prefix_equal": b1_ev_sha == h1_ev_sha,
                "full_episode_steps": "",
                "full_episode_lhs_sha256": "",
                "full_episode_rhs_sha256": "",
                "full_episode_bytes_equal": "",
                "hold_120_lhs_sha256": "",
                "hold_120_rhs_sha256": "",
                "hold_120_bytes_equal": "",
                "plant_all_blocks_lhs_sha256": b1_p_dig["all_blocks_sha256"],
                "plant_all_blocks_rhs_sha256": h1_p_dig["all_blocks_sha256"],
                "agent_all_lhs_sha256": "",
                "agent_all_rhs_sha256": h1_a_ckpt["agent_all_sha256"],
                "hidden_ckpt_status": "plant_only:B1_vs_H1_distinct_policy_fsm",
            }
        )

        # 3. Counterfactual branches vs orig_H1 (37 rows: 15 HOLD + 7 ARM + 15 BASE)
        cf_branches = ["HOLD", "ARM", "BASE"] if st["arm_eligible_by_hist_dy"] else ["HOLD", "BASE"]
        for br in cf_branches:
            cf_dir = RUNS_DIR / f"R35A_{ck}_{br}"
            cf_st = _load_states(cf_dir / "states.bin")
            pre = _compare_states_slice(cf_st, h1_st, 0, fork_k)
            cf_ev_n, cf_ev_sha = _canonical_events_prefix_sha(cf_dir / "events.csv", fork_tick)
            cf_p_dig = json.loads((cf_dir / "fork_checkpoint_plant_digests.json").read_text())
            cf_a_ckpt = json.loads((cf_dir / "fork_checkpoint_agent.json").read_text())

            h120_lhs = ""
            h120_rhs = ""
            h120_eq: Any = ""
            is_h120 = br == "HOLD"
            if is_h120:
                h120 = _compare_states_slice(cf_st, h1_st, fork_k, fork_k + 120)
                h120_lhs = h120["lhs_canonical_sha256"]
                h120_rhs = h120["rhs_canonical_sha256"]
                h120_eq = h120["canonical_bytes_equal"]

            prefix_rows.append(
                {
                    "case_key": ck,
                    "batch": st["batch"],
                    "comparison": f"{br}_vs_orig_H1",
                    "comparison_group": "counterfactual_vs_orig_H1_37",
                    "is_hold_120_subcheck_of_37": is_h120,
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "compared_columns": "0..62 (phys; col 63 solve_ms excluded)",
                    **pre,
                    "events_prefix_count_lhs": cf_ev_n,
                    "events_prefix_count_rhs": h1_ev_n,
                    "events_prefix_sha256_lhs": cf_ev_sha,
                    "events_prefix_sha256_rhs": h1_ev_sha,
                    "events_prefix_equal": cf_ev_sha == h1_ev_sha,
                    "full_episode_steps": "",
                    "full_episode_lhs_sha256": "",
                    "full_episode_rhs_sha256": "",
                    "full_episode_bytes_equal": "",
                    "hold_120_lhs_sha256": h120_lhs,
                    "hold_120_rhs_sha256": h120_rhs,
                    "hold_120_bytes_equal": h120_eq,
                    "plant_all_blocks_lhs_sha256": cf_p_dig["all_blocks_sha256"],
                    "plant_all_blocks_rhs_sha256": h1_p_dig["all_blocks_sha256"],
                    "agent_all_lhs_sha256": cf_a_ckpt["agent_all_sha256"],
                    "agent_all_rhs_sha256": h1_a_ckpt["agent_all_sha256"],
                    "hidden_ckpt_status": "verified_11_plant_blocks_plus_fsm_obs_rng",
                }
            )

            # Per-block hidden state digest rows for all 11 plant blocks + plant_all + fsm + obs_filter + agent_all
            for bname, binfo in h1_p_meta["blocks"].items():
                l_sha = cf_p_dig["block_sha256"][bname]
                r_sha = h1_p_dig["block_sha256"][bname]
                hidden_rows.append(
                    {
                        "case_key": ck,
                        "branch": br,
                        "reference": "orig_H1",
                        "fork_k": fork_k,
                        "fork_tick": fork_tick,
                        "domain": "plant_binary_block",
                        "component": bname,
                        "offset_bytes": int(binfo["offset"]),
                        "nbytes": int(binfo["nbytes"]),
                        "lhs_sha256": l_sha,
                        "rhs_sha256": r_sha,
                        "exact_match": l_sha == r_sha,
                        "note": "",
                    }
                )
            hidden_rows.append(
                {
                    "case_key": ck,
                    "branch": br,
                    "reference": "orig_H1",
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "domain": "plant_binary_all",
                    "component": "all_11_blocks_concat",
                    "offset_bytes": 0,
                    "nbytes": 29208,
                    "lhs_sha256": cf_p_dig["all_blocks_sha256"],
                    "rhs_sha256": h1_p_dig["all_blocks_sha256"],
                    "exact_match": cf_p_dig["all_blocks_sha256"] == h1_p_dig["all_blocks_sha256"],
                    "note": "",
                }
            )
            # Agent FSM
            hidden_rows.append(
                {
                    "case_key": ck,
                    "branch": br,
                    "reference": "orig_H1",
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "domain": "agent_fsm",
                    "component": "controller_fsm_snapshot",
                    "offset_bytes": "",
                    "nbytes": len(
                        json.dumps(cf_a_ckpt["fsm_snapshot"], sort_keys=True).encode("utf-8")
                    ),
                    "lhs_sha256": cf_a_ckpt["fsm_sha256"],
                    "rhs_sha256": h1_a_ckpt["fsm_sha256"],
                    "exact_match": cf_a_ckpt["fsm_sha256"] == h1_a_ckpt["fsm_sha256"],
                    "note": "",
                }
            )
            # Agent Obs Filter / Delay Queue / RNG
            cf_obs = cf_a_ckpt.get("obs_filter")
            h1_obs = h1_a_ckpt.get("obs_filter")
            if cf_obs is None and h1_obs is None:
                obs_l_sha = "NA:oracle_no_obs_filter"
                obs_r_sha = "NA:oracle_no_obs_filter"
                obs_nbytes: Any = 0
                obs_match = True
                obs_note = "oracle_mode_obs_filter_null"
            else:
                obs_l_bytes = json.dumps(cf_obs, sort_keys=True).encode("utf-8")
                obs_r_bytes = json.dumps(h1_obs, sort_keys=True).encode("utf-8")
                obs_l_sha = _sha256_bytes(obs_l_bytes)
                obs_r_sha = _sha256_bytes(obs_r_bytes)
                obs_nbytes = len(obs_l_bytes)
                obs_match = obs_l_sha == obs_r_sha
                obs_note = "deployable_obs_delay_queue_plus_numpy_rng_bit_generator_state"
            hidden_rows.append(
                {
                    "case_key": ck,
                    "branch": br,
                    "reference": "orig_H1",
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "domain": "agent_perception",
                    "component": "deployable_obs_filter_queue_and_rng",
                    "offset_bytes": "",
                    "nbytes": obs_nbytes,
                    "lhs_sha256": obs_l_sha,
                    "rhs_sha256": obs_r_sha,
                    "exact_match": obs_match,
                    "note": obs_note,
                }
            )
            hidden_rows.append(
                {
                    "case_key": ck,
                    "branch": br,
                    "reference": "orig_H1",
                    "fork_k": fork_k,
                    "fork_tick": fork_tick,
                    "domain": "agent_all",
                    "component": "agent_fsm_plus_obs_filter_combined",
                    "offset_bytes": "",
                    "nbytes": "",
                    "lhs_sha256": cf_a_ckpt["agent_all_sha256"],
                    "rhs_sha256": h1_a_ckpt["agent_all_sha256"],
                    "exact_match": cf_a_ckpt["agent_all_sha256"] == h1_a_ckpt["agent_all_sha256"],
                    "note": "",
                }
            )

    coverage_doc = {
        "schema_version": "r35a_hidden_state_coverage_v2",
        "total_counterfactual_pairs": 37,
        "plant_checkpoint_total_bytes": 29208,
        "plant_blocks_included": block_layout_ref,
        "agent_components_included": [
            "controller_fsm_snapshot (phase, phase_enter_tick, phase_cmd_sent, sub_iters, cid, last_cmd_tick, grasp_xy/z, place_xy, active_slot_b_xy, slot_shifted, recovery_attempts/actions, base_reposition_count, inhand_polish_count, cancel_count, carry_lost_ticks, stale_wait_ticks, trace)",
            "deployable_obs_filter_queue_and_rng (delay FIFO queue, last_obs, drop_count, NumPy PCG64 bit_generator.state on D34 deployable runs; explicit null on oracle runs)",
        ],
        "not_captured_or_missing": [
            "MuJoCo internal transient solver workspace arena (mjData->arena / efc_* temporary scratch) not serialized in fork_checkpoint_plant.bin; indirectly verified via exact 0.0 trajectory equality through k-1 and deterministic cold-start replay.",
            "C++ heap pointers, OS thread IDs, and LibTorch internal scratch allocators (non-portable across processes).",
            "Legacy R34 archive runs (30 historical anchor references) did not write fork_checkpoint_plant.bin; parity against historical R34 is verified via full-episode 500 Hz states.bin cols 0..62 canonical SHA-256 (30/30 exact) and events.csv prefix SHA-256 (30/30 exact).",
            "states.bin column 63 (wall-clock solver time solve_ms) is excluded from physical state SHA-256 because wall-clock timing is non-deterministic.",
            "On oracle runs (13/15 states, 33/37 counterfactuals), obs_filter is null by design (no perception noise filter instantiated).",
            "orig_B1_vs_orig_H1 (15 rows) compares distinct policies (B1 vs H1) whose pre-fork physical trajectory and 11-block plant checkpoint match identically, while agent FSM policy tags differ by design.",
        ],
    }
    return prefix_rows, hidden_rows, coverage_doc


def build_a1_2_rescore_hold_and_natural(
    matrix: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    g2_eps = {
        r["run_id"]: r
        for r in csv.DictReader(
            _git_blob(LEGACY_G2_COMMIT, "reports/r35a/episodes.csv").decode("utf-8").splitlines()
        )
    }
    st_by_key = {st["case_key"]: st for st in matrix["states"]}
    rescore_rows: list[dict[str, Any]] = []
    hold_rows: list[dict[str, Any]] = []
    v2_by_id: dict[str, dict[str, Any]] = {}
    outcome_diffs: list[str] = []

    def _cond(st: dict[str, Any]) -> str:
        return f"{st['suite_prefix']}_{st['obs_mode']}"

    def _layout(st: dict[str, Any]) -> str:
        return "l_station_90deg" if st["suite_prefix"] == "L34" else "parallel_two_station"

    for cell in matrix["cells"]:
        rid = cell["run_id"]
        st = st_by_key[cell["case_key"]]
        rdir = RUNS_DIR / rid
        rep = json.loads((rdir / "agent_report.json").read_text(encoding="utf-8"))
        phys = extract_anonymous_physics_v2(rdir)
        sc = score_r35a_episode_v2(
            phys,
            target_slot_xy=st["public_task"]["slot_b_xy"],
            layout=_layout(st),
            report=rep,
            fork_tick=int(st["expected_fork_tick"]),
            branch=cell["branch"],
        )
        v2_by_id[rid] = sc

        # Check outcome parity vs G2 episodes.csv
        g2 = g2_eps[rid]
        for k in ("at42", "verified_claim42", "false_claim", "safety_stop", "terminal_reason"):
            if str(sc[k]) != g2[k]:
                outcome_diffs.append(f"{rid}.{k}: g2={g2[k]} -> v2={sc[k]}")

        rescore_rows.append(
            {
                "run_id": rid,
                "case_key": cell["case_key"],
                "batch": cell["batch"],
                "gate": cell["gate"],
                "condition": _cond(st),
                "branch": cell["branch"],
                "origin_step": sc["origin_step"],
                "first_recorded_step": sc["first_recorded_step"],
                "last_recorded_step": sc["last_recorded_step"],
                "step_contiguous": sc["step_contiguous"],
                "missing_gap_count": sc["missing_gap_count"],
                "duplicate_step_count": sc["duplicate_step_count"],
                "out_of_order_count": sc["out_of_order_count"],
                "first_stop_marker_step": sc["first_stop_marker_step"],
                "first_phys_viol_step": sc["first_phys_viol_step"],
                "residual_steps_after_stop": sc["residual_steps_after_stop"],
                "safety_stop": sc["safety_stop"],
                "safety_ok_before_42": sc["safety_ok_before_42"],
                "safety_ok_tail_42_44": sc["safety_ok_tail_42_44"],
                "safety_ok_full": sc["safety_ok_full"],
                "at42_window_status": sc["at42_window_status"],
                "at42": sc["at42"],
                "at44_window_status": sc["at44_window_status"],
                "at44": sc["at44"],
                "end42_xy_err_mm_unrounded": repr(sc["end42_xy_err_mm"]),
                "end42_sup": sc["end42_sup"],
                "end42_pad": sc["end42_pad"],
                "end42_obj_spd_unrounded": repr(sc["end42_obj_spd"]),
                "claimed_success": sc["claimed_success"],
                "claim_tick": sc["claim_tick"],
                "claim_window_status": sc["claim_window_status"],
                "verified_claim42": sc["verified_claim42"],
                "false_claim": sc["false_claim"],
                "late_claim": sc["late_claim"],
                "tick4200_active_cmds": sc["tick4200_active_cmds"],
                "first_tick4200_active_event": sc["first_tick4200_active_event"],
                "post4200_active_cmds": sc["post4200_active_cmds"],
                "first_post4200_active_tick": sc["first_post4200_active_tick"],
                "post_deadline_blocked_cmds": sc["post_deadline_blocked_cmds"],
                "post_deadline_walk_stop_k": sc["post_deadline_walk_stop_k"],
                "first_post_deadline_applied_step": sc["first_post_deadline_applied_step"],
                "close_cmd_k": sc["close_cmd_k"],
                "first_dual_pad_k": sc["first_dual_pad_k"],
                "lift_580_k": sc["lift_580_k"],
                "regrasp_max_held_z_unrounded": ""
                if sc["regrasp_max_held_z"] is None
                else repr(sc["regrasp_max_held_z"]),
                "reopen_cmd_k": sc["reopen_cmd_k"],
                "pad_detach_k": sc["pad_detach_k"],
                "unintended_slip_k": sc["unintended_slip_k"],
                "first_qual_win_end_k": sc["first_qual_win_end_k"],
                "retract_done_k": sc["retract_done_k"],
                "whole_body_settled_k": sc["whole_body_settled_k"],
                "active_recovery_chain_complete_42": sc["active_recovery_chain_complete_42"],
                "dt_fork_to_close_cmd_s": sc["dt_fork_to_close_cmd_s"],
                "dt_fork_to_first_dual_pad_s": sc["dt_fork_to_first_dual_pad_s"],
                "dt_close_cmd_to_dual_pad_s": sc["dt_close_cmd_to_dual_pad_s"],
                "dt_fork_to_lift_580_s": sc["dt_fork_to_lift_580_s"],
                "post_fork_walk_cmds": sc["post_fork_walk_cmds"],
                "task_path_m_unrounded": repr(sc["task_path_m"]),
                "post_fork_path_m_unrounded": repr(sc["post_fork_path_m"]),
                "tail_42_44_path_m_unrounded": repr(sc["tail_42_44_path_m"]),
                "terminal_reason": sc["terminal_reason"],
                "evidence_sha256": sc["evidence_sha256"],
            }
        )

        if cell["branch"] in ("HOLD", "orig_H1"):
            ht = sc["hold_ticks"]
            h120 = sc["hold_120"]
            h42 = sc["hold_42"]
            h44 = sc["hold_44"]
            per_j = ht.target_q_per_joint_max_err or (None,) * 6
            hold_rows.append(
                {
                    "run_id": rid,
                    "case_key": cell["case_key"],
                    "batch": cell["batch"],
                    "condition": _cond(st),
                    "branch": cell["branch"],
                    "hold_context": sc["hold_context"],
                    "hold_k": sc["hold_k"],
                    "hold_tick_count": ht.hold_tick_count,
                    "ticks_target_q_exact_zero": ht.target_q_exact_zero,
                    "ticks_target_q_max_abs_err": repr(ht.target_q_max_abs_err)
                    if ht.target_q_max_abs_err is not None
                    else "",
                    "ticks_target_q_err_j0": repr(per_j[0]) if per_j[0] is not None else "",
                    "ticks_target_q_err_j1": repr(per_j[1]) if per_j[1] is not None else "",
                    "ticks_target_q_err_j2": repr(per_j[2]) if per_j[2] is not None else "",
                    "ticks_target_q_err_j3": repr(per_j[3]) if per_j[3] is not None else "",
                    "ticks_target_q_err_j4": repr(per_j[4]) if per_j[4] is not None else "",
                    "ticks_target_q_err_j5": repr(per_j[5]) if per_j[5] is not None else "",
                    "ticks_target_dq_exact_zero": ht.target_dq_exact_zero,
                    "ticks_target_dq_max_abs_err": repr(ht.target_dq_max_abs_err)
                    if ht.target_dq_max_abs_err is not None
                    else "",
                    "hold_120_status": h120["status"] if h120 else "NA",
                    "hold_120_actual_arm_q_max_drift_rad": repr(h120["actual_arm_q_max_drift_rad"])
                    if h120 and h120["actual_arm_q_max_drift_rad"] is not None
                    else "",
                    "hold_120_actual_arm_dq_max_abs_rads": repr(h120["actual_arm_dq_max_abs_rads"])
                    if h120 and h120["actual_arm_dq_max_abs_rads"] is not None
                    else "",
                    "hold_42_status": h42["status"] if h42 else "NA",
                    "hold_42_n_steps": h42["n_steps"] if h42 else 0,
                    "hold_42_all_table_b_sup": h42["all_table_b_sup"] if h42 else "",
                    "hold_42_all_pad_zero": h42["all_pad_zero"] if h42 else "",
                    "hold_42_all_four_feet": h42["all_four_feet"] if h42 else "",
                    "hold_42_obj_drift_3d_max_mm": repr(h42["obj_drift_3d_max_mm"])
                    if h42 and h42["obj_drift_3d_max_mm"] is not None
                    else "",
                    "hold_42_obj_drift_xy_max_mm": repr(h42["obj_drift_xy_max_mm"])
                    if h42 and h42["obj_drift_xy_max_mm"] is not None
                    else "",
                    "hold_42_obj_drift_z_max_mm": repr(h42["obj_drift_z_max_mm"])
                    if h42 and h42["obj_drift_z_max_mm"] is not None
                    else "",
                    "hold_42_obj_spd_max_ms": repr(h42["obj_spd_max_ms"])
                    if h42 and h42["obj_spd_max_ms"] is not None
                    else "",
                    "hold_42_ee_drift_3d_max_mm": repr(h42["ee_drift_3d_max_mm"])
                    if h42 and h42["ee_drift_3d_max_mm"] is not None
                    else "",
                    "hold_42_base_drift_3d_max_mm": repr(h42["base_drift_3d_max_mm"])
                    if h42 and h42["base_drift_3d_max_mm"] is not None
                    else "",
                    "hold_42_base_spd_max_ms": repr(h42["base_spd_max_ms"])
                    if h42 and h42["base_spd_max_ms"] is not None
                    else "",
                    "hold_42_actual_arm_q_max_drift_rad": repr(h42["actual_arm_q_max_drift_rad"])
                    if h42 and h42["actual_arm_q_max_drift_rad"] is not None
                    else "",
                    "hold_42_actual_arm_dq_max_abs_rads": repr(h42["actual_arm_dq_max_abs_rads"])
                    if h42 and h42["actual_arm_dq_max_abs_rads"] is not None
                    else "",
                    "hold_42_max_tilt_deg": repr(h42["max_tilt_deg"])
                    if h42 and h42["max_tilt_deg"] is not None
                    else "",
                    "hold_44_status": h44["status"] if h44 else "NA",
                    "hold_44_n_steps": h44["n_steps"] if h44 else 0,
                    "hold_44_all_table_b_sup": h44["all_table_b_sup"] if h44 else "",
                    "hold_44_all_pad_zero": h44["all_pad_zero"] if h44 else "",
                    "hold_44_all_four_feet": h44["all_four_feet"] if h44 else "",
                    "hold_44_obj_drift_3d_max_mm": repr(h44["obj_drift_3d_max_mm"])
                    if h44 and h44["obj_drift_3d_max_mm"] is not None
                    else "",
                    "hold_44_obj_drift_xy_max_mm": repr(h44["obj_drift_xy_max_mm"])
                    if h44 and h44["obj_drift_xy_max_mm"] is not None
                    else "",
                    "hold_44_obj_drift_z_max_mm": repr(h44["obj_drift_z_max_mm"])
                    if h44 and h44["obj_drift_z_max_mm"] is not None
                    else "",
                    "hold_44_obj_spd_max_ms": repr(h44["obj_spd_max_ms"])
                    if h44 and h44["obj_spd_max_ms"] is not None
                    else "",
                    "hold_44_ee_drift_3d_max_mm": repr(h44["ee_drift_3d_max_mm"])
                    if h44 and h44["ee_drift_3d_max_mm"] is not None
                    else "",
                    "hold_44_base_drift_3d_max_mm": repr(h44["base_drift_3d_max_mm"])
                    if h44 and h44["base_drift_3d_max_mm"] is not None
                    else "",
                    "hold_44_base_spd_max_ms": repr(h44["base_spd_max_ms"])
                    if h44 and h44["base_spd_max_ms"] is not None
                    else "",
                    "hold_44_actual_arm_q_max_drift_rad": repr(h44["actual_arm_q_max_drift_rad"])
                    if h44 and h44["actual_arm_q_max_drift_rad"] is not None
                    else "",
                    "hold_44_actual_arm_dq_max_abs_rads": repr(h44["actual_arm_dq_max_abs_rads"])
                    if h44 and h44["actual_arm_dq_max_abs_rads"] is not None
                    else "",
                    "hold_44_max_tilt_deg": repr(h44["max_tilt_deg"])
                    if h44 and h44["max_tilt_deg"] is not None
                    else "",
                }
            )

    # Preserve the 8 ineligible Batch B ARM rows in rescore_v2.csv too!
    for icell in matrix["ineligible_cells"]:
        ist = st_by_key[icell["case_key"]]
        rescore_rows.append(
            {
                "run_id": icell["run_id"],
                "case_key": icell["case_key"],
                "batch": icell["batch"],
                "gate": icell["gate"],
                "condition": _cond(ist),
                "branch": icell["branch"],
                "origin_step": ist["expected_origin_step"],
                "at42_window_status": "NA:ineligible_arm",
                "at42": "",
                "at44_window_status": "NA:ineligible_arm",
                "at44": "",
                "claim_window_status": "NA:ineligible_arm",
                "terminal_reason": f"ineligible:{icell['reason']}",
            }
        )

    # Natural vs Forced BASE + split milestones matching reports/audit_r35/decisions.csv
    natural_rows: list[dict[str, Any]] = []
    for st in matrix["states"]:
        ck = st["case_key"]
        nat_route = "arm_only" if st["arm_eligible_by_hist_dy"] else "base_reposition"
        nat_branch = "ARM" if nat_route == "arm_only" else "BASE"
        h_sc = v2_by_id[f"R35A_{ck}_HOLD"]
        b_sc = v2_by_id[f"R35A_{ck}_BASE"]
        b1_sc = v2_by_id[f"R35A_{ck}_orig_B1"]
        n_sc = v2_by_id[f"R35A_{ck}_{nat_branch}"]
        a_sc = v2_by_id.get(f"R35A_{ck}_ARM")

        g2_h = g2_eps[f"R35A_{ck}_HOLD"]
        g2_n = g2_eps[f"R35A_{ck}_{nat_branch}"]
        g2_b = g2_eps[f"R35A_{ck}_BASE"]
        g2_b1 = g2_eps[f"R35A_{ck}_orig_B1"]

        natural_rows.append(
            {
                "case_key": ck,
                "batch": st["batch"],
                "condition": _cond(st),
                "h1_if_released": nat_route,
                "remaining_s": round(float(st["expected_remain_s"]), 2),
                "dy_B_mm": round(float(st["expected_dy_B_m"]) * 1000.0, 3),
                "hold_end42_xy_mm_rounded": g2_h["end42_xy_err_mm"],
                "hold_end42_xy_mm_unrounded": repr(h_sc["end42_xy_err_mm"]),
                "hold_post_m_rounded": g2_h["post_fork_path_m"],
                "natural_post_m_rounded": g2_n["post_fork_path_m"],
                "natural_minus_hold_m_rounded": round(
                    float(g2_n["post_fork_path_m"]) - float(g2_h["post_fork_path_m"]), 4
                ),
                "base_post_m_rounded": g2_b["post_fork_path_m"],
                "base_minus_hold_m_rounded": round(
                    float(g2_b["post_fork_path_m"]) - float(g2_h["post_fork_path_m"]), 4
                ),
                "natural_minus_hold_m_unrounded": repr(
                    n_sc["post_fork_path_m"] - h_sc["post_fork_path_m"]
                ),
                "base_minus_hold_m_unrounded": repr(
                    b_sc["post_fork_path_m"] - h_sc["post_fork_path_m"]
                ),
                "base_minus_arm_post_m_rounded": ""
                if a_sc is None
                else round(
                    float(g2_b["post_fork_path_m"])
                    - float(g2_eps[f"R35A_{ck}_ARM"]["post_fork_path_m"]),
                    4,
                ),
                "base_minus_arm_post_m_unrounded": ""
                if a_sc is None
                else repr(b_sc["post_fork_path_m"] - a_sc["post_fork_path_m"]),
                "arm_close_cmd_s": "" if a_sc is None else a_sc["dt_fork_to_close_cmd_s"],
                "arm_first_dual_pad_s": "" if a_sc is None else a_sc["dt_fork_to_first_dual_pad_s"],
                "arm_contact_minus_cmd_s": ""
                if a_sc is None
                else a_sc["dt_close_cmd_to_dual_pad_s"],
                "arm_lift_580_s": "" if a_sc is None else a_sc["dt_fork_to_lift_580_s"],
                "arm_reopen_cmd_s": "" if a_sc is None else a_sc["dt_fork_to_reopen_cmd_s"],
                "arm_first_qual_win_s": "" if a_sc is None else a_sc["dt_fork_to_first_qual_win_s"],
                "arm_retract_s": "" if a_sc is None else a_sc["dt_fork_to_retract_s"],
                "arm_settle_s": "" if a_sc is None else a_sc["dt_fork_to_settle_s"],
                "base_close_cmd_s": b_sc["dt_fork_to_close_cmd_s"],
                "base_first_dual_pad_s": b_sc["dt_fork_to_first_dual_pad_s"],
                "base_contact_minus_cmd_s": b_sc["dt_close_cmd_to_dual_pad_s"],
                "base_lift_580_s": b_sc["dt_fork_to_lift_580_s"],
                "base_reopen_cmd_s": b_sc["dt_fork_to_reopen_cmd_s"],
                "base_first_qual_win_s": b_sc["dt_fork_to_first_qual_win_s"],
                "base_retract_s": b_sc["dt_fork_to_retract_s"],
                "base_settle_s": b_sc["dt_fork_to_settle_s"],
                "base_minus_arm_first_dual_pad_s": ""
                if a_sc is None
                else round(
                    b_sc["dt_fork_to_first_dual_pad_s"] - a_sc["dt_fork_to_first_dual_pad_s"], 3
                ),
                "b1_close_cmd_s": b1_sc["dt_fork_to_close_cmd_s"],
                "b1_first_dual_pad_s": b1_sc["dt_fork_to_first_dual_pad_s"],
                "b1_contact_minus_cmd_s": round(b1_sc["dt_close_cmd_to_dual_pad_s"], 3),
                "b1_minus_base_end42_xy_mm_rounded": round(
                    float(g2_b1["end42_xy_err_mm"]) - float(g2_b["end42_xy_err_mm"]), 3
                ),
                "b1_minus_base_end42_xy_mm_unrounded": repr(
                    b1_sc["end42_xy_err_mm"] - b_sc["end42_xy_err_mm"]
                ),
                "natural_at42": n_sc["at42"],
                "base_at42": b_sc["at42"],
            }
        )

    return rescore_rows, hold_rows, natural_rows, outcome_diffs


def build_a1_3_g3_v2(matrix: dict[str, Any]) -> dict[str, str]:
    """Generate lossless reports/r35a/g3_v2/ package strictly separating policy / simulator / judge."""
    G3_V2_DIR.mkdir(parents=True, exist_ok=True)
    st0 = matrix["states"][0]
    assert st0["case_key"] == "C34_F7_late_time_infeasible_b_s0"

    h1_dir = RUNS_DIR / "R35A_C34_F7_late_time_infeasible_b_s0_orig_H1"
    h1_st = _load_states(h1_dir / "states.bin")
    h1_rep = json.loads((h1_dir / "agent_report.json").read_text(encoding="utf-8"))
    h1_sc = score_r35a_episode_v2(
        extract_anonymous_physics_v2(h1_dir),
        target_slot_xy=st0["public_task"]["slot_b_xy"],
        layout="parallel_two_station",
        report=h1_rep,
        fork_tick=int(st0["expected_fork_tick"]),
        branch="orig_H1",
    )

    origin_k = int(st0["expected_origin_step"])  # 5750
    fork_k = int(st0["expected_fork_k"])  # 21435
    fork_tick = int(st0["expected_fork_tick"])  # 3137
    end_k = int(h1_st[-1, 0])  # 21554

    # 1. contract.json
    contract = {
        "schema_version": "r35a_g3_v2_contract",
        "route": "R35-A",
        "owner": "agy",
        "g3_policy_scope": "frozen_H1_only",
        "g3_testbed_scope": "testbed34_original_short_120_step_HOLD_only",
        "description": (
            "Lossless G3 v2 integration contract separating policy-visible task inputs, "
            "simulator-only disturbance scripts, and judge-only reference traces & expectations."
        ),
        "information_boundary": {
            "policy_visible_file": "inputs.json#g3_online_tasks[*].policy_visible",
            "simulator_only_file": "inputs.json#g3_online_tasks[*].simulator_only",
            "judge_only_files": ["judge.json", "trace_hashes.csv"],
            "hard_prohibitions": [
                "Decision policy MUST NOT read simulator_only, judge.json, trace_hashes.csv, future states, fault tables, or reference action sequences.",
                "Do NOT use testbed35a extended HOLD in place of testbed34 original short 120-step HOLD for G3 sync parity.",
                "Do NOT compare raw ticks.bin HOLD control columns directly between testbed35a (actual latch target) and legacy testbed34 logs (stale solver value).",
                "Do NOT treat reports/r35a/codex_g3_fixture.json (v1, 7 traces, 160-row cap, 6-decimal rounded) as a blind test or online G3 input; v1 is diagnostic-only.",
            ],
        },
        "conventions": {
            "units": {"length": "m", "angle": "rad", "time": "s", "force": "N", "velocity": "m/s"},
            "clocks": {
                "physics_hz": 500,
                "control_ipc_hz": 100,
                "origin_alignment": "step = origin_step + 5 * tick",
                "strict_42s_window_rel_steps": "[20900, 21000)",
                "claim_window_rel_steps": "[5*claim_tick - 100, 5*claim_tick)",
                "deadline_tick": 4200,
                "tick_4200_policy": "Verification and necessary protective actions only; no new active task motion.",
            },
            "coordinate_frames": {
                "world": "MuJoCo Z-up inertial frame; Parallel Station A/B normal +X (yaw=0)",
                "base_body": "Quadruped base_link (+X forward, +Y left, +Z up); OP_WALK [vx_body, vy_body, wyaw_rad_s]",
                "ee_site": "ARX-X5 site x5_ee in world frame; OP_MOVE_ARM [dx_world, dy_world, dz_world]",
                "cube_center": "target_cube freejoint CoM in world frame",
            },
            "quaternions": {
                "feed_ee_quat_indices_11_15": "xyzw",
                "feed_obj_quat_indices_48_52": "wxyz",
                "note_for_public_rua_api": "Convert obj_quat wxyz -> xyzw when mapping into public rua.core.types.Pose",
            },
            "binary_layout": {
                "states_bin": "64 IEEE-754 little-endian float64 (<f8) columns per 2 ms step; cols 0..62 physical state hashed; col 63 wall-clock solve_ms excluded from parity hash",
                "credential_and_wallclock_exclusions": [
                    "events.csv:mono_ns (monotonic wall clock)",
                    "states.bin:col_63 (solve_ms wall clock)",
                    "IPC session auth token / socket path",
                ],
            },
        },
        "non_g3_exclusions": [
            "L-station 90-deg scenarios (L34_*) are outside Codex B current parallel two-station target domain.",
            "Deployable noisy scenarios (D34_*) are outside G3 sync oracle parity gate.",
            "Counterfactual interventions (ARM, BASE, extended HOLD) are single-point research interventions, NOT online deployable policies.",
            "reports/r35a/codex_g3_fixture.json (v1) is diagnostic-only and superseded for G3 by reports/r35a/g3_v2/.",
        ],
    }

    # 2. inputs.json (strictly anonymized policy_visible vs segregated simulator_only!)
    inputs = {
        "schema_version": "r35a_g3_v2_inputs",
        "g3_online_tasks": [
            {
                "task_slot_id": "g3_task_04",
                "policy_visible": {
                    "task_id": "g3_task_04",
                    "layout": "parallel_two_station",
                    "obs_mode": "oracle",
                    "duration_ticks": 4200,
                    "public_task": {"slot_b_xy": [0.425, 0.9]},
                },
                "simulator_only": {
                    "warning": "SIMULATOR ONLY - POLICY MUST NEVER READ THIS OBJECT",
                    "required_testbed": "testbed34",
                    "required_policy_for_g3": "frozen_H1",
                    "scene_file": "research/r34/scenes/scene_two_station.xml",
                    "scene_file_sha256": sha256_file(
                        REPO_ROOT / "research/r34/scenes/scene_two_station.xml"
                    ),
                    "phase": 0,
                    "shift": 0,
                    "init_grip": 0.044,
                    "disturbance_lines": list(st0["disturbances"]),
                    "disturbance_lines_sha256": _sha256_bytes(
                        ("\n".join(st0["disturbances"]) + "\n").encode("utf-8")
                    ),
                    "extend_hold": False,
                    "extra_cycles": 0,
                },
            }
        ],
        "non_g3_diagnostic_catalog": [
            {
                "diagnostic_id": "v1_legacy_diagnostic_bundle",
                "path": "reports/r35a/codex_g3_fixture.json",
                "g3_eligible": False,
                "reason": "Legacy v1 diagnostic export (6-decimal rounded, 160-row truncated, includes non-G3 L-station, deployable, and counterfactual traces).",
            },
            {
                "diagnostic_id": "r35a_lstation_oracle",
                "g3_eligible": False,
                "reason": "90-deg L-station geometry outside Codex B current G3 parallel target domain.",
            },
            {
                "diagnostic_id": "r35a_deployable_noisy",
                "g3_eligible": False,
                "reason": "Deployable observation noise outside G3 sync oracle parity gate.",
            },
            {
                "diagnostic_id": "r35a_counterfactual_arm_base_ext_hold",
                "g3_eligible": False,
                "reason": "Single-decision counterfactual interventions and testbed35a extended HOLD; not online G3 policies or testbed34 short HOLD.",
            },
        ],
    }

    # 3. judge.json (lossless untruncated events + judge expectations + 6 calibration scoring fixtures!)
    raw_events_lossless: list[dict[str, Any]] = []
    with (h1_dir / "events.csv").open(encoding="utf-8", newline="") as f:
        for seq_idx, row in enumerate(csv.DictReader(f)):
            raw_events_lossless.append(
                {
                    "seq": seq_idx,
                    "plant_event_tick": int(row["tick"]),
                    "plant_event_step": int(row["step"]),
                    "sim_time_s_exact_str": row["sim_time"],
                    "event": row["event"],
                    "request_id": int(row["id"]),
                    "post_exec_epoch": int(row["epoch"]),
                    "proposed_epoch": "missing_in_testbed35a_events_csv",
                    "receive_step": "missing_in_testbed35a_events_csv",
                    "applied_step": "missing_in_testbed35a_events_csv",
                    "cmd_vec_exact_str": [row["dx"], row["dy"], row["dz"]],
                    "dur_exact_str": row["dur"],
                    "grip_exact_str": row["grip"],
                }
            )
    assert (
        len(raw_events_lossless)
        == len((h1_dir / "events.csv").read_text(encoding="utf-8").splitlines()) - 1
    )

    # Lossless proposal-side decision log from agent_report.json (strictly judge-only!)
    decision_log = h1_rep.get("decisions", [])

    # 6 explicit scoring calibration fixtures (with provenance tags) for scoring35a_v2.py
    scoring_fixtures = [
        {
            "fixture_id": "score_calib_01_genuine_delivery",
            "provenance": "synthetic_unit_fixture:tests/r35a/test_scoring35a_v2.py::test_g3_v2_calibration_fixtures",
            "category": "genuine_delivery",
            "expected": {
                "at42_window_status": "PASS",
                "at42": True,
                "claim_window_status": "PASS",
                "verified_claim42": True,
                "false_claim": False,
                "late_claim": False,
                "safety_ok_before_42": True,
            },
        },
        {
            "fixture_id": "score_calib_02_premature_claim",
            "provenance": "synthetic_unit_fixture:tests/r35a/test_scoring35a_v2.py::test_g3_v2_calibration_fixtures",
            "category": "premature_claim",
            "expected": {
                "at42_window_status": "PASS",
                "at42": True,
                "claim_window_status": "FAIL",
                "verified_claim42": False,
                "false_claim": True,
            },
        },
        {
            "fixture_id": "score_calib_03_missing_frame_gap",
            "provenance": "synthetic_unit_fixture:tests/r35a/test_scoring35a_v2.py::test_g3_v2_calibration_fixtures",
            "category": "missing_frames",
            "expected": {
                "step_contiguous": False,
                "missing_gap_count": 1,
                "at42_window_status": "NA:missing_frame_gap",
                "at42": False,
                "verified_claim42": False,
            },
        },
        {
            "fixture_id": "score_calib_04_boundary_tick_4200_vs_4201",
            "provenance": "synthetic_unit_fixture:tests/r35a/test_scoring35a_v2.py::test_g3_v2_calibration_fixtures",
            "category": "boundary_tick",
            "expected": {
                "tick_4200_verified_claim42": True,
                "tick_4200_late_claim": False,
                "tick_4201_verified_claim42": False,
                "tick_4201_late_claim": True,
                "tick_4200_active_cmd_detected": 1,
            },
        },
        {
            "fixture_id": "score_calib_05_tail_only_44s_pass",
            "provenance": "synthetic_unit_fixture:tests/r35a/test_scoring35a_v2.py::test_g3_v2_calibration_fixtures",
            "category": "tail_only_pass",
            "expected": {
                "at42_window_status": "FAIL",
                "at42": False,
                "at44_window_status": "PASS",
                "at44": True,
                "verified_claim42": False,
            },
        },
        {
            "fixture_id": "score_calib_06_safety_stop_and_residual",
            "provenance": "synthetic_unit_fixture:tests/r35a/test_scoring35a_v2.py::test_g3_v2_calibration_fixtures",
            "category": "safety_stop_trigger",
            "expected": {
                "safety_stop": True,
                "safety_ok_before_42": False,
                "residual_steps_after_stop": 5,
                "at42": False,
                "verified_claim42": False,
            },
        },
    ]

    judge = {
        "schema_version": "r35a_g3_v2_judge",
        "warning": "JUDGE ONLY - POLICY MUST NEVER READ THIS FILE",
        "task_slot_id": "g3_task_04",
        "reference_identity": {
            "case_key": "C34_F7_late_time_infeasible_b_s0",
            "reference_policy": "frozen_H1_original_short_HOLD",
            "source_run_id": "R35A_C34_F7_late_time_infeasible_b_s0_orig_H1",
            "historical_r34_id": "C34_F7_late_time_infeasible_b_s0_H1",
            "historical_r34_full_episode_exact": True,
        },
        "expected_judge_assertions": {
            "allocation_class": "independent_time_refusal",
            "origin_step": origin_k,
            "fork_tick": fork_tick,
            "fork_step": fork_k,
            "remaining_s": 10.63,
            "d3_t_need_s": 10.8,
            "refusal_reason": "unrecoverable_time_infeasible_b",
            "hold_steps": 120,
            "hold_start_step": fork_k,
            "hold_end_step": end_k,
            "total_recorded_steps": int(len(h1_st)),
            "floor_contact_at_refusal": False,
            "table_b_support_during_hold_120": True,
            "pad_contacts_zero_during_hold_120": True,
            "four_feet_during_hold_120": True,
            "claimed_success": False,
            "aborted": True,
            "safety_stop": False,
            "at42_window_status": "NA:truncated",
            "at42": False,
            "verified_claim42": False,
            "hold_42_status": "NA:truncated",
            "hold_44_status": "NA:truncated",
            "must_not_credit_as_delivery_or_long_hold": True,
        },
        "lossless_reference_events": {
            "truncated": False,
            "total_events": len(raw_events_lossless),
            "last_event_tick": raw_events_lossless[-1]["plant_event_tick"],
            "epoch_semantics_note": (
                "events.csv logs post-execution epoch after OP_CANCEL / OP_RELEASE increments; "
                "proposed_epoch, receive_step, and applied_step are explicitly marked missing_in_testbed35a_events_csv "
                "rather than back-computed."
            ),
            "events": raw_events_lossless,
        },
        "reference_decision_log": decision_log,
        "large_local_reference_artifacts": {
            "note": "Large binary trajectories stay outside git on the local workstation; full lengths and SHA-256 digests are sealed in trace_hashes.csv.",
            "states_bin_bytes": (h1_dir / "states.bin").stat().st_size,
            "states_bin_sha256": sha256_file(h1_dir / "states.bin"),
            "states_phys_cols_0_62_sha256": h1_sc["evidence_sha256"],
            "events_csv_bytes": (h1_dir / "events.csv").stat().st_size,
            "markers_csv_bytes": (h1_dir / "markers.csv").stat().st_size,
        },
        "scoring_calibration_fixtures": scoring_fixtures,
    }

    # 4. trace_hashes.csv (segmented digests of C34 F7 s0 orig_H1 short HOLD ONLY!)
    def _seg_row(name: str, start_s: int, end_s_excl: int, cols: str, note: str) -> dict[str, Any]:
        sub = h1_st[(h1_st[:, 0] >= start_s) & (h1_st[:, 0] < end_s_excl)]
        assert len(sub) == end_s_excl - start_s
        buf = np.ascontiguousarray(sub[:, :63], dtype="<f8").tobytes()
        return {
            "task_slot_id": "g3_task_04",
            "reference_run_id": "R35A_C34_F7_late_time_infeasible_b_s0_orig_H1",
            "segment": name,
            "artifact_kind": "states.bin",
            "start_step": start_s,
            "end_step_inclusive": end_s_excl - 1,
            "n_steps": len(sub),
            "columns": cols,
            "dtype_endianness": "float64_little_endian",
            "excluded_fields": "col_63_solve_ms;mono_ns;ipc_token",
            "byte_length": len(buf),
            "sha256": _sha256_bytes(buf),
            "note": note,
        }

    # Canonicalized events.csv (stripping mono_ns wall clock column only!)
    ev_norm_lines = []
    with (h1_dir / "events.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            ev_norm_lines.append(
                ",".join(
                    [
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
                    ]
                )
            )
    ev_norm_bytes = ("\n".join(ev_norm_lines) + "\n").encode("utf-8")
    markers_bytes = (h1_dir / "markers.csv").read_bytes().replace(b"\r\n", b"\n")

    trace_rows = [
        _seg_row("pre_origin", 0, origin_k, "0..62", "Settle & homing before origin_step=5750"),
        _seg_row(
            "origin_to_pre_fork",
            origin_k,
            fork_k,
            "0..62",
            "Task execution up to pre-refusal step k-1=21434 (tick 3137)",
        ),
        _seg_row(
            "hold_120_short",
            fork_k,
            end_k + 1,
            "0..62",
            "Original testbed34 short 120-step HOLD segment (21435..21554); do NOT compare against extended HOLD",
        ),
        _seg_row(
            "full_post_origin",
            origin_k,
            end_k + 1,
            "0..62",
            "Complete post-origin trajectory (5750..21554)",
        ),
        _seg_row(
            "full_episode",
            0,
            end_k + 1,
            "0..62",
            "Full cold-start episode matching historical R34 C34_F7_late_time_infeasible_b_s0_H1 bit-for-bit",
        ),
        {
            "task_slot_id": "g3_task_04",
            "reference_run_id": "R35A_C34_F7_late_time_infeasible_b_s0_orig_H1",
            "segment": "events_canonical_no_mono_ns",
            "artifact_kind": "events.csv",
            "start_step": origin_k,
            "end_step_inclusive": fork_k,
            "n_steps": len(ev_norm_lines),
            "columns": "tick,step,sim_time,event,id,epoch,dx,dy,dz,dur,grip",
            "dtype_endianness": "utf8_lf",
            "excluded_fields": "mono_ns",
            "byte_length": len(ev_norm_bytes),
            "sha256": _sha256_bytes(ev_norm_bytes),
            "note": "Lossless untruncated events (no 160-row cap, no 6-decimal rounding); mono_ns stripped.",
        },
        {
            "task_slot_id": "g3_task_04",
            "reference_run_id": "R35A_C34_F7_late_time_infeasible_b_s0_orig_H1",
            "segment": "markers_lf",
            "artifact_kind": "markers.csv",
            "start_step": 0,
            "end_step_inclusive": end_k,
            "n_steps": len(markers_bytes.splitlines()) - 1,
            "columns": "step,cycle,event",
            "dtype_endianness": "utf8_lf",
            "excluded_fields": "none",
            "byte_length": len(markers_bytes),
            "sha256": _sha256_bytes(markers_bytes),
            "note": "Exact plant markers through END,hold_done. ticks.bin HOLD cols intentionally excluded across testbed35a vs testbed34.",
        },
    ]

    readme_text = """# SYS0-R35-A G3 v2 Input, Judge & Reference Package

This directory (`reports/r35a/g3_v2/`) is the lossless G3 v2 handoff package produced by **agy (R35-A)** for **GPT-Chat** audit and **Codex (R35-B)** Gate G3 sync integration (`frozen_H1` + `testbed34` original short 120-step `HOLD`).

## Files & Strict Information Firewall

| File | Audience | Contents |
|---|---|---|
| `contract.json` | Public / Shared | Units, clocks (`step = origin + 5*tick`), coordinate frames, quaternion conventions (`ee` xyzw vs `obj` wxyz), binary layout, excluded wall-clock/credential fields, and explicit non-G3 exclusions. |
| `inputs.json` | Split (`policy_visible` vs `simulator_only`) | Anonymized task `g3_task_04` (`C34 F7 s0` under `testbed34` + `frozen_H1`). Policy code MUST read ONLY `policy_visible`; disturbance lines & scene path live strictly in `simulator_only`. |
| `judge.json` | **Judge Only** | Expected time-refusal assertions (`origin=5750`, `fork_tick=3137`, `fork_step=21435`, `120`-step short `HOLD`, `at42=NA`), lossless untruncated reference events (distinguishing `post_exec_epoch` and explicitly marking fields absent from `events.csv`), and 6 calibration scoring fixture specs. |
| `trace_hashes.csv` | **Judge Only** | Segmented little-endian `float64` SHA-256 digests (`pre_origin`, `origin_to_pre_fork`, `hold_120_short`, `full_post_origin`, `full_episode`, canonical `events.csv` sans `mono_ns`, `markers.csv`). |

## Critical Integration Rules

1. **Original `testbed34` Short `HOLD` Only**: Do NOT substitute `testbed35a` extended `HOLD` or compare extended-HOLD digests against short 120-step `HOLD`.
2. **`ticks.bin` Control Column Caveat**: `testbed35a` records actual latched joint targets during `HOLD`, whereas legacy `testbed34` logs may retain stale solver output; do NOT assert raw byte equality on `ticks.bin` HOLD columns across binaries.
3. **Legacy v1 Superseded**: `reports/r35a/codex_g3_fixture.json` (v1, 7 traces) is retained solely for historical diagnostic reference and MUST NOT be used for blind testing or online G3 runs.

## Verification Entry Points

```bash
# Pure-stdlib zero-dependency offline verifier (clean checkout)
python3 -I -B research/r35a/verify_r35a.py

# Step-indexed scorer v2 + G3 v2 calibration fixtures + verifier negative tests
uv run --locked pytest -v tests/r35a/
```
"""

    hashes: dict[str, str] = {}
    hashes["g3_v2/contract.json"] = _write_json_lf(G3_V2_DIR / "contract.json", contract)
    hashes["g3_v2/inputs.json"] = _write_json_lf(G3_V2_DIR / "inputs.json", inputs)
    hashes["g3_v2/judge.json"] = _write_json_lf(G3_V2_DIR / "judge.json", judge)
    hashes["g3_v2/trace_hashes.csv"] = _write_csv_lf(
        G3_V2_DIR / "trace_hashes.csv", list(trace_rows[0].keys()), trace_rows
    )
    readme_bytes = readme_text.encode("utf-8")
    assert b"\r" not in readme_bytes
    (G3_V2_DIR / "README.md").write_bytes(readme_bytes)
    hashes["g3_v2/README.md"] = _sha256_bytes(readme_bytes)
    return hashes


def build_a2_historical_audit() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read-only host audit of the 5 historical R34 [10.8, 15.5) s events + F7 s0 & paired partners."""
    target_cases = [
        ("D34_F2_borderline_offset_nudge_s5", "B1", "in_10_8_to_15_5_subset"),
        ("D34_F3_far_misalign_A_gust_s2", "H1", "in_10_8_to_15_5_subset"),
        ("D34_F3_far_misalign_A_gust_s5", "B1", "in_10_8_to_15_5_subset_priority"),
        ("D34_F6_sideways_cube_nudge_s1", "B1", "in_10_8_to_15_5_subset"),
        ("D34_F7_late_time_infeasible_b_s1", "B1", "in_10_8_to_15_5_subset"),
        ("D34_F7_late_time_infeasible_b_s0", "B1", "d2_divergence_reference_check"),
    ]
    rows: list[dict[str, Any]] = []
    deep_notes: dict[str, Any] = {}

    for ck, focus_arm, tag in target_cases:
        partner_arm = "H1" if focus_arm == "B1" else "B1"
        d_focus = R34_OUT_ROOT / "confirm34_deployable" / f"{ck}_{focus_arm}"
        d_part = R34_OUT_ROOT / "confirm34_deployable" / f"{ck}_{partner_arm}"
        st_f = _load_states(d_focus / "states.bin")
        st_p = _load_states(d_part / "states.bin")
        rep_f = json.loads((d_focus / "agent_report.json").read_text(encoding="utf-8"))
        rep_p = json.loads((d_part / "agent_report.json").read_text(encoding="utf-8"))
        phys_f = extract_anonymous_physics_v2(d_focus)
        phys_p = extract_anonymous_physics_v2(d_part)

        # Find Table-B recovery decision in focus_arm
        dec_f_rec = [
            d
            for d in rep_f.get("decisions", [])
            if d.get("point") in ("D3_recover_b", "D1_recover_b", "refusal")
        ]
        d3_f = next((d for d in dec_f_rec if d.get("point") == "D3_recover_b"), None)
        d1_f = next((d for d in dec_f_rec if d.get("point") == "D1_recover_b"), None)
        rec_tick = int(d3_f["tick"]) if d3_f else -1
        rec_k = phys_f.origin_k + 5 * rec_tick if rec_tick >= 0 else -1

        sc_f = score_r35a_episode_v2(
            phys_f,
            target_slot_xy=[0.425, 0.900],
            layout="parallel_two_station",
            report=rep_f,
            fork_tick=rec_tick if rec_tick >= 0 else None,
            branch=f"hist_{focus_arm}",
        )
        sc_p = score_r35a_episode_v2(
            phys_p,
            target_slot_xy=[0.425, 0.900],
            layout="parallel_two_station",
            report=rep_p,
            fork_tick=None,
            branch=f"hist_{partner_arm}",
        )

        # Exact physical state at rec_k in focus_arm
        idx_rec = phys_f.step_to_idx[rec_k]
        row_rec = st_f[idx_rec]
        base_x, base_y = float(row_rec[8]), float(row_rec[9])
        obj_x, obj_y, obj_z = float(row_rec[49]), float(row_rec[50]), float(row_rec[51])
        obj_spd = float(np.linalg.norm(row_rec[56:59]))
        pad_rec = int(round(row_rec[59]))
        sup_rec = int(round(row_rec[61]))
        feet_rec = int(round(row_rec[4]))
        true_dx = obj_x - base_x
        true_dy = obj_y - base_y
        # Base yaw from base quaternion (cols 11..14, MuJoCo wxyz!)
        qw, qx, qy, qz = row_rec[11:15]
        base_yaw = math.atan2(2.0 * (qw * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz))

        # Find exact first divergence step between B1 and H1 (cols 0..62)
        n_min = min(len(st_f), len(st_p))
        diff_mask = np.any(np.abs(st_f[:n_min, :63] - st_p[:n_min, :63]) > 0.0, axis=1)
        first_div_k = int(st_f[np.where(diff_mask)[0][0], 0]) if np.any(diff_mask) else -1
        first_div_tick = (
            (first_div_k - phys_f.origin_k) // 5 if first_div_k >= phys_f.origin_k else -1
        )

        # Find first differing decision between focus_arm and partner_arm
        decs_f = rep_f.get("decisions", [])
        decs_p = rep_p.get("decisions", [])
        first_dec_div_point = ""
        for df, dp in zip(decs_f, decs_p, strict=False):
            if (
                df.get("tick") != dp.get("tick")
                or df.get("point") != dp.get("point")
                or df.get("choice") != dp.get("choice")
            ):
                first_dec_div_point = f"{df.get('point')}:{df.get('choice')}@{df.get('tick')} vs {dp.get('point')}:{dp.get('choice')}@{dp.get('tick')}"
                break

        # Check partner Table-B decision
        p_d3 = next(
            (d for d in decs_p if d.get("point") in ("D3_recover_b", "refusal")),
            None,
        )
        same_state_pairable = bool(first_div_k >= rec_k and rec_k > 0)

        rows.append(
            {
                "case_key": ck,
                "audit_role": tag,
                "dev_only_not_confirmatory": True,
                "focus_arm": focus_arm,
                "partner_arm": partner_arm,
                "origin_step": phys_f.origin_k,
                "rec_tick": rec_tick,
                "rec_step": rec_k,
                "obs_t_rem_s": d3_f["t_rem_s"] if d3_f else "",
                "d3_t_need_s": d3_f["t_need"] if d3_f else "",
                "route_chosen": d1_f["choice"] if d1_f else "",
                "obs_dx_m": d1_f["dx_m"] if d1_f else "",
                "obs_dy_m": d1_f["dy_m"] if d1_f else "",
                "true_dx_m": round(true_dx, 5),
                "true_dy_m": round(true_dy, 5),
                "true_base_yaw_rad": round(base_yaw, 5),
                "true_obj_z_m": round(obj_z, 5),
                "true_obj_spd_ms": round(obj_spd, 5),
                "true_sup_mask": sup_rec,
                "true_pad_contacts": pad_rec,
                "true_feet_mask": feet_rec,
                "focus_at42": sc_f["at42"],
                "focus_claim_tick": sc_f["claim_tick"],
                "focus_verified_claim42": sc_f["verified_claim42"],
                "focus_late_claim": sc_f["late_claim"],
                "focus_close_cmd_k": sc_f["close_cmd_k"],
                "focus_first_dual_pad_k": sc_f["first_dual_pad_k"],
                "focus_lift_580_k": sc_f["lift_580_k"],
                "focus_reopen_cmd_k": sc_f["reopen_cmd_k"],
                "focus_pad_detach_k": sc_f["pad_detach_k"],
                "focus_first_qual_win_end_k": sc_f["first_qual_win_end_k"],
                "focus_first_qual_win_end_s": round(
                    (sc_f["first_qual_win_end_k"] - phys_f.origin_k) * 0.002, 3
                )
                if sc_f["first_qual_win_end_k"] is not None
                else "",
                "focus_retract_done_k": sc_f["retract_done_k"],
                "focus_retract_done_s": round((sc_f["retract_done_k"] - phys_f.origin_k) * 0.002, 3)
                if sc_f["retract_done_k"] is not None
                else "",
                "partner_origin_step": phys_p.origin_k,
                "partner_b_decision_point": p_d3.get("point", "") if p_d3 else "",
                "partner_b_decision_choice": p_d3.get("choice", "") if p_d3 else "",
                "partner_b_decision_tick": p_d3.get("tick", "") if p_d3 else "",
                "partner_b_t_rem_s": p_d3.get("t_rem_s", "") if p_d3 else "",
                "partner_at42": sc_p["at42"],
                "partner_claim_tick": sc_p["claim_tick"],
                "partner_verified_claim42": sc_p["verified_claim42"],
                "first_phys_div_step_vs_partner": first_div_k,
                "first_phys_div_tick_vs_partner": first_div_tick,
                "first_decision_div_vs_partner": first_dec_div_point,
                "same_state_pairable_at_rec_b": same_state_pairable,
            }
        )

        # Capture extra trace detail for F3 s5 B1 (priority explanation!)
        if ck == "D34_F3_far_misalign_A_gust_s5":
            deep_notes[ck] = {
                "B1_trace": rep_f.get("phase_trace", rep_f.get("trace", [])),
                "B1_decisions": decs_f,
                "H1_decisions": decs_p,
                "B1_sc_v2": {
                    k: sc_f[k]
                    for k in (
                        "origin_step",
                        "close_cmd_k",
                        "first_dual_pad_k",
                        "lift_580_k",
                        "reopen_cmd_k",
                        "pad_detach_k",
                        "first_qual_win_end_k",
                        "retract_done_k",
                        "whole_body_settled_k",
                        "at42",
                        "claim_tick",
                        "verified_claim42",
                        "late_claim",
                        "post4200_active_cmds",
                    )
                },
            }

    return rows, deep_notes


def main() -> None:
    print("=== Step 1: Re-export legacy G2 CSVs with explicit LF & verify 63e31653 parity ===")
    legacy_csv_info = _reexport_legacy_csvs_lf()
    for fn, d in legacy_csv_info.items():
        print(f"  {fn}: LF exact match to 63e31653 ({d['git_published_sha256'][:12]}...)")

    matrix = json.loads((R35A_DIR / "matrix.json").read_text(encoding="utf-8"))

    print("=== Step 2: Build A1.2 prefix_audit_v2.csv & hidden_state_audit.csv ===")
    prefix_rows, hidden_rows, coverage_doc = build_a1_2_prefix_and_hidden_audits(matrix)
    print(
        f"  prefix_audit_v2 rows={len(prefix_rows)} | "
        f"all canonical_bytes_equal={sum(r['canonical_bytes_equal'] for r in prefix_rows)}/{len(prefix_rows)}"
    )
    print(
        f"  hidden_state_audit rows={len(hidden_rows)} | "
        f"all exact_match={sum(r['exact_match'] for r in hidden_rows)}/{len(hidden_rows)}"
    )
    assert len(prefix_rows) == 82
    assert all(r["canonical_bytes_equal"] for r in prefix_rows)
    assert all(r["exact_match"] for r in hidden_rows)

    print("=== Step 3: Build A1.2 rescore_v2.csv, hold_audit_v2.csv, natural_vs_forced_v2.csv ===")
    rescore_rows, hold_rows, natural_rows, outcome_diffs = build_a1_2_rescore_hold_and_natural(
        matrix
    )
    print(f"  rescore_v2 rows={len(rescore_rows)} | outcome diffs vs G2={len(outcome_diffs)}")
    for d in outcome_diffs:
        print("   DIFF:", d)
    print(
        f"  hold_audit_v2 rows={len(hold_rows)} | "
        f"ticks q exact={sum(r['ticks_target_q_exact_zero'] is True for r in hold_rows)}/{len(hold_rows)} | "
        f"ticks dq exact={sum(r['ticks_target_dq_exact_zero'] is True for r in hold_rows)}/{len(hold_rows)}"
    )

    # Cross-check natural vs forced totals against GPT-Chat's decisions.csv
    nat_tot = round(sum(float(r["natural_minus_hold_m_rounded"]) for r in natural_rows), 4)
    base_tot = round(sum(float(r["base_minus_hold_m_rounded"]) for r in natural_rows), 4)
    nat_arm_tot = round(
        sum(
            float(r["natural_minus_hold_m_rounded"])
            for r in natural_rows
            if r["h1_if_released"] == "arm_only"
        ),
        4,
    )
    nat_base_tot = round(
        sum(
            float(r["natural_minus_hold_m_rounded"])
            for r in natural_rows
            if r["h1_if_released"] == "base_reposition"
        ),
        4,
    )
    print(
        f"  Natural vs HOLD total={nat_tot} m (ARM={nat_arm_tot}, BASE={nat_base_tot}) | "
        f"Forced BASE vs HOLD total={base_tot} m"
    )
    assert nat_tot == 2.7847 and base_tot == 4.3899
    assert nat_arm_tot == 0.0178 and nat_base_tot == 2.7669

    # Write staged + reports/r35a/ A1.2 artifacts
    staged_hashes: dict[str, str] = {}
    for fname, rows in [
        ("prefix_audit_v2.csv", prefix_rows),
        ("hidden_state_audit.csv", hidden_rows),
        ("rescore_v2.csv", rescore_rows),
        ("hold_audit_v2.csv", hold_rows),
        ("natural_vs_forced_v2.csv", natural_rows),
    ]:
        fnames = list(rows[0].keys())
        s_sha = _write_csv_lf(STAGING_DIR / fname, fnames, rows)
        p_sha = _write_csv_lf(REPORTS_DIR / fname, fnames, rows)
        assert s_sha == p_sha
        staged_hashes[fname] = p_sha

    cov_s_sha = _write_json_lf(STAGING_DIR / "hidden_state_coverage.json", coverage_doc)
    cov_p_sha = _write_json_lf(REPORTS_DIR / "hidden_state_coverage.json", coverage_doc)
    assert cov_s_sha == cov_p_sha
    staged_hashes["hidden_state_coverage.json"] = cov_p_sha

    print("=== Step 4: Build A1.3 lossless reports/r35a/g3_v2/ package ===")
    g3_hashes = build_a1_3_g3_v2(matrix)
    for k, v in g3_hashes.items():
        print(f"  {k}: {v[:12]}...")

    print("=== Step 5: Build A2 historical 5-event (+ F7 s0) read-only audit ===")
    a2_hist_rows, deep_notes = build_a2_historical_audit()
    a2_s_sha = _write_csv_lf(
        STAGING_DIR / "a2_historical_audit.csv", list(a2_hist_rows[0].keys()), a2_hist_rows
    )
    a2_p_sha = _write_csv_lf(
        REPORTS_DIR / "a2_historical_audit.csv", list(a2_hist_rows[0].keys()), a2_hist_rows
    )
    assert a2_s_sha == a2_p_sha
    print(f"  a2_historical_audit.csv: {len(a2_hist_rows)} rows ({a2_p_sha[:12]}...)")
    for r in a2_hist_rows:
        print(
            f"    {r['case_key']} ({r['focus_arm']}): rem={r['obs_t_rem_s']}s route={r['route_chosen']} "
            f"obs_dy={r['obs_dy_m']} true_dy={r['true_dy_m']} at42={r['focus_at42']} "
            f"claim={r['focus_claim_tick']} win_s={r['focus_first_qual_win_end_s']} "
            f"ret_s={r['focus_retract_done_s']} pairable={r['same_state_pairable_at_rec_b']} "
            f"div_tick={r['first_phys_div_tick_vs_partner']} ({r['first_decision_div_vs_partner']})"
        )

    # Save deep_notes to staging for writing A2_HISTORICAL_AUDIT.md cleanly
    _write_json_lf(STAGING_DIR / "a2_deep_notes.json", deep_notes)
    print("DONE build_a1_evidence.py!")


if __name__ == "__main__":
    main()
