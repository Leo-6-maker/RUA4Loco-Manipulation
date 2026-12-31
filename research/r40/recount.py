"""Zero-native-dependency independent recount and statistical verification for R40.

Run from repository root:
    python3 -S -B -m research.r40.recount
"""

from __future__ import annotations

import csv
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r40"
LEDGERS = REPORT / "ledgers"
STAGES = ("40M1", "40H1", "40M2", "40H2", "40A1")
EXPECTED_COUNTS = {"40M1": 12, "40H1": 40, "40M2": 6, "40H2": 40, "40A1": 32}


def exact_mcnemar_two_sided(b: int, c: int) -> float | None:
    """Two-sided exact McNemar p-value from discordant pair counts (b, c)."""
    n = b + c
    if n == 0:
        return None
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def exact_sign_test_two_sided(pos: int, neg: int) -> float | None:
    return exact_mcnemar_two_sided(pos, neg)


def exact_fisher_two_sided(a: int, b: int, c: int, d: int) -> float:
    """Exact two-sided Fisher test for 2x2 table [[a, b], [c, d]]."""
    r1 = a + b
    r2 = c + d
    c1 = a + c
    n = r1 + r2

    def hypergeom(x: int) -> float:
        return (math.comb(r1, x) * math.comb(r2, c1 - x)) / math.comb(n, c1)

    p_obs = hypergeom(a)
    lo = max(0, c1 - r2)
    hi = min(r1, c1)
    return min(1.0, sum(hypergeom(x) for x in range(lo, hi + 1) if hypergeom(x) <= p_obs + 1e-12))


def stratified_paired_bootstrap_ci(
    pairs: list[tuple[str, int, int]],
    *,
    n_boot: int = 10000,
    seed: int = 40024,
) -> tuple[float, float]:
    """Stratified paired bootstrap 95% CI on percentage-point difference (cand - ctrl)."""
    by_stratum: dict[str, list[int]] = defaultdict(list)
    for stratum, cand, ctrl in pairs:
        by_stratum[stratum].append(cand - ctrl)
    rng = random.Random(seed)
    n_total = len(pairs)
    diffs: list[float] = []
    strata_lists = [by_stratum[k] for k in sorted(by_stratum)]
    for _ in range(n_boot):
        s = 0
        for arr in strata_lists:
            m = len(arr)
            for _ in range(m):
                s += arr[rng.randrange(m)]
        diffs.append(100.0 * s / n_total)
    diffs.sort()
    return round(diffs[int(0.025 * n_boot)], 2), round(diffs[int(0.975 * n_boot)], 2)


def load_stage(stage: str) -> list[dict[str, str]]:
    path = LEDGERS / f"{stage}.csv"
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != EXPECTED_COUNTS[stage]:
        raise ValueError(f"{stage}: expected {EXPECTED_COUNTS[stage]} rows, got {len(rows)}")
    return rows


