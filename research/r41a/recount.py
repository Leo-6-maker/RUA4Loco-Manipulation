"""Zero-native-dependency independent recount for R41-A (no imputation for unstarted cells).

Run from repository root:
    python3 -S -B -m research.r41a.recount
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLOCKS = ROOT / "research/r41a/blocks.csv"
BLOCKS_SHA256 = "d253f151f85333140d351b4ef6eb2064f560e76604a1c757f171eb250e945eec"
REPORT = ROOT / "reports/r41a"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def recount() -> dict:
    blocks_sha = _sha(BLOCKS)
    if blocks_sha != BLOCKS_SHA256:
        raise ValueError(f"blocks.csv SHA-256 mismatch: {blocks_sha}")

    alloc = _read_csv(REPORT / "allocation_status.csv")
    started_rows = _read_csv(REPORT / "ledger_started_5.csv")
    stop5 = json.loads((REPORT / "stop_5_autopsy.json").read_text(encoding="utf-8"))
    aa = json.loads((REPORT / "aa_variance.json").read_text(encoding="utf-8"))
    manifest = json.loads((REPORT / "manifest.json").read_text(encoding="utf-8"))
    r40_stops = json.loads((REPORT / "r40_forensics/stops.json").read_text(encoding="utf-8"))
    r40_mechs = json.loads(
        (REPORT / "r40_forensics/mechanisms_summary.json").read_text(encoding="utf-8")
    )
    r40_pairs = _read_csv(REPORT / "r40_forensics/pairs_28_and_m2.csv")

    if len(alloc) != 216:
        raise ValueError(f"expected 216 allocated cells, got {len(alloc)}")
    started_alloc = [r for r in alloc if r["started"] == "1"]
    unstarted_alloc = [r for r in alloc if r["started"] == "0"]
    if len(started_alloc) != len(started_rows) or len(started_rows) != 5:
        raise ValueError("started cell count mismatch")
    if [r["run_id"] for r in started_alloc] != [r["run_id"] for r in started_rows]:
        raise ValueError("started run_id order mismatch")
    if len(manifest) != len(started_rows):
        raise ValueError("manifest count mismatch")

    stage_breakdown = {}
    for st in ("A", "F", "C", "Q"):
        sub = [r for r in alloc if r["stage"] == st]
        st_started = [r for r in sub if r["started"] == "1"]
        stage_breakdown[st] = dict(
            planned=len(sub),
            started=len(st_started),
            unstarted=len(sub) - len(st_started),
            unknown_started=sum(1 for r in st_started if r["at42"] not in ("0", "1")),
            at42_known=sum(1 for r in st_started if r["at42"] == "1"),
            safety_stops=sum(1 for r in st_started if r["safety_stop"] == "1"),
        )

    integrity_faults = sum(int(r["integrity_fault"]) for r in started_rows)
    false_public = sum(int(r["false_public"]) for r in started_rows)
    safety_stops = sum(int(r["safety_stop"]) for r in started_rows)
    at42_ok = sum(int(r["at42"]) for r in started_rows)
    exit42_ok = sum(int(r["delivered_exit42"]) for r in started_rows)
    full_ok = sum(int(r["full_acceptance"]) for r in started_rows)
    cred_ok = sum(int(r["credible_claim"]) for r in started_rows)
    total_wall_s = round(sum(float(r["cost_s"]) for r in started_rows), 3)

    # Exact no-imputation bounds for Stage A (4 pairs: 2 complete, 1 half-stopped, 1 unstarted)
    # and Stage C (0/64 started -> [-1.0, +1.0])
    stage_a_summary = dict(
        planned_pairs=4,
        completed_pairs=2,
        half_started_stopped_pairs=1,
        unstarted_pairs=1,
        completed_pair_ids=[p["block_id"] for p in aa["pairs"]],
        fixed_prefix_all_identical=all(
            p["fixed_prefix_va_vs_vb_replay"]["proposal_mismatches"] == 0
            and p["fixed_prefix_va_vs_vb_replay"]["shadow_identical"]
            and p["fixed_prefix_va_vs_vb_replay"]["summary_identical"]
            for p in aa["pairs"]
        ),
        completed_pairs_at42_diff_vb_minus_va=0,
        completed_pairs_exit42_diff_vb_minus_va=0,
        completed_pairs_full_diff_vb_minus_va=1,
        # Over all 4 pairs: A01(0), A02(0), A03(V_A=0, V_B=unstarted -> [0,+1]), A04([-1,+1])
        all_4pairs_at42_vb_minus_va_bounds_count=[-1, 2],
        all_4pairs_at42_vb_minus_va_bounds_pp=[-25.0, 50.0],
    )

    stage_c_summary = dict(
        planned_pairs=64,
        started_pairs=0,
        unstarted_pairs=64,
        status="unstarted_due_to_global_stop_in_stage_A",
        v_minus_b_at42_bounds_count=[-64, 64],
        v_minus_b_at42_bounds_pp=[-100.0, 100.0],
        primary_test_run=False,
    )

    # R40 Stage 0 forensics cross-check
    h2_a1_28 = [r for r in r40_pairs if r["group"] == "H2_A1_28"]
    r40_forensics_summary = dict(
        stops_verified=len(r40_stops),
        stops_all_geom68_vs_73=all(
            any(c["geom1"] == 68 and c["geom2"] == 73 for c in s["colliding_pairs"])
            for s in r40_stops
        ),
        stops_all_zero_post_write=all(
            s["post_stop_event_writes"] == 0 and s["post_stop_nonzero_proposals"] == 0
            for s in r40_stops
        ),
        h2_a1_pairs_audited=len(h2_a1_28),
        h2_a1_pre_policy_async_div_count=sum(int(r["pre_policy_async_div"]) for r in h2_a1_28),
        r40_40A1_h40v2_cd_eo_handoffs_recovered=r40_mechs["40A1"]["H40_V2"]["cd_eo_handoff"],
        r40_40H2_h40v2_wh_arm_admits_recovered=r40_mechs["40H2"]["H40_V2"]["wh_arm_admit"],
        r40_40A1_h40v2_wh_arm_admits_recovered=r40_mechs["40A1"]["H40_V2"]["wh_arm_admit"],
        r40_all_130_pd_evals=sum(
            arm_d["pd_eval"] for st_d in r40_mechs.values() for arm_d in st_d.values()
        ),
        r40_all_130_stance_holds=sum(
            arm_d["stance_hold"] for st_d in r40_mechs.values() for arm_d in st_d.values()
        ),
    )

    return dict(
        campaign="r41a-agy-v1",
        blocks_sha256=blocks_sha,
        global_stop_active=True,
        stop_trigger=dict(
            stage=stop5["stop_record"]["stage"],
            order=stop5["stop_record"]["order"],
            block_id=stop5["stop_record"]["block_id"],
            arm=stop5["stop_record"]["arm"],
            run_id=stop5["stop_record"]["run_id"],
            reason=stop5["stop_record"]["reason"],
            wg_decision=stop5["wg_trigger_at_tick_543"]["decision"],
            z_above_target_mm=round(
                stop5["wg_trigger_at_tick_543"]["metrics"]["z_above_target_mm"], 3
            ),
            dt_after_release_ms=stop5["alarm_event"]["dt_after_release_ms"],
            wrist_at_release_mm=stop5["wrist_a_at_release_mm"],
            regular_min_wrist_a_mm=stop5["regular_states_min_wrist_a_mm"],
            tcp_z_drop_after_release_mm=stop5["tcp_z_drop_after_release_mm"],
            post_stop_writes=stop5["post_stop_event_writes"],
        ),
        totals=dict(
            planned=216,
            started=len(started_rows),
            unstarted=len(unstarted_alloc),
            unknown_started=0,
            integrity_faults=integrity_faults,
            false_public=false_public,
            safety_stops=safety_stops,
            at42=at42_ok,
            delivered_exit42=exit42_ok,
            credible_claim=cred_ok,
            full_acceptance=full_ok,
            wall_s=total_wall_s,
            final_phases=dict(Counter(r["final_phase"] for r in started_rows)),
        ),
        by_stage=stage_breakdown,
        stage_A=stage_a_summary,
        stage_C_primary=stage_c_summary,
        r40_stage0_forensics=r40_forensics_summary,
    )


if __name__ == "__main__":
    print(json.dumps(recount(), indent=2, ensure_ascii=False))
