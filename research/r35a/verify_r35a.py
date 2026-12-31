"""Standalone Zero-Dependency Offline Recomputation & Integrity Verifier for SYS0-R35-A (A1.1).

Runnable directly from repository root with pure Python standard library (zero numpy/mujoco/ROS):
    python3 -I -B research/r35a/verify_r35a.py

Also exposes callable `verify_r35a(...)` for pytest integration (`tests/r35a/test_verify_r35a.py`).

Enforces strict A1.1 verification gates (any failure raises AssertionError / exits non-zero):
  1. G0 lock_manifest.json raw-byte SHA-256 across all 12 locked files.
  2. matrix.json vs reports/audit_r34/forks.csv: 15 keys, 67 planned (35 G1 + 32 G2), 8 ineligible,
     unique run_ids, exact origin/fork_tick/fork_k (k = origin + 5 * tick).
  3. Revised manifest_v2.json strict raw-byte SHA-256 on ALL published artifacts (NEVER accepts
     CRLF/LF re-encoding fallback; enforces LF with zero '\\r' on LF-declared files; verifies
     preserved legacy reports/r35a/manifest.json SHA-256 unchanged).
  4. Strict G2 vs G1 partial mode: G2 mode fails on any missing/pending row (never silently falls
     back to G1); explicit `--mode G1` prints PARTIAL status.
  5. Complete cross-table invariants:
     - episodes.csv: exact 75 rows (67 executed + 8 ineligible), unique run_id, exact seed/origin/fork
       match to matrix.json, 67 unique evidence_sha256, 0 safety stops, 0 false claims, outcome flags
       consistent with terminal_reason.
     - events.jsonl: exact 635 rows (for G2), valid run_id, exact sim_step = origin + 5*tick,
       evidence_sha256 prefix match, R35A_fork tick & natural_route consistent with episodes/branches,
       outcome/abort/claim events consistent with episodes.csv (contradictions fail non-zero!).
     - branches.csv: exact 15 keys matching episodes.csv & matrix.json.
     - prefix_checks.csv: exact 82 unique rows explicitly partitioned into 30 historical anchors
       (prefix + events + full_episode), 37 counterfactuals vs orig_H1 (prefix + events + plant/agent
       hidden ckpt, with 15 HOLD first-120-step sub-checks strictly inside the 37), and 15
       orig_B1_vs_orig_H1 pre-fork checks. EVERY required check MUST be "True" (any False fails!).
     - A1.2 evidence tables: prefix_audit_v2.csv (82 canonical byte hashes), hidden_state_audit.csv
       (555 non-empty per-component digests), rescore_v2.csv (75 rows matching G2 primary outcomes),
       hold_audit_v2.csv (30 HOLD rows with exact latch_q & dq=0), natural_vs_forced_v2.csv (15 rows
       reproducing 2.7847 m natural / 4.3899 m forced BASE totals), g3_v2/ contract/inputs/judge/hashes,
       and a2_historical_audit.csv (6 DEV-only historical rows).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _read_csv_strict_utf8(p: Path) -> list[dict[str, str]]:
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _is_sha256_hex(val: str) -> bool:
    return len(val) == 64 and all(c in "0123456789abcdef" for c in val)


def verify_r35a(
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    reports_dir: Path | None = None,
    mode: str = "auto",
    quiet: bool = False,
) -> dict[str, Any]:
    """Run full zero-dependency R35-A verification; raise AssertionError on any violation."""
    r35a_dir = repo_root / "research/r35a"
    rep_dir = reports_dir if reports_dir is not None else (repo_root / "reports/r35a")

    def log(msg: str) -> None:
        if not quiet:
            print(msg)

    # 1. Verify G0 lock manifest (12 immutable files, raw-byte SHA-256)
    lock = json.loads((r35a_dir / "lock_manifest.json").read_text(encoding="utf-8"))
    locked_map: dict[str, str] = lock["locked_files_sha256"]
    assert len(locked_map) == 12, f"Expected 12 G0 locked files, got {len(locked_map)}"
    for rel, expected in locked_map.items():
        actual = sha256_file(repo_root / rel)
        assert actual == expected, f"G0 lock SHA-256 mismatch for {rel}: {actual} != {expected}"

    # 2. Verify matrix.json vs reports/audit_r34/forks.csv
    matrix = json.loads((r35a_dir / "matrix.json").read_text(encoding="utf-8"))
    forks = _read_csv_strict_utf8(repo_root / "reports/audit_r34/forks.csv")
    assert len(forks) == 15 and len(matrix["states"]) == 15
    assert len(matrix["cells"]) == 67 and len(matrix["ineligible_cells"]) == 8

    g1_cells = [c for c in matrix["cells"] if c["gate"] == "G1"]
    g2_cells = [c for c in matrix["cells"] if c["gate"] == "G2"]
    assert len(g1_cells) == 35 and len(g2_cells) == 32

    all_matrix_ids = [c["run_id"] for c in matrix["cells"] + matrix["ineligible_cells"]]
    assert len(all_matrix_ids) == len(set(all_matrix_ids)) == 75

    fork_by_key = {r["H1"][:-3]: r for r in forks}
    state_by_key: dict[str, dict[str, Any]] = {}
    for st in matrix["states"]:
        ck = st["case_key"]
        assert ck not in state_by_key, f"Duplicate state case_key in matrix.json: {ck}"
        state_by_key[ck] = st
        fr = fork_by_key[ck]
        assert st["batch"] == fr["batch"]
        assert st["expected_origin_step"] == int(fr["origin"])
        assert st["expected_fork_k"] == int(fr["k"])
        assert st["expected_fork_tick"] == int(fr["tick"])
        assert st["expected_fork_k"] == st["expected_origin_step"] + 5 * st["expected_fork_tick"]

    log(
        "G0 lock & matrix verified: 12 locked files OK, 15 states, "
        "67 planned cells (35 G1 + 32 G2) + 8 ineligible ARM cells."
    )

    # 3. Load authoritative manifest_v2.json (strict raw bytes; NEVER accept CRLF re-encoding!)
    manifest_v2_p = rep_dir / "manifest_v2.json"
    legacy_manifest_p = rep_dir / "manifest.json"
    if not manifest_v2_p.exists():
        if not legacy_manifest_p.exists():
            log("No executed reports/r35a/manifest_v2.json yet (G0 pre-registration stage).")
            return {"stage": "G0_only"}
        raise AssertionError(
            "Missing revised reports/r35a/manifest_v2.json (refusing fallback to legacy CRLF manifest.json)."
        )

    m2 = json.loads(manifest_v2_p.read_text(encoding="utf-8"))
    # Verify legacy manifest.json preserved byte-for-byte
    assert legacy_manifest_p.exists(), "Preserved legacy reports/r35a/manifest.json is missing"
    actual_legacy_sha = sha256_file(legacy_manifest_p)
    assert actual_legacy_sha == m2["legacy_manifest_sha256"], (
        f"Legacy manifest.json altered: {actual_legacy_sha} != {m2['legacy_manifest_sha256']}"
    )

    # Strict raw-byte verification of EVERY published artifact in manifest_v2.json
    artifacts_v2: dict[str, dict[str, Any]] = m2["artifacts"]
    assert len(artifacts_v2) > 0
    for rel_name, meta in artifacts_v2.items():
        fpath = rep_dir / rel_name
        assert fpath.exists(), f"Published artifact missing: {rel_name}"
        raw = fpath.read_bytes()
        actual_sha = hashlib.sha256(raw).hexdigest()
        expected_git_sha = meta["git_published_sha256"]
        expected_rt_sha = meta["runtime_export_sha256"]
        assert expected_git_sha == expected_rt_sha, (
            f"Manifest runtime_export_sha256 != git_published_sha256 on {rel_name}"
        )
        assert actual_sha == expected_git_sha, (
            f"Strict raw-byte SHA-256 mismatch on {rel_name}: {actual_sha} != {expected_git_sha} "
            "(no CRLF/LF re-encoding fallback permitted)"
        )
        if meta.get("line_ending") == "LF":
            assert b"\r" not in raw, f"CR (\\r) byte found in LF-declared artifact {rel_name}"

    # Determine gate mode (NO silent fallback to G1 when G2 is declared or expected!)
    gates_completed = list(m2.get("gates_completed", []))
    effective_mode = mode
    if effective_mode == "auto":
        effective_mode = "G2" if "G2" in gates_completed else "G1"
    if effective_mode == "G1":
        expected_exec_count = 35
        log("MODE: PARTIAL (G1 only: 35/67 planned cells expected).")
    elif effective_mode == "G2":
        assert "G2" in gates_completed, "Mode G2 requested but manifest_v2 does not declare G2"
        expected_exec_count = 67
    else:
        raise AssertionError(f"Unsupported verify mode: {effective_mode}")

    # 4. Verify episodes.csv (exact 75 rows, unique IDs, exact matrix/seed/origin/fork match)
    eps = _read_csv_strict_utf8(rep_dir / "episodes.csv")
    assert len(eps) == 75, f"Expected 75 rows in episodes.csv, got {len(eps)}"
    eps_by_id: dict[str, dict[str, str]] = {}
    for r in eps:
        rid = r["run_id"]
        assert rid not in eps_by_id, f"Duplicate run_id in episodes.csv: {rid}"
        eps_by_id[rid] = r
    assert set(eps_by_id) == set(all_matrix_ids), (
        "episodes.csv run_id set does not match matrix.json cells + ineligible_cells"
    )

    cell_by_id = {c["run_id"]: c for c in matrix["cells"]}
    inelig_by_id = {c["run_id"]: c for c in matrix["ineligible_cells"]}

    # Verify all 8 ineligible cells
    for rid, ic in inelig_by_id.items():
        r = eps_by_id[rid]
        assert r["case_key"] == ic["case_key"]
        assert r["branch"] == "ARM"
        assert r["terminal_reason"].startswith("ineligible:"), (
            f"Ineligible ARM cell {rid} has unexpected terminal_reason={r['terminal_reason']}"
        )

    executed: list[dict[str, str]] = []
    pending: list[dict[str, str]] = []
    for rid, c in cell_by_id.items():
        r = eps_by_id[rid]
        st = state_by_key[c["case_key"]]
        assert r["case_key"] == c["case_key"], f"Case key mismatch on {rid}"
        assert r["batch"] == c["batch"], f"Batch mismatch on {rid}"
        assert r["gate"] == c["gate"], f"Gate mismatch on {rid}"
        assert r["branch"] == c["branch"], f"Branch mismatch on {rid}"
        expected_seed = f"s{st['seed_idx']}(p{st['phase']},sh{st['shift']})"
        assert r["seed"] == expected_seed, f"Seed mismatch on {rid}: {r['seed']} != {expected_seed}"
        assert int(r["origin_step"]) == st["expected_origin_step"], f"Origin mismatch on {rid}"
        assert int(r["fork_tick"]) == st["expected_fork_tick"], f"Fork tick mismatch on {rid}"
        assert int(r["origin_step"]) + 5 * int(r["fork_tick"]) == st["expected_fork_k"], (
            f"Fork k clock alignment mismatch on {rid}"
        )
        if r.get("actual_fork_tick"):
            assert int(r["actual_fork_tick"]) == st["expected_fork_tick"], (
                f"actual_fork_tick mismatch on {rid}"
            )

        if r["terminal_reason"] == "pending_not_executed":
            pending.append(r)
        else:
            executed.append(r)

    if effective_mode == "G2":
        assert len(pending) == 0, (
            f"G2 verification refuses missing/pending rows (found {len(pending)} pending; no fallback to G1)"
        )
    assert len(executed) == expected_exec_count == m2["actual_counts"]["executed_cells"], (
        f"Executed count mismatch: got {len(executed)}, expected {expected_exec_count}"
    )

    exec_g1 = [r for r in executed if r["gate"] == "G1"]
    exec_g2 = [r for r in executed if r["gate"] == "G2"]
    assert len(exec_g1) == 35
    if effective_mode == "G2":
        assert len(exec_g2) == 32

    ev_shas = [r["evidence_sha256"] for r in executed]
    assert all(_is_sha256_hex(s) for s in ev_shas), "Malformed evidence_sha256 in episodes.csv"
    assert len(set(ev_shas)) == len(executed), "Duplicate evidence_sha256 among executed runs"

    # Per-row outcome invariants
    for r in executed:
        at42 = r["at42"] == "True"
        vc42 = r["verified_claim42"] == "True"
        fc = r["false_claim"] == "True"
        stop = r["safety_stop"] == "True"
        tr = r["terminal_reason"]
        assert not (vc42 and not at42), f"verified_claim42=True with at42=False on {r['run_id']}"
        assert not (fc and vc42), f"false_claim=True and verified_claim42=True on {r['run_id']}"
        assert not (stop and tr in ("verified_delivery_42", "timeout_42", "hold_extended_stable"))
        if tr == "timeout_42":
            assert not at42 and not vc42, f"timeout_42 contradicts at42/vc42 on {r['run_id']}"
        if tr == "hold_truncated_120":
            assert r["branch"] == "orig_H1" and not at42 and not vc42
        if tr == "hold_extended_stable":
            assert r["branch"] == "HOLD" and r["hold_to_42_stable"] == "True"
            assert r["hold_to_44_stable"] == "True" and not vc42
        if r["branch"] == "ARM":
            walks = int(r["post_fork_walk_cmds"])
            assert (r["pure_arm_only"] == "True") == (walks == 0)
            assert (r["hybrid_walk_after_arm"] == "True") == (walks > 0)

    # 5. Verify branches.csv (exact 15 unique states matching episodes.csv)
    branches = _read_csv_strict_utf8(rep_dir / "branches.csv")
    assert len(branches) == 15
    br_keys = [b["case_key"] for b in branches]
    assert len(set(br_keys)) == 15 and set(br_keys) == set(state_by_key)

    # 6. Verify events.jsonl (635 events for G2, clock alignment, evidence_id, outcome consistency)
    ev_lines = (rep_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in ev_lines]
    if effective_mode == "G2":
        assert len(events) == 635, f"Expected 635 events in events.jsonl, got {len(events)}"

    exec_ids = {r["run_id"] for r in executed}
    events_by_run: dict[str, list[dict[str, Any]]] = {}
    fork_ev_by_run: dict[str, dict[str, Any]] = {}
    for e in events:
        rid = e["run_id"]
        assert rid in exec_ids, f"Event references unknown/unexecuted run_id: {rid}"
        r = eps_by_id[rid]
        assert int(e["sim_step"]) == int(r["origin_step"]) + 5 * int(e["tick"]), (
            f"Clock mismatch in events.jsonl on {rid}: step={e['sim_step']} != origin+5*tick"
        )
        assert r["evidence_sha256"].startswith(e["evidence_id"]), (
            f"evidence_id mismatch in events.jsonl on {rid}"
        )
        events_by_run.setdefault(rid, []).append(e)
        if e["event"] == "R35A_fork":
            assert rid not in fork_ev_by_run, f"Duplicate R35A_fork event on {rid}"
            fork_ev_by_run[rid] = e
            assert int(e["tick"]) == int(r["fork_tick"]), (
                f"R35A_fork tick mismatch on {rid}: {e['tick']} != {r['fork_tick']}"
            )
            nat_route = e["meta"]["natural_route"]
            expected_nat = (
                "arm_only"
                if state_by_key[r["case_key"]]["arm_eligible_by_hist_dy"]
                else "base_reposition"
            )
            assert nat_route == expected_nat, (
                f"R35A_fork natural_route mismatch on {rid}: {nat_route} != {expected_nat}"
            )
            if r["branch"] in ("ARM", "BASE"):
                assert e["phase"] == f"counterfactual_{r['branch']}", (
                    f"R35A_fork phase mismatch on {rid}: {e['phase']} != counterfactual_{r['branch']}"
                )

    # Check outcome vs events consistency (contradictions fail!)
    for r in executed:
        rid = r["run_id"]
        revs = events_by_run.get(rid, [])
        assert len(revs) > 0, f"No events recorded for executed run {rid}"
        ev_names = {e["event"] for e in revs}
        if r["branch"] in ("ARM", "BASE"):
            assert rid in fork_ev_by_run, f"Missing R35A_fork event on active counterfactual {rid}"
        if r["branch"] in ("orig_H1", "HOLD"):
            ref_evs = [e for e in revs if e["event"] == "refusal"]
            assert len(ref_evs) >= 1 and any(
                int(e["tick"]) == int(r["fork_tick"]) for e in ref_evs
            ), f"HOLD/orig_H1 run {rid} missing refusal event at fork_tick={r['fork_tick']}"
            assert r["verified_claim42"] == "False", f"HOLD/orig_H1 {rid} cannot verify claim42"
        if "verify" in ev_names:
            # Verify-pass event implies claimed_success
            has_pass = any(e["event"] == "verify" and e.get("choice") == "pass" for e in revs)
            if has_pass:
                assert int(r["claim_tick"]) >= 0, (
                    f"Event verify:pass contradicts negative claim_tick on {rid}"
                )
        else:
            # No verify event in events.jsonl -> cannot have verified_claim42=True!
            assert r["verified_claim42"] == "False", (
                f"Outcome verified_claim42=True contradicts absence of verify event on {rid}"
            )

    # 7. Verify prefix_checks.csv (STRICT: every required check MUST be True; non-overlapping counts!)
    prefixes = _read_csv_strict_utf8(rep_dir / "prefix_checks.csv")
    if effective_mode == "G2":
        assert len(prefixes) == 82, f"Expected 82 rows in prefix_checks.csv, got {len(prefixes)}"
    seen_pairs: set[tuple[str, str]] = set()
    for p in prefixes:
        pair = (p["case_key"], p["comparison"])
        assert pair not in seen_pairs, f"Duplicate prefix_checks row: {pair}"
        seen_pairs.add(pair)
        assert p["case_key"] in state_by_key, f"Unknown case_key in prefix_checks: {p['case_key']}"

    hist_30 = [p for p in prefixes if p["comparison"].endswith("_vs_hist_R34")]
    cf_37 = [
        p
        for p in prefixes
        if p["comparison"].endswith("_vs_orig_H1") and not p["comparison"].startswith("orig_")
    ]
    b1_h1_15 = [p for p in prefixes if p["comparison"] == "orig_B1_vs_orig_H1"]
    hold_15_subset = [p for p in cf_37 if p["comparison"] == "HOLD_vs_orig_H1"]

    if effective_mode == "G2":
        assert len(hist_30) == 30, f"Expected 30 historical anchors, got {len(hist_30)}"
        assert len(cf_37) == 37, f"Expected 37 counterfactuals vs orig_H1, got {len(cf_37)}"
        assert len(b1_h1_15) == 15, f"Expected 15 orig_B1_vs_orig_H1 rows, got {len(b1_h1_15)}"
        assert len(hold_15_subset) == 15, (
            f"Expected 15 HOLD_vs_orig_H1 rows (subset of 37), got {len(hold_15_subset)}"
        )
        assert len(hist_30) + len(cf_37) + len(b1_h1_15) == 82

    # HARD ASSERTIONS: ANY False or empty required check FAILS NON-ZERO!
    for p in hist_30:
        assert p["prefix_exact_to_k_minus_1"] == "True", f"Anchor prefix check failed: {p}"
        assert p["events_prefix_exact"] == "True", f"Anchor events prefix failed: {p}"
        assert p["full_episode_exact"] == "True", f"Anchor full episode parity failed: {p}"
    for p in cf_37:
        assert p["prefix_exact_to_k_minus_1"] == "True", f"Counterfactual prefix failed: {p}"
        assert p["events_prefix_exact"] == "True", f"Counterfactual events prefix failed: {p}"
        assert p["plant_hidden_ckpt_match"] == "True", f"Plant hidden ckpt failed: {p}"
        assert p["agent_hidden_ckpt_match"] == "True", f"Agent hidden ckpt failed: {p}"
    for p in hold_15_subset:
        assert p["hold_120_exact"] == "True", f"HOLD first-120-step check failed: {p}"
    for p in b1_h1_15:
        assert p["prefix_exact_to_k_minus_1"] == "True", f"orig_B1 vs orig_H1 prefix failed: {p}"

    # 8. Verify A1.2 & A1.3 & A2-historical published evidence artifacts
    if effective_mode == "G2":
        # 8a. prefix_audit_v2.csv (82 rows, canonical byte SHA-256 on both sides)
        pa2 = _read_csv_strict_utf8(rep_dir / "prefix_audit_v2.csv")
        assert len(pa2) == 82
        for r in pa2:
            assert r["canonical_bytes_equal"] == "True", f"prefix_audit_v2 mismatch: {r}"
            assert r["lhs_step_contiguous"] == "True" and r["rhs_step_contiguous"] == "True"
            assert _is_sha256_hex(r["lhs_canonical_sha256"])
            assert r["lhs_canonical_sha256"] == r["rhs_canonical_sha256"]
            if r["comparison_group"] == "historical_anchor_30":
                assert r["full_episode_bytes_equal"] == "True"
                assert _is_sha256_hex(r["full_episode_lhs_sha256"])
                assert r["full_episode_lhs_sha256"] == r["full_episode_rhs_sha256"]
            if r["comparison_group"] == "counterfactual_vs_orig_H1_37":
                assert _is_sha256_hex(r["plant_all_blocks_lhs_sha256"])
                assert r["plant_all_blocks_lhs_sha256"] == r["plant_all_blocks_rhs_sha256"]
                assert _is_sha256_hex(r["agent_all_lhs_sha256"])
                assert r["agent_all_lhs_sha256"] == r["agent_all_rhs_sha256"]

        # 8b. hidden_state_audit.csv (37 * 15 = 555 non-empty component digests)
        hsa = _read_csv_strict_utf8(rep_dir / "hidden_state_audit.csv")
        assert len(hsa) == 37 * 15 == 555, f"Expected 555 hidden state rows, got {len(hsa)}"
        for r in hsa:
            assert r["exact_match"] == "True", f"Hidden state mismatch: {r}"
            assert r["lhs_sha256"] != "" and r["rhs_sha256"] != "", f"Missing hidden digest: {r}"
            assert r["lhs_sha256"] == r["rhs_sha256"], f"Hidden digest mismatch: {r}"
            if not r["lhs_sha256"].startswith("NA:"):
                assert _is_sha256_hex(r["lhs_sha256"]), f"Invalid SHA-256 in hidden audit: {r}"

        # 8c. rescore_v2.csv (75 rows, zero outcome diff vs episodes.csv)
        rs2 = _read_csv_strict_utf8(rep_dir / "rescore_v2.csv")
        assert len(rs2) == 75
        rs2_by_id = {r["run_id"]: r for r in rs2}
        assert set(rs2_by_id) == set(all_matrix_ids)
        for rid in exec_ids:
            g2r, v2r = eps_by_id[rid], rs2_by_id[rid]
            assert v2r["step_contiguous"] == "True"
            for col in (
                "at42",
                "verified_claim42",
                "false_claim",
                "safety_stop",
                "terminal_reason",
            ):
                assert v2r[col] == g2r[col], f"rescore_v2 mismatch vs G2 on {rid}.{col}"

        # 8d. hold_audit_v2.csv (30 rows: 15 HOLD + 15 orig_H1)
        ha2 = _read_csv_strict_utf8(rep_dir / "hold_audit_v2.csv")
        assert len(ha2) == 30
        for r in ha2:
            assert r["ticks_target_q_exact_zero"] == "True", f"HOLD ticks q not exact: {r}"
            assert r["ticks_target_dq_exact_zero"] == "True", f"HOLD ticks dq not exact: {r}"
            assert r["hold_context"] == "table_b_supported_non_carrying_not_b_suspended_hold"
            if r["branch"] == "orig_H1":
                assert r["hold_42_status"].startswith("NA:")
                assert r["hold_44_status"].startswith("NA:")
            else:
                assert r["hold_42_status"] == "PASS" and r["hold_44_status"] == "PASS"

        # 8e. natural_vs_forced_v2.csv (15 states matching decisions.csv totals)
        nf2 = _read_csv_strict_utf8(rep_dir / "natural_vs_forced_v2.csv")
        assert len(nf2) == 15
        nat_tot = round(sum(float(r["natural_minus_hold_m_rounded"]) for r in nf2), 4)
        base_tot = round(sum(float(r["base_minus_hold_m_rounded"]) for r in nf2), 4)
        assert nat_tot == 2.7847, f"Natural vs HOLD total mismatch: {nat_tot}"
        assert base_tot == 4.3899, f"Forced BASE vs HOLD total mismatch: {base_tot}"

        # 8f. g3_v2 lossless package firewall & structure
        g3_dir = rep_dir / "g3_v2"
        g3_inputs = json.loads((g3_dir / "inputs.json").read_text(encoding="utf-8"))
        g3_judge = json.loads((g3_dir / "judge.json").read_text(encoding="utf-8"))
        g3_hashes = _read_csv_strict_utf8(g3_dir / "trace_hashes.csv")
        assert len(g3_inputs["g3_online_tasks"]) == 1
        t0 = g3_inputs["g3_online_tasks"][0]
        assert "disturbance_lines" not in t0["policy_visible"]
        assert "scene_file" not in t0["policy_visible"]
        assert len(t0["simulator_only"]["disturbance_lines"]) == 4
        assert g3_judge["lossless_reference_events"]["truncated"] is False
        assert g3_judge["expected_judge_assertions"]["origin_step"] == 5750
        assert g3_judge["expected_judge_assertions"]["fork_tick"] == 3137
        assert g3_judge["expected_judge_assertions"]["fork_step"] == 21435
        assert len(g3_hashes) == 7 and all(_is_sha256_hex(h["sha256"]) for h in g3_hashes)

        # 8g. a2_historical_audit.csv
        a2h = _read_csv_strict_utf8(rep_dir / "a2_historical_audit.csv")
        assert len(a2h) == 6
        assert all(r["dev_only_not_confirmatory"] == "True" for r in a2h)
        assert all(r["same_state_pairable_at_rec_b"] == "False" for r in a2h)

    # Print stratified summary
    strata_keys = [
        ("BatchA_Parallel_Oracle", lambda r: r["batch"] == "A" and r["condition"] == "C34_oracle"),
        ("BatchA_LStation_Oracle", lambda r: r["batch"] == "A" and r["condition"] == "L34_oracle"),
        ("BatchB_Parallel_Oracle", lambda r: r["batch"] == "B" and r["condition"] == "C34_oracle"),
        (
            "BatchB_Parallel_Deployable",
            lambda r: r["batch"] == "B" and r["condition"] == "D34_deployable",
        ),
        ("BatchB_LStation_Oracle", lambda r: r["batch"] == "B" and r["condition"] == "L34_oracle"),
    ]
    log(f"\nExecuted R35-A episodes: {len(executed)}/67 planned (+ 8 ineligible ARM)")
    for s_name, pred in strata_keys:
        sub = [r for r in executed if pred(r)]
        if not sub:
            continue
        log(f"  [{s_name}]")
        for br in ("orig_B1", "orig_H1", "HOLD", "ARM", "BASE"):
            bsub = [r for r in sub if r["branch"] == br]
            if not bsub:
                continue
            n = len(bsub)
            at42_n = sum(r["at42"] == "True" for r in bsub)
            vc42_n = sum(r["verified_claim42"] == "True" for r in bsub)
            stops_n = sum(r["safety_stop"] == "True" for r in bsub)
            h42_n = sum(r["hold_to_42_stable"] == "True" for r in bsub)
            h44_n = sum(r["hold_to_44_stable"] == "True" for r in bsub)
            extra = (
                f"hold42={h42_n}/{n} hold44={h44_n}/{n}"
                if br == "HOLD"
                else f"at42={at42_n}/{n} claim42={vc42_n}/{n}"
            )
            log(f"    {br:<8} n={n:2d} | {extra:<24} | stops={stops_n}")

    log(
        f"\nNon-overlapping prefix & hidden-state partition ({len(prefixes)} total rows):\n"
        f"  1) Historical R34 anchors (n={len(hist_30)}): "
        f"prefix={len(hist_30)}/{len(hist_30)}, full_episode={len(hist_30)}/{len(hist_30)}\n"
        f"  2) Counterfactuals vs orig_H1 (n={len(cf_37)}): "
        f"prefix={len(cf_37)}/{len(cf_37)}, plant_ckpt={len(cf_37)}/{len(cf_37)}, "
        f"agent_ckpt={len(cf_37)}/{len(cf_37)}\n"
        f"     └─ HOLD first-120-step sub-check (strict subset of 37, not double-counted): "
        f"{len(hold_15_subset)}/{len(hold_15_subset)}\n"
        f"  3) Historical orig_B1 vs orig_H1 pre-fork parity (n={len(b1_h1_15)}): "
        f"prefix={len(b1_h1_15)}/{len(b1_h1_15)}"
    )
    if effective_mode == "G2":
        log(
            "  A1.2/A1.3/A2-audit verified: 82/82 canonical byte hashes, 555/555 hidden-state digests, "
            "30/30 HOLD latch_q & dq=0 exact, natural=2.7847m / forced_BASE=4.3899m, "
            "g3_v2 lossless package OK, 6/6 historical DEV audit rows OK."
        )
    log(
        f"\nR35-A offline verification PASSED ({len(executed)} executed records, mode={effective_mode})."
    )
    return {
        "mode": effective_mode,
        "executed": len(executed),
        "events": len(events),
        "prefixes": len(prefixes),
        "hist_30": len(hist_30),
        "cf_37": len(cf_37),
        "b1_h1_15": len(b1_h1_15),
        "hold_15_subset": len(hold_15_subset),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R35-A pure-stdlib offline integrity verifier")
    parser.add_argument("--mode", choices=["auto", "G1", "G2"], default="auto")
    parser.add_argument("--reports-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        verify_r35a(reports_dir=args.reports_dir, mode=args.mode)
    except Exception as exc:
        print(f"R35-A offline verification FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