def paired_contrast(rows: list[dict[str, str]], ctrl_arm: str, cand_arm: str) -> dict:
    by_block: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
    for r in rows:
        by_block[r["block_id"]][r["arm"]] = r
    matched = [
        (bid, arms[ctrl_arm], arms[cand_arm])
        for bid, arms in sorted(by_block.items())
        if ctrl_arm in arms and cand_arm in arms
    ]
    n = len(matched)
    metrics_out = {}
    for metric in ("at42", "delivered_exit42", "full_acceptance", "safety_stop", "false_public"):
        ctrl_sum = sum(int(rc[metric]) for _, rc, _ in matched)
        cand_sum = sum(int(rh[metric]) for _, _, rh in matched)
        rescues = [bid for bid, rc, rh in matched if int(rh[metric]) == 1 and int(rc[metric]) == 0]
        regs = [bid for bid, rc, rh in matched if int(rh[metric]) == 0 and int(rc[metric]) == 1]
        both1 = sum(1 for _, rc, rh in matched if int(rh[metric]) == 1 and int(rc[metric]) == 1)
        both0 = sum(1 for _, rc, rh in matched if int(rh[metric]) == 0 and int(rc[metric]) == 0)
        p_mc = exact_mcnemar_two_sided(len(rescues), len(regs))
        ci_lo, ci_hi = stratified_paired_bootstrap_ci(
            [
                ("SL" if rc["template"] == "SL" else "non_SL", int(rh[metric]), int(rc[metric]))
                for _, rc, rh in matched
            ]
        )
        metrics_out[metric] = dict(
            n_pairs=n,
            ctrl=ctrl_sum,
            cand=cand_sum,
            ctrl_pct=round(100.0 * ctrl_sum / n, 2),
            cand_pct=round(100.0 * cand_sum / n, 2),
            diff_count=cand_sum - ctrl_sum,
            diff_pp=round(100.0 * (cand_sum - ctrl_sum) / n, 2),
            both_1=both1,
            both_0=both0,
            cand_only=rescues,
            ctrl_only=regs,
            mcnemar_p=round(p_mc, 6) if p_mc is not None else None,
            bootstrap_95ci_pp=[ci_lo, ci_hi],
        )

    # Completion time (done_tick) across pairs where BOTH achieved at42=1 and DONE
    time_saved_s: list[float] = []
    for _, rc, rh in matched:
        if (
            rc["at42"] == "1"
            and rh["at42"] == "1"
            and int(rc["done_tick"]) > 0
            and int(rh["done_tick"]) > 0
        ):
            time_saved_s.append((int(rc["done_tick"]) - int(rh["done_tick"])) * 0.01)
    pos_t = sum(x > 0 for x in time_saved_s)
    neg_t = sum(x < 0 for x in time_saved_s)
    p_sign = exact_sign_test_two_sided(pos_t, neg_t)

    # Per-template & per-delay breakdown on at42
    by_template = {}
    for tmpl in ("F3", "SL", "F2", "F6", "F4", "F1"):
        sub = [(b, rc, rh) for b, rc, rh in matched if rc["template"] == tmpl]
        if sub:
            by_template[tmpl] = dict(
                n=len(sub),
                ctrl_at42=sum(int(rc["at42"]) for _, rc, _ in sub),
                cand_at42=sum(int(rh["at42"]) for _, _, rh in sub),
                ctrl_exit42=sum(int(rc["delivered_exit42"]) for _, rc, _ in sub),
                cand_exit42=sum(int(rh["delivered_exit42"]) for _, _, rh in sub),
                ctrl_stops=sum(int(rc["safety_stop"]) for _, rc, _ in sub),
                cand_stops=sum(int(rh["safety_stop"]) for _, _, rh in sub),
            )
    by_delay = {}
    for delay in ("0", "40"):
        sub = [(b, rc, rh) for b, rc, rh in matched if rc["delay_ms"] == delay]
        if sub:
            by_delay[f"{delay}ms"] = dict(
                n=len(sub),
                ctrl_at42=sum(int(rc["at42"]) for _, rc, _ in sub),
                cand_at42=sum(int(rh["at42"]) for _, _, rh in sub),
                ctrl_stops=sum(int(rc["safety_stop"]) for _, rc, _ in sub),
                cand_stops=sum(int(rh["safety_stop"]) for _, _, rh in sub),
            )

    # Hard strata (F3 + SL) summary
    hard = [(b, rc, rh) for b, rc, rh in matched if rc["template"] in ("F3", "SL")]
    hard_res = [b for b, rc, rh in hard if rh["at42"] == "1" and rc["at42"] == "0"]
    hard_reg = [b for b, rc, rh in hard if rh["at42"] == "0" and rc["at42"] == "1"]
    hard_summary = dict(
        n=len(hard),
        ctrl_at42=sum(int(rc["at42"]) for _, rc, _ in hard),
        cand_at42=sum(int(rh["at42"]) for _, _, rh in hard),
        rescues=hard_res,
        regressions=hard_reg,
        mcnemar_p=exact_mcnemar_two_sided(len(hard_res), len(hard_reg)),
    )

    # Wrist clearance stats
    ctrl_wr = [float(rc["min_wrist_a_mm"]) for _, rc, _ in matched if rc["min_wrist_a_mm"] != "NA"]
    cand_wr = [float(rh["min_wrist_a_mm"]) for _, _, rh in matched if rh["min_wrist_a_mm"] != "NA"]

    return dict(
        ctrl_arm=ctrl_arm,
        cand_arm=cand_arm,
        n_pairs=n,
        metrics=metrics_out,
        timing_both_done=dict(
            n=len(time_saved_s),
            faster_count=pos_t,
            slower_count=neg_t,
            tie_count=sum(x == 0 for x in time_saved_s),
            mean_saved_s=round(mean(time_saved_s), 3) if time_saved_s else None,
            median_saved_s=round(median(time_saved_s), 3) if time_saved_s else None,
            min_saved_s=round(min(time_saved_s), 3) if time_saved_s else None,
            max_saved_s=round(max(time_saved_s), 3) if time_saved_s else None,
            sign_test_p=round(p_sign, 6) if p_sign is not None else None,
        ),
        wrist_table_a_mm=dict(
            ctrl_min=round(min(ctrl_wr), 3) if ctrl_wr else None,
            cand_min=round(min(cand_wr), 3) if cand_wr else None,
            ctrl_below_5mm=sum(x < 5.0 for x in ctrl_wr),
            cand_below_5mm=sum(x < 5.0 for x in cand_wr),
        ),
        hard_f3_sl=hard_summary,
        by_template=by_template,
        by_delay=by_delay,
    )


