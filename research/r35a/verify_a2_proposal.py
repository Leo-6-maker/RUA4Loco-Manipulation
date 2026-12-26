"""Zero-Dependency Offline Verifier for SYS0-R35-A2 Pre-Registration Proposal.

Runnable directly from repository root with pure Python standard library:
    python3 -I -B research/r35a/verify_a2_proposal.py

Verifies:
  1. a2_lock_manifest.json raw-byte SHA-256 across all locked A2 proposal files.
  2. Strict pre-registration constraints per docs/plans/R35A_FOLLOWUP.md §A2:
     - Exactly 36 candidates (<= 36 cap), unique IDs, deterministic ranks 1..36.
     - Parallel Two-Station Oracle ONLY, fixed 4200 ticks, native testbed34 disturbance DSL only.
     - Valid plant35a seeds (phase in 0..3, |shift| <= 40), disjoint from DEV (3, -10),
       zero exact scenario duplication against the 15 G2 matrix states.
     - All cube initial positions & Table-B slot targets strictly inside table_a / table_b bounds.
     - 6 target strata (3 time bins x 2 reachability domains), max 12 states, max 42 counterfactual
       branches (6*4 + 6*3), zero ARM branches on out_of_domain strata, dual-side H1 coverage
       (both permit_ARM and refuse_HOLD), and explicit pre-decision stopping / shortfall rules.
     - status explicitly locked awaiting GPT-Chat review (physics_executed = False).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]
ALLOWED_DIST_PREFIXES = ("CUBE_INIT ", "CUBE_INIT_QUAT ", "ON_EVENT ")
ALLOWED_TRIGGERS = {"walk_start", "carry_walk_start", "walk_stop_b", "release_b"}
TABLE_A_BOUNDS = (0.37, 0.77, -0.38, 0.24)
TABLE_B_BOUNDS = (0.37, 0.77, 0.66, 1.28)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def verify_a2_proposal(
    *, repo_root: Path = DEFAULT_REPO_ROOT, quiet: bool = False
) -> dict[str, Any]:
    r35a_dir = repo_root / "research/r35a"
    lock = json.loads((r35a_dir / "a2_lock_manifest.json").read_text(encoding="utf-8"))
    assert lock["physics_executed"] is False
    for rel, expected in lock["locked_files_sha256"].items():
        raw = (repo_root / rel).read_bytes()
        assert b"\r" not in raw, f"CR byte found in locked A2 file: {rel}"
        actual = hashlib.sha256(raw).hexdigest()
        assert actual == expected, f"A2 lock SHA-256 mismatch on {rel}: {actual} != {expected}"

    cand_doc = json.loads((r35a_dir / "a2_candidates.json").read_text(encoding="utf-8"))
    assert cand_doc["physics_executed"] is False
    assert cand_doc["stratum_scope"]["layout"] == "parallel_two_station"
    assert cand_doc["stratum_scope"]["obs_mode"] == "oracle"
    assert cand_doc["stratum_scope"]["deadline_ticks"] == 4200
    assert (
        cand_doc["stratum_scope"]["tick_4200_freeze_rule"]
        == "block_active_task_commands_at_tick_ge_4200"
    )

    # Verify target strata & budget caps
    strata = cand_doc["target_strata"]
    assert len(strata) == 6
    total_quota = sum(s["quota"] for s in strata)
    total_branches = sum(s["max_branches"] for s in strata)
    assert total_quota == 12
    assert total_branches == 42
    in_strata = [s for s in strata if s["domain"] == "in_domain"]
    out_strata = [s for s in strata if s["domain"] == "out_of_domain"]
    assert len(in_strata) == 3 and len(out_strata) == 3
    for s in in_strata:
        assert s["branches"] == ["orig_H1", "HOLD", "ARM", "BASE"]
        assert s["max_branches"] == s["quota"] * 4 == 8
        assert s["h1_natural_action"] == "permit_ARM"
    for s in out_strata:
        assert "ARM" not in s["branches"], (
            f"Out-of-domain stratum {s['cell_id']} must NOT include ARM!"
        )
        assert s["branches"] == ["orig_H1", "HOLD", "BASE"]
        assert s["max_branches"] == s["quota"] * 3 == 6
        assert s["h1_natural_action"] == "refuse_HOLD"

    # Verify stopping & anti-peeking rules
    rules = cand_doc["admission_and_stopping_rules"]
    assert rules["pre_decision_only"] is True
    assert rules["outcome_peeking_forbidden"] is True
    assert rules["forbid_arm_on_out_of_domain"] is True
    assert rules["eligibility_checks_at_fork"]["t_rem_s_min"] == 10.8
    assert rules["eligibility_checks_at_fork"]["t_rem_s_max_exclusive"] == 15.5
    assert rules["eligibility_checks_at_fork"]["arm_abs_dy_b_max_m"] == 0.165

    # Verify all 36 candidates
    cands = cand_doc["candidates"]
    assert 1 <= len(cands) <= 36 and len(cands) == 36
    assert [c["rank"] for c in cands] == list(range(1, 37))
    ids = [c["candidate_id"] for c in cands]
    assert len(ids) == len(set(ids)) == 36

    # Check non-overlap against G2 15 states
    g2_matrix = json.loads((r35a_dir / "matrix.json").read_text(encoding="utf-8"))
    g2_sigs = {
        (
            st["phase"],
            st["shift"],
            tuple(st["disturbances"]),
            json.dumps(st["public_task"], sort_keys=True),
        )
        for st in g2_matrix["states"]
    }

    per_cell_counts: dict[str, int] = {}
    seen_sigs: set[tuple[Any, ...]] = set()
    for c in cands:
        assert c["layout"] == "parallel_two_station"
        assert c["obs_mode"] == "oracle"
        assert c["duration_ticks"] == 4200
        phase, shift = int(c["phase"]), int(c["shift"])
        assert 0 <= phase < 4 and abs(shift) <= 40
        assert (phase, shift) != (3, -10), f"DEV seed (3,-10) forbidden on {c['candidate_id']}"

        pt = c["public_task"]
        for key in ("slot_b_xy", "slot_shift_xy"):
            if key in pt:
                sx, sy = float(pt[key][0]), float(pt[key][1])
                assert TABLE_B_BOUNDS[0] <= sx <= TABLE_B_BOUNDS[1], (
                    f"{c['candidate_id']} {key} x OOB"
                )
                assert TABLE_B_BOUNDS[2] <= sy <= TABLE_B_BOUNDS[3], (
                    f"{c['candidate_id']} {key} y OOB"
                )

        dists = c["disturbances"]
        assert len(dists) >= 2
        has_release_b = False
        for line in dists:
            assert line.startswith(ALLOWED_DIST_PREFIXES), f"Invalid DSL line: {line}"
            toks = line.split()
            if toks[0] == "CUBE_INIT":
                cx, cy = float(toks[1]), float(toks[2])
                assert TABLE_A_BOUNDS[0] <= cx <= TABLE_A_BOUNDS[1]
                assert TABLE_A_BOUNDS[2] <= cy <= TABLE_A_BOUNDS[3]
            elif toks[0] == "ON_EVENT":
                assert toks[1] in ALLOWED_TRIGGERS, f"Unknown ON_EVENT trigger: {toks[1]}"
                if toks[1] == "release_b":
                    has_release_b = True
        assert has_release_b, f"Candidate {c['candidate_id']} missing Table-B release_b disturbance"

        sig = (phase, shift, tuple(dists), json.dumps(pt, sort_keys=True))
        assert sig not in g2_sigs, f"Candidate {c['candidate_id']} duplicates a G2 state"
        assert sig not in seen_sigs, f"Duplicate candidate specification: {c['candidate_id']}"
        seen_sigs.add(sig)
        per_cell_counts[c["design_target_cell"]] = (
            per_cell_counts.get(c["design_target_cell"], 0) + 1
        )

    assert per_cell_counts == {
        "T1_in": 6,
        "T1_out": 6,
        "T2_in": 6,
        "T2_out": 6,
        "T3_in": 6,
        "T3_out": 6,
    }
    if not quiet:
        print(
            "A2 pre-registration proposal verified: "
            f"{len(lock['locked_files_sha256'])} locked files OK, 36 unique Parallel Oracle candidates "
            "(6 per cell x 6 strata), <=12 states / <=42 branches, 0 ARM on out_of_domain, "
            "dual-side H1 permit+refuse fork coverage, physics_executed=False (awaiting GPT-Chat review)."
        )
    return {"locked_files": len(lock["locked_files_sha256"]), "candidates": 36, "max_branches": 42}


def main() -> int:
    try:
        verify_a2_proposal()
    except Exception as exc:
        print(f"A2 proposal verification FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
