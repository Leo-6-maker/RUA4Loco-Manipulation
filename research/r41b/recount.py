"""Zero-dependency stdlib independent recount of R41-B exported public ledgers.

Run with:
    python3 -S -B -m research.r41b.recount
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[2]
BLOCKS_PATH = ROOT / "research/r41b/blocks.csv"
BLOCKS_SHA256 = "d253f151f85333140d351b4ef6eb2064f560e76604a1c757f171eb250e945eec"
REPORT = ROOT / "reports/r41b"
LEDGERS = REPORT / "ledgers"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def exact_binom_two_sided(k: int, n: int) -> float:
    if n == 0:
        return 1.0
    lo = min(k, n - k)
    tail = sum(math.comb(n, i) for i in range(lo + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def time_cost_s(row: dict[str, str]) -> float:
    dt = int(row["done_tick"])
    if (
        int(row["at42"]) == 1
        and int(row["credible_claim"]) == 1
        and row["final_phase"] == "DONE"
        and 0 < dt <= 4200
    ):
        return dt / 100.0
    return 42.0


def stratified_bootstrap_ci(
    pairs: list[tuple[str, float]],
    *,
    seed: int = 410041,
    n_boot: int = 20000,
) -> list[float]:
    rng = random.Random(seed)
    strata: dict[str, list[float]] = {}
    for key, val in pairs:
        strata.setdefault(key, []).append(val)
    keys = sorted(strata)
    total = len(pairs)
    means: list[float] = []
    for _ in range(n_boot):
        s = 0.0
        for k in keys:
            vals = strata[k]
            m = len(vals)
            for _ in range(m):
                s += vals[rng.randrange(m)]
        means.append(s / total)
    means.sort()
    return [round(means[int(0.025 * n_boot)], 6), round(means[int(0.975 * n_boot)], 6)]


def summarize_paired_binary(
    pairs: list[tuple[dict[str, str], dict[str, str]]],
    col: str,
    *,
    bootstrap_seed: int | None = None,
) -> dict[str, object]:
    n = len(pairs)
    ctrl = sum(int(b[col]) for b, _ in pairs)
    cand = sum(int(v[col]) for _, v in pairs)
    wins = sum(1 for b, v in pairs if int(v[col]) == 1 and int(b[col]) == 0)
    losses = sum(1 for b, v in pairs if int(v[col]) == 0 and int(b[col]) == 1)
    both1 = sum(1 for b, v in pairs if int(v[col]) == 1 and int(b[col]) == 1)
    both0 = sum(1 for b, v in pairs if int(v[col]) == 0 and int(b[col]) == 0)
    diff_pp = round(100.0 * (cand - ctrl) / n, 4) if n else 0.0
    out: dict[str, object] = dict(
        n_pairs=n,
        control=ctrl,
        candidate=cand,
        control_rate=round(ctrl / n, 6) if n else 0.0,
        candidate_rate=round(cand / n, 6) if n else 0.0,
        diff_pp=diff_pp,
        wins=wins,
        losses=losses,
        both_1=both1,
        both_0=both0,
        mcnemar_two_sided_p=round(exact_binom_two_sided(wins, wins + losses), 8),
    )
    if bootstrap_seed is not None and n > 0:
        bdata = [
            (f"{b['template']}_{b['delay_ms']}", float(int(v[col]) - int(b[col]))) for b, v in pairs
        ]
        ci = stratified_bootstrap_ci(bdata, seed=bootstrap_seed)
        out["bootstrap_95ci_pp"] = [round(100.0 * ci[0], 4), round(100.0 * ci[1], 4)]
    return out


def summarize_paired_time(
    pairs: list[tuple[dict[str, str], dict[str, str]]],
    *,
    bootstrap_seed: int | None = None,
) -> dict[str, object]:
    diffs = [time_cost_s(b) - time_cost_s(v) for b, v in pairs]
    b_vals = [time_cost_s(b) for b, _ in pairs]
    v_vals = [time_cost_s(v) for _, v in pairs]
    faster = sum(1 for d in diffs if d > 1e-9)
    slower = sum(1 for d in diffs if d < -1e-9)
    ties = len(diffs) - faster - slower
    out: dict[str, object] = dict(
        n_pairs=len(pairs),
        control_mean_s=round(mean(b_vals), 4),
        candidate_mean_s=round(mean(v_vals), 4),
        mean_saved_s=round(mean(diffs), 4),
        median_saved_s=round(median(diffs), 4),
        faster=faster,
        slower=slower,
        ties=ties,
        sign_test_two_sided_p=round(exact_binom_two_sided(faster, faster + slower), 8),
    )
    if bootstrap_seed is not None and pairs:
        bdata = [
            (f"{b['template']}_{b['delay_ms']}", time_cost_s(b) - time_cost_s(v)) for b, v in pairs
        ]
        out["bootstrap_95ci_s"] = stratified_bootstrap_ci(bdata, seed=bootstrap_seed)
    return out


def recount() -> dict[str, object]:
    assert sha256_file(BLOCKS_PATH) == BLOCKS_SHA256, "blocks.csv SHA mismatch"

    s0 = load_csv(LEDGERS / "S0.csv")
    a = load_csv(LEDGERS / "A.csv")
    f = load_csv(LEDGERS / "F.csv")
    c = load_csv(LEDGERS / "C.csv")
    q = load_csv(LEDGERS / "Q.csv")
    alloc = load_csv(REPORT / "allocation_status.csv")

    assert len(s0) == 2 and len(a) == 8 and len(f) == 64 and len(c) == 102 and len(q) == 16
    assert len(alloc) == 218
    started_alloc = sum(1 for r in alloc if r["status"] != "unstarted_after_stop")
    unstarted_alloc = sum(1 for r in alloc if r["status"] == "unstarted_after_stop")
    assert started_alloc == 192 and unstarted_alloc == 26

    all_rows = s0 + a + f + c + q
    assert sum(int(r["integrity_fault"]) for r in all_rows) == 0
    assert sum(int(r["false_public"]) for r in all_rows) == 0
    total_stops = sum(int(r["safety_stop"]) for r in all_rows)
    assert total_stops == 1
    stop_rows = [r for r in all_rows if int(r["safety_stop"]) == 1]
    assert (
        len(stop_rows) == 1
        and stop_rows[0]["block_id"] == "R41A_C51"
        and stop_rows[0]["arm"] == "B"
    )

    f_arms: dict[str, dict[str, object]] = {}
    for arm in ("W0T0", "W1T0", "W0T1", "W1T1"):
        sub = [r for r in f if r["arm"] == arm]
        assert len(sub) == 16
        f_arms[arm] = dict(
            n=16,
            at42=sum(int(r["at42"]) for r in sub),
            delivered_exit42=sum(int(r["delivered_exit42"]) for r in sub),
            full_acceptance=sum(int(r["full_acceptance"]) for r in sub),
            safety_stop=sum(int(r["safety_stop"]) for r in sub),
            mean_time_cost_s=round(mean(time_cost_s(r) for r in sub), 4),
            w_handoffs=sum(int(r["w_handoffs"]) for r in sub),
            t_wh_arm_admit=sum(int(r["t_wh_arm_admit"]) for r in sub),
            t_divergences_gated=sum(int(r["t_divergences_gated"]) for r in sub),
        )
    f_effects = dict(
        w_given_t0_at42_pp=round(100.0 * (f_arms["W1T0"]["at42"] - f_arms["W0T0"]["at42"]) / 16, 4),
        w_given_t1_at42_pp=round(100.0 * (f_arms["W1T1"]["at42"] - f_arms["W0T1"]["at42"]) / 16, 4),
        t_given_w0_at42_pp=round(100.0 * (f_arms["W0T1"]["at42"] - f_arms["W0T0"]["at42"]) / 16, 4),
        t_given_w1_at42_pp=round(100.0 * (f_arms["W1T1"]["at42"] - f_arms["W1T0"]["at42"]) / 16, 4),
        w_given_t0_full_pp=round(
            100.0 * (f_arms["W1T0"]["full_acceptance"] - f_arms["W0T0"]["full_acceptance"]) / 16, 4
        ),
        w_given_t1_full_pp=round(
            100.0 * (f_arms["W1T1"]["full_acceptance"] - f_arms["W0T1"]["full_acceptance"]) / 16, 4
        ),
        w_given_t0_time_s=round(
            f_arms["W1T0"]["mean_time_cost_s"] - f_arms["W0T0"]["mean_time_cost_s"], 4
        ),
        w_given_t1_time_s=round(
            f_arms["W1T1"]["mean_time_cost_s"] - f_arms["W0T1"]["mean_time_cost_s"], 4
        ),
    )

    c_by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in c:
        c_by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    c_pairs = [(c_by_blk[b]["B"], c_by_blk[b]["V"]) for b in sorted(c_by_blk)]
    assert len(c_pairs) == 51
    c_at42 = summarize_paired_binary(c_pairs, "at42", bootstrap_seed=410041)
    c_exit42 = summarize_paired_binary(c_pairs, "delivered_exit42", bootstrap_seed=410041)
    c_cred = summarize_paired_binary(c_pairs, "credible_claim", bootstrap_seed=410041)
    c_full = summarize_paired_binary(c_pairs, "full_acceptance", bootstrap_seed=410041)
    c_time = summarize_paired_time(c_pairs, bootstrap_seed=410041)

    both_cred = [
        (b, v)
        for b, v in c_pairs
        if int(b["at42"]) == 1
        and int(b["credible_claim"]) == 1
        and int(v["at42"]) == 1
        and int(v["credible_claim"]) == 1
    ]
    c_cond_time = summarize_paired_time(both_cred)

    net_at42 = int(c_at42["candidate"]) - int(c_at42["control"])
    c_bounds_64 = dict(
        completed_pairs=51,
        unstarted_pairs=13,
        observed_net=net_at42,
        at42_no_imputation_bounds_pairs=[net_at42 - 13, net_at42 + 13],
        at42_no_imputation_bounds_pp=[
            round(100.0 * (net_at42 - 13) / 64.0, 4),
            round(100.0 * (net_at42 + 13) / 64.0, 4),
        ],
    )

    c_by_template = {}
    for tmpl in sorted({b["template"] for b, _ in c_pairs}):
        sub_p = [(b, v) for b, v in c_pairs if b["template"] == tmpl]
        c_by_template[tmpl] = dict(
            at42=summarize_paired_binary(sub_p, "at42"),
            full_acceptance=summarize_paired_binary(sub_p, "full_acceptance"),
            time_cost=summarize_paired_time(sub_p),
        )

    q_by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in q:
        q_by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    q_pairs = [(q_by_blk[b]["V"], q_by_blk[b]["Q"]) for b in sorted(q_by_blk)]
    assert len(q_pairs) == 8
    q_summary = dict(
        at42=summarize_paired_binary(q_pairs, "at42"),
        delivered_exit42=summarize_paired_binary(q_pairs, "delivered_exit42"),
        full_acceptance=summarize_paired_binary(q_pairs, "full_acceptance"),
        time_cost=summarize_paired_time(q_pairs),
        v_eo_handoffs=sum(int(v["eo_handoffs"]) for v, _ in q_pairs),
        q_eo_handoffs=sum(int(qq["eo_handoffs"]) for _, qq in q_pairs),
        q_eo_rc_rescues=sum(int(qq["eo_rc_rescues"]) for _, qq in q_pairs),
        safety_stops=sum(int(r["safety_stop"]) for r in q),
    )

    forbidden = ("/home/leon", "C:\\Users", "C:/Users", "\\\\wsl")
    leaks = []
    for p in sorted(REPORT.rglob("*")):
        if p.is_file() and p.suffix in (".csv", ".json", ".md"):
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for tok in forbidden:
                if tok in txt:
                    leaks.append(f"{p.relative_to(ROOT)}:{tok}")
    assert not leaks, f"Host path leak detected: {leaks}"

    return dict(
        blocks_sha256=BLOCKS_SHA256,
        total_allocated_cells=218,
        total_started_cells=192,
        total_unstarted_cells=26,
        total_integrity_faults=0,
        total_false_public=0,
        total_safety_stops=total_stops,
        table_a_safety_stops=0,
        stage_s0=dict(n=2, safety_stops=0, at42=sum(int(r["at42"]) for r in s0)),
        stage_a=dict(
            n=8,
            safety_stops=0,
            at42=sum(int(r["at42"]) for r in a),
            full_acceptance=sum(int(r["full_acceptance"]) for r in a),
        ),
        stage_f=dict(arms=f_arms, effects=f_effects),
        stage_c=dict(
            at42=c_at42,
            delivered_exit42=c_exit42,
            credible_claim=c_cred,
            full_acceptance=c_full,
            time_cost=c_time,
            conditional_both_credible_time=c_cond_time,
            bounds_64_no_imputation=c_bounds_64,
            by_template=c_by_template,
        ),
        stage_q=q_summary,
        host_path_leaks=0,
    )


if __name__ == "__main__":
    out = recount()
    (REPORT / "recount.json").write_text(
        json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print("STDLIB_RECOUNT_OK")
