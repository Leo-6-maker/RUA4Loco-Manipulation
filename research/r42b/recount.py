"""Zero-dependency stdlib scoring & independent recount entrypoint for R42-B."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[2]
BLOCKS_PATH = ROOT / "research/r42b/blocks.csv"
BLOCKS_SHA256 = "e898bc39bcbb635bd68cf025faddf3881ffa0c69a632527cad225599355347f7"
REPORT = ROOT / "reports/r42b"
LEDGERS = REPORT / "ledgers"
C_BOOTSTRAP_SEED = 420042
C_BOOTSTRAP_N = 20000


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


def row_j(row: dict[str, str]) -> int:
    if "J" in row and row["J"] != "":
        return int(row["J"])
    return int(
        int(row["at42"]) == 1
        and int(row["measured_exit42"]) == 1
        and int(row["full_acceptance"]) == 1
    )


def stratified_bootstrap_ci(
    pairs: list[tuple[str, float]],
    *,
    seed: int = C_BOOTSTRAP_SEED,
    n_boot: int = C_BOOTSTRAP_N,
) -> list[float]:
    if not pairs:
        return [0.0, 0.0]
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
    getter,
    *,
    strata_fn=None,
    bootstrap_seed: int | None = None,
    n_boot: int = C_BOOTSTRAP_N,
) -> dict[str, object]:
    n = len(pairs)
    ctrl = sum(getter(b) for b, _ in pairs)
    cand = sum(getter(v) for _, v in pairs)
    wins = sum(1 for b, v in pairs if getter(v) == 1 and getter(b) == 0)
    losses = sum(1 for b, v in pairs if getter(v) == 0 and getter(b) == 1)
    both1 = sum(1 for b, v in pairs if getter(v) == 1 and getter(b) == 1)
    both0 = sum(1 for b, v in pairs if getter(v) == 0 and getter(b) == 0)
    out: dict[str, object] = dict(
        n_pairs=n,
        control=ctrl,
        candidate=cand,
        control_rate=round(ctrl / n, 6) if n else 0.0,
        candidate_rate=round(cand / n, 6) if n else 0.0,
        diff_pp=round(100.0 * (cand - ctrl) / n, 4) if n else 0.0,
        wins=wins,
        losses=losses,
        both_1=both1,
        both_0=both0,
        mcnemar_two_sided_p=round(exact_binom_two_sided(wins, wins + losses), 8),
    )
    if bootstrap_seed is not None and n > 0:
        bdata = [
            (
                strata_fn(b, v) if strata_fn else f"{b['delay_ms']}_{b['position']}",
                float(getter(v) - getter(b)),
            )
            for b, v in pairs
        ]
        ci = stratified_bootstrap_ci(bdata, seed=bootstrap_seed, n_boot=n_boot)
        out["bootstrap_95ci_pp"] = [round(100.0 * ci[0], 4), round(100.0 * ci[1], 4)]
    return out


def summarize_paired_time(
    pairs: list[tuple[dict[str, str], dict[str, str]]],
    *,
    strata_fn=None,
    bootstrap_seed: int | None = None,
    n_boot: int = C_BOOTSTRAP_N,
) -> dict[str, object]:
    if not pairs:
        return dict(n_pairs=0)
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
    if bootstrap_seed is not None:
        bdata = [
            (
                strata_fn(b, v) if strata_fn else f"{b['delay_ms']}_{b['position']}",
                time_cost_s(b) - time_cost_s(v),
            )
            for b, v in pairs
        ]
        out["bootstrap_95ci_s"] = stratified_bootstrap_ci(bdata, seed=bootstrap_seed, n_boot=n_boot)
    return out


def partial_stop_bounds(
    planned_blocks: list[str],
    rows_by_block: dict[str, dict[str, dict[str, str]]],
    *,
    ctrl_arm: str,
    cand_arm: str,
    getter,
) -> dict[str, object]:
    n_plan = len(planned_blocks)
    lo_sum = 0
    hi_sum = 0
    complete = half = unstarted = 0
    for bid in planned_blocks:
        arms = rows_by_block.get(bid, {})
        b = arms.get(ctrl_arm)
        v = arms.get(cand_arm)
        if b is not None and v is not None:
            complete += 1
            d = getter(v) - getter(b)
            lo_sum += d
            hi_sum += d
        elif b is not None or v is not None:
            half += 1
            b_lo = getter(b) if b is not None else 0
            b_hi = getter(b) if b is not None else 1
            v_lo = getter(v) if v is not None else 0
            v_hi = getter(v) if v is not None else 1
            lo_sum += v_lo - b_hi
            hi_sum += v_hi - b_lo
        else:
            unstarted += 1
            lo_sum += -1
            hi_sum += 1
    return dict(
        planned_pairs=n_plan,
        complete_pairs=complete,
        half_pairs=half,
        unstarted_pairs=unstarted,
        bounds_pairs=[lo_sum, hi_sum],
        bounds_pp=[round(100.0 * lo_sum / n_plan, 4), round(100.0 * hi_sum / n_plan, 4)]
        if n_plan
        else [0.0, 0.0],
    )


def evaluate_stage_s_gate(s_rows: list[dict[str, str]]) -> dict[str, object]:
    stops = sum(int(r["safety_stop"]) for r in s_rows)
    faults = sum(int(r["integrity_fault"]) for r in s_rows)
    fp = sum(int(r["false_public"]) for r in s_rows)
    unver = sum(int(r.get("wg_retract_unverified", "0") or 0) for r in s_rows)
    arrivals = {}
    for arm in ("B", "V"):
        blks = sorted(
            {
                r["block_id"]
                for r in s_rows
                if r["arm"] == arm
                and int(r.get("entered_station_b", "0") or 0) == 1
                and int(r.get("entered_pre_place", "0") or 0) == 1
                and r.get("min_nose_b_raw_mm", "NA") != "NA"
            }
        )
        arrivals[arm] = blks
    min_a = min(
        float(r["min_nose_a_raw_mm"]) for r in s_rows if r.get("min_nose_a_raw_mm", "NA") != "NA"
    )
    min_b = min(
        float(r["min_nose_b_raw_mm"]) for r in s_rows if r.get("min_nose_b_raw_mm", "NA") != "NA"
    )
    passed = bool(
        len(s_rows) == 16
        and stops == 0
        and faults == 0
        and fp == 0
        and unver == 0
        and len(arrivals["B"]) >= 2
        and len(arrivals["V"]) >= 2
    )
    return dict(
        passed=passed,
        n_cells=len(s_rows),
        safety_stops=stops,
        integrity_faults=faults,
        false_public=fp,
        wg_retract_unverified=unver,
        min_nose_a_raw_mm=round(min_a, 3),
        min_nose_b_raw_mm=round(min_b, 3),
        b_arrived_pre_place_blocks=arrivals["B"],
        v_arrived_pre_place_blocks=arrivals["V"],
    )


def evaluate_stage_d_gate(d_rows: list[dict[str, str]]) -> dict[str, object]:
    """Section 6 Stage D -> L screening gate."""
    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in d_rows:
        by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    stops = sum(int(r["safety_stop"]) for r in d_rows)
    faults = sum(int(r["integrity_fault"]) for r in d_rows)
    fp = sum(int(r["false_public"]) for r in d_rows)
    intervened_blocks = sorted(
        {
            r["block_id"]
            for r in d_rows
            if r["arm"] == "L" and int(r.get("lift_w_handoffs", "0") or 0) > 0
        }
    )
    v_wins_l_losses = sorted(
        [
            bid
            for bid, arms in by_blk.items()
            if "V" in arms
            and "L" in arms
            and int(arms["V"]["at42"]) == 1
            and int(arms["L"]["at42"]) == 0
        ]
    )
    passed = bool(
        len(d_rows) == 16
        and stops == 0
        and faults == 0
        and fp == 0
        and len(intervened_blocks) >= 2
        and len(v_wins_l_losses) == 0
    )
    return dict(
        passed=passed,
        n_cells=len(d_rows),
        safety_stops=stops,
        integrity_faults=faults,
        false_public=fp,
        intervened_blocks=intervened_blocks,
        v_delivered_l_failed_blocks=v_wins_l_losses,
    )


def recount_available(
    ledgers_dir: Path = LEDGERS, *, n_boot: int = C_BOOTSTRAP_N
) -> dict[str, object]:
    assert sha256_file(BLOCKS_PATH) == BLOCKS_SHA256, "blocks.csv SHA mismatch"
    blocks = load_csv(BLOCKS_PATH)
    out: dict[str, object] = dict(blocks_sha256=BLOCKS_SHA256)

    for st in ("S", "C", "X", "D", "L"):
        p = ledgers_dir / f"{st}.csv"
        if not p.is_file():
            continue
        rows = load_csv(p)
        by_blk: dict[str, dict[str, dict[str, str]]] = {}
        for r in rows:
            by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
        ctrl_arm, cand_arm = ("V", "L") if st in ("D", "L") else ("B", "V")
        planned_blks = [b["block_id"] for b in blocks if b["stage"] == st]
        complete_pairs = [
            (by_blk[b][ctrl_arm], by_blk[b][cand_arm])
            for b in planned_blks
            if ctrl_arm in by_blk.get(b, {}) and cand_arm in by_blk.get(b, {})
        ]
        strata_fn = (
            (lambda b, _v: f"{b['delay_ms']}_{b['position']}")
            if st in ("C", "L")
            else (lambda b, _v: f"{b['template']}_{b['delay_ms']}")
        )
        seed = C_BOOTSTRAP_SEED if st in ("C", "L") else None
        st_res: dict[str, object] = dict(
            n_cells=len(rows),
            complete_pairs=len(complete_pairs),
            safety_stops=sum(int(r["safety_stop"]) for r in rows),
            integrity_faults=sum(int(r["integrity_fault"]) for r in rows),
            false_public=sum(int(r["false_public"]) for r in rows),
            at42=summarize_paired_binary(
                complete_pairs,
                lambda r: int(r["at42"]),
                strata_fn=strata_fn,
                bootstrap_seed=seed,
                n_boot=n_boot,
            ),
            measured_exit42=summarize_paired_binary(
                complete_pairs, lambda r: int(r["measured_exit42"])
            ),
            delivered_exit42=summarize_paired_binary(
                complete_pairs, lambda r: int(r["delivered_exit42"])
            ),
            full_acceptance=summarize_paired_binary(
                complete_pairs, lambda r: int(r["full_acceptance"])
            ),
            J=summarize_paired_binary(
                complete_pairs, row_j, strata_fn=strata_fn, bootstrap_seed=seed, n_boot=n_boot
            ),
            time_cost=summarize_paired_time(
                complete_pairs, strata_fn=strata_fn, bootstrap_seed=seed, n_boot=n_boot
            ),
            at42_bounds=partial_stop_bounds(
                planned_blks,
                by_blk,
                ctrl_arm=ctrl_arm,
                cand_arm=cand_arm,
                getter=lambda r: int(r["at42"]),
            ),
            J_bounds=partial_stop_bounds(
                planned_blks, by_blk, ctrl_arm=ctrl_arm, cand_arm=cand_arm, getter=row_j
            ),
        )
        if st == "S":
            st_res["gate"] = evaluate_stage_s_gate(rows)
        if st == "D":
            st_res["gate"] = evaluate_stage_d_gate(rows)
        if st == "C":
            both_cred = [
                (b, v)
                for b, v in complete_pairs
                if int(b["at42"]) == 1
                and int(b["credible_claim"]) == 1
                and int(v["at42"]) == 1
                and int(v["credible_claim"]) == 1
            ]
            st_res["conditional_both_credible_time"] = summarize_paired_time(both_cred)
            st_res["by_delay"] = {
                f"{dms}ms": dict(
                    at42=summarize_paired_binary(
                        [(b, v) for b, v in complete_pairs if b["delay_ms"] == dms],
                        lambda r: int(r["at42"]),
                    ),
                    delivered_exit42=summarize_paired_binary(
                        [(b, v) for b, v in complete_pairs if b["delay_ms"] == dms],
                        lambda r: int(r["delivered_exit42"]),
                    ),
                    full_acceptance=summarize_paired_binary(
                        [(b, v) for b, v in complete_pairs if b["delay_ms"] == dms],
                        lambda r: int(r["full_acceptance"]),
                    ),
                    J=summarize_paired_binary(
                        [(b, v) for b, v in complete_pairs if b["delay_ms"] == dms], row_j
                    ),
                    time_cost=summarize_paired_time(
                        [(b, v) for b, v in complete_pairs if b["delay_ms"] == dms]
                    ),
                )
                for dms in ("0", "40")
            }
        if st == "X":
            by_t = {}
            for tmpl in ("F1", "F2", "F3", "F4", "F6"):
                sub = [(b, v) for b, v in complete_pairs if b["template"] == tmpl]
                by_t[tmpl] = dict(
                    at42=summarize_paired_binary(sub, lambda r: int(r["at42"])),
                    delivered_exit42=summarize_paired_binary(
                        sub, lambda r: int(r["delivered_exit42"])
                    ),
                    full_acceptance=summarize_paired_binary(
                        sub, lambda r: int(r["full_acceptance"])
                    ),
                    J=summarize_paired_binary(sub, row_j),
                    time_cost=summarize_paired_time(sub),
                )
            st_res["by_template"] = by_t
        out[f"stage_{st.lower()}"] = st_res

    if "stage_c" in out and "stage_x" in out:
        diffs_at42 = [out["stage_c"]["at42"]["diff_pp"]] + [
            out["stage_x"]["by_template"][t]["at42"]["diff_pp"]
            for t in ("F1", "F2", "F3", "F4", "F6")
        ]
        diffs_j = [out["stage_c"]["J"]["diff_pp"]] + [
            out["stage_x"]["by_template"][t]["J"]["diff_pp"] for t in ("F1", "F2", "F3", "F4", "F6")
        ]
        out["descriptive_six_template_equal_weight"] = dict(
            note="Descriptive only; never pooled with primary Stage C test.",
            at42_mean_diff_pp=round(mean(diffs_at42), 4),
            J_mean_diff_pp=round(mean(diffs_j), 4),
        )
    return out


if __name__ == "__main__":
    res = recount_available()
    print(json.dumps(res, indent=2, sort_keys=True))