def recount() -> dict:
    stages_data = {s: load_stage(s) for s in STAGES}
    all_rows = [r for s in STAGES for r in stages_data[s]]
    if len(all_rows) != 130:
        raise ValueError(f"Expected 130 total rows, got {len(all_rows)}")
    if any(r["integrity_fault"] != "0" for r in all_rows):
        raise ValueError("Integrity fault found in sealed R40 ledgers")
    if any(r["false_public"] != "0" for r in all_rows):
        raise ValueError("False public success found in sealed R40 ledgers")

    # Safety across entire 130-cell campaign (BASE_REC unguarded vs WG-guarded arms)
    unguarded = [r for r in all_rows if r["arm"] in ("BASE", "BASE_REC")]
    guarded = [r for r in all_rows if r["arm"] not in ("BASE", "BASE_REC")]
    u_stop = sum(int(r["safety_stop"]) for r in unguarded)
    g_stop = sum(int(r["safety_stop"]) for r in guarded)
    fisher_safety_p = exact_fisher_two_sided(
        u_stop, len(unguarded) - u_stop, g_stop, len(guarded) - g_stop
    )

    # 40A1 4-arm ablation ladder
    a1_rows = stages_data["40A1"]
    ablation_40a1 = {}
    for arm in ("BASE_REC", "WG_ONLY", "H40", "H40_V2"):
        sub = [r for r in a1_rows if r["arm"] == arm]
        done_times = [
            int(r["done_tick"]) * 0.01 for r in sub if r["at42"] == "1" and int(r["done_tick"]) > 0
        ]
        ablation_40a1[arm] = dict(
            n=len(sub),
            at42=sum(int(r["at42"]) for r in sub),
            at42_pct=round(100.0 * sum(int(r["at42"]) for r in sub) / len(sub), 2),
            delivered_exit42=sum(int(r["delivered_exit42"]) for r in sub),
            full_acceptance=sum(int(r["full_acceptance"]) for r in sub),
            safety_stop=sum(int(r["safety_stop"]) for r in sub),
            mean_done_s=round(mean(done_times), 2) if done_times else None,
            triggers=dict(
                wg=sum(int(r["wg_triggers"]) for r in sub),
                eo=sum(int(r["eo_handoffs"]) for r in sub),
                skip_open=sum(int(r["eo_skip_open"]) for r in sub),
                wh=sum(int(r["wh_handoffs"]) for r in sub),
            ),
        )

    # Pooled fresh held-out confirmation on frozen SHA c3acda6: 40H2 (20 pairs) + 40A1 (8 pairs) = 28 pairs
    pooled_v2_rows = stages_data["40H2"] + [
        r for r in stages_data["40A1"] if r["arm"] in ("BASE_REC", "H40_V2")
    ]
    # Also verify zero overlap in (phase, shift) and vision_seed across 40H1, 40H2, 40A1
    ps_sets = {
        s: {(int(r["phase"]), int(r["shift"])) for r in stages_data[s]}
        for s in ("40H1", "40H2", "40A1")
    }
    seed_sets = {
        s: {int(r["vision_seed"]) for r in stages_data[s]} for s in ("40H1", "40H2", "40A1")
    }
    if not (
        ps_sets["40H1"].isdisjoint(ps_sets["40H2"])
        and ps_sets["40H1"].isdisjoint(ps_sets["40A1"])
        and ps_sets["40H2"].isdisjoint(ps_sets["40A1"])
        and seed_sets["40H1"].isdisjoint(seed_sets["40H2"])
        and seed_sets["40H1"].isdisjoint(seed_sets["40A1"])
        and seed_sets["40H2"].isdisjoint(seed_sets["40A1"])
    ):
        raise ValueError("Overlap detected across held-out stages!")

    summary = dict(
        campaign="r40-agy-v1",
        total_cells=len(all_rows),
        integrity_faults=0,
        false_public=0,
        stage_counts={s: len(stages_data[s]) for s in STAGES},
        heldout_disjoint_verified=True,
        campaign_safety_wg=dict(
            unguarded_n=len(unguarded),
            unguarded_stops=u_stop,
            unguarded_stop_pct=round(100.0 * u_stop / len(unguarded), 2),
            guarded_n=len(guarded),
            guarded_stops=g_stop,
            guarded_stop_pct=round(100.0 * g_stop / len(guarded), 2),
            fisher_two_sided_p=round(fisher_safety_p, 6),
        ),
        heldout_40H1_v1=paired_contrast(stages_data["40H1"], "BASE_REC", "H40"),
        heldout_40H2_v2=paired_contrast(stages_data["40H2"], "BASE_REC", "H40_V2"),
        heldout_pooled_28pairs_v2=paired_contrast(pooled_v2_rows, "BASE_REC", "H40_V2"),
        ablation_40A1=ablation_40a1,
        dev_40M1_summary=dict(
            n_cells=len(stages_data["40M1"]),
            by_arm=dict(Counter(r["arm"] for r in stages_data["40M1"])),
            base_stops=sum(
                int(r["safety_stop"]) for r in stages_data["40M1"] if r["arm"] == "BASE_REC"
            ),
            wg_stops=sum(
                int(r["safety_stop"]) for r in stages_data["40M1"] if r["arm"] != "BASE_REC"
            ),
            wg_rescues_from_crash=[
                r["block_id"]
                for r in stages_data["40M1"]
                if r["arm"] == "WG_ONLY" and r["at42"] == "1"
            ],
        ),
        dev_40M2_summary=paired_contrast(stages_data["40M2"], "H40", "H40_V2"),
    )
    return summary


if __name__ == "__main__":
    result = recount()
    print(json.dumps(result, indent=2, ensure_ascii=False))
