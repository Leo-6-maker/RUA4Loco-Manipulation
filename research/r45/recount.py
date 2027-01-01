"""Zero-dependency pure-stdlib recount and ingress validator for R45 (`M`, `T`, `D`).

Runs standalone via `python3 -S -B -m research.r45.recount` directly from committed ledgers.
Implements Charter Section 5 recount rules:
- Verifies frozen SHA-256 of `blocks_m.csv`, `blocks_t.csv`, `states_d.csv`.
- Validates unique `run_id`, arm order, delay, relative RL phase, template, and seed against locked
  matrices; distinguishes unstarted, started-undecided (`NA`), decided-fail, and unattributable.
- Never silently drops missing arms; outputs `"NA"` when zero decidable pairs exist.
- Reports known pairs AND best/worst-case bounds over full planned block denominator (`96`/`20`/`16`),
  two-sided exact McNemar `p`, and 20,000 stratified block bootstrap (`seed=450045`).
- Fixes R44 Erratum #2 (`internal_false_done` counts ONLY `final_phase == "DONE" and at42 == 0`).
- Enforces Stage D sync-diagnostic boundary (`full_acceptance == NA`, `J == NA`, never pooled).
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG = Path(__file__).resolve().parent
LEDGERS = ROOT / "reports/r45/ledgers"
BOOTSTRAP_SEED = 450045
BOOTSTRAP_N = 20000

STAGE_FILES = {"M": "blocks_m.csv", "T": "blocks_t.csv", "D": "states_d.csv"}

BLOCKS_SHA256 = {
    "M": "fedce9d85ccd0db14d4382232b003e2ad5e3815bc9c49e95d1c068a9ba18943f",
    "T": "a4c49996b2e33c60415296c6deeb29202034db451c235494a1000fd42aab7077",
    "D": "ead005a5b9c1c86cb2e13dccb709033b2490e81e1533c13eb42aa63dba68f5c0",
}


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _opt_int(v: str | int | None) -> int | None:
    if v in ("", "NA", "None", None):
        return None
    return int(v)


def _row_delivered_exit42(r: dict[str, str]) -> int | None:
    a, e = _opt_int(r.get("at42")), _opt_int(r.get("measured_exit42"))
    if a is None or e is None:
        return None
    return int(a == 1 and e == 1)


def _row_j(r: dict[str, str]) -> int | None:
    a = _opt_int(r.get("at42"))
    e = _opt_int(r.get("measured_exit42"))
    f = _opt_int(r.get("full_acceptance"))
    if None in (a, e, f):
        return None
    return int(a == 1 and e == 1 and f == 1)


def validate_stage_rows(
    stage: str, blocks: list[dict[str, str]], rows: list[dict[str, str]]
) -> tuple[dict[str, dict[str, dict[str, str]]], dict[str, int]]:
    blk_map = {b["block_id"]: b for b in blocks}
    allowed_arms = {
        b["block_id"]: {b[f"arm_{i}"].strip() for i in range(1, int(b["n_arms"]) + 1)}
        for b in blocks
    }

    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    seen_run_ids: set[str] = set()
    counters = dict(
        started_cells=len(rows),
        planned_cells=sum(int(b["n_arms"]) for b in blocks),
        unstarted_cells=0,
        started_undecided_at42=0,
        decided_fail_at42=0,
        unattributable=0,
        safety_stops=0,
        collisions=0,
        integrity_faults=0,
        false_publics=0,
        internal_false_done=0,
        active_accept_at_or_after_4200=0,
        late_cmd_after_4191=0,
        wg_retract_unverified=0,
        unknown_j=0,
    )

    for idx, r in enumerate(rows, start=1):
        bid = r.get("block_id", "").strip()
        arm = r.get("arm", "").strip()
        rid = r.get("run_id", "").strip()
        if bid not in blk_map:
            raise ValueError(f"{stage} row #{idx}: unknown block_id {bid!r}")
        if arm not in allowed_arms[bid]:
            raise ValueError(f"{stage} row #{idx}: invalid arm {arm!r} for {bid}")
        if not rid or rid in seen_run_ids:
            raise ValueError(f"{stage} row #{idx}: missing or duplicate run_id {rid!r}")
        if arm in by_blk.get(bid, {}):
            raise ValueError(f"{stage} row #{idx}: duplicate ({bid}, {arm})")
        seen_run_ids.add(rid)

        b = blk_map[bid]
        if r.get("stage", stage) != stage:
            raise ValueError(f"{stage} row #{idx}: stage mismatch {r.get('stage')!r}")
        if "delay_ms" in r and r["delay_ms"] not in ("", "NA"):
            if int(r["delay_ms"]) != int(b["xr_added_ms"]):
                raise ValueError(f"{stage} row #{idx}: delay_ms mismatch for {bid}")
        if "template" in r and r["template"] not in ("", "NA"):
            if r["template"].strip() != b["template"].strip():
                raise ValueError(f"{stage} row #{idx}: template mismatch for {bid}")
        if "relative_rl_phase" in r and r["relative_rl_phase"] not in ("", "NA"):
            if int(r["relative_rl_phase"]) != int(b["relative_rl_phase"]):
                raise ValueError(f"{stage} row #{idx}: relative_rl_phase mismatch for {bid}")
        if "vision_seed" in r and r["vision_seed"] not in ("", "NA"):
            if int(r["vision_seed"]) != int(b["vision_seed"]):
                raise ValueError(f"{stage} row #{idx}: vision_seed mismatch for {bid}")

        a = _opt_int(r.get("at42"))
        de_calc = _row_delivered_exit42(r)
        if "delivered_exit42" in r and r["delivered_exit42"] not in ("", None):
            if _opt_int(r.get("delivered_exit42")) != de_calc:
                raise ValueError(f"{stage} row #{idx}: delivered_exit42 mismatch")

        fa = _opt_int(r.get("full_acceptance"))
        j_calc = _row_j(r)
        if "J" in r and r["J"] not in ("", None):
            if _opt_int(r.get("J")) != j_calc:
                raise ValueError(f"{stage} row #{idx}: J mismatch")

        if stage == "D" and (fa is not None or j_calc is not None):
            raise ValueError(f"D row #{idx}: sync diagnostic must keep full_acceptance/J as NA")

        ss = _opt_int(r.get("safety_stop"))
        col = _opt_int(r.get("collision"))
        fd = _opt_int(r.get("floor_drop"))
        unauth = _opt_int(r.get("unauthorized"))
        fp = _opt_int(r.get("false_public"))
        ifault = _opt_int(r.get("integrity_fault"))
        act4200 = _opt_int(r.get("active_accept_at_or_after_4200")) or 0
        late4191 = _opt_int(r.get("late_cmd_after_4191")) or 0
        wgunv = _opt_int(r.get("wg_retract_unverified")) or 0
        claim_tick = _opt_int(r.get("claim_tick"))
        final_phase = (r.get("final_phase") or "").strip()

        if any(v == 1 for v in (ss, col, fd, unauth)) and (a == 1 or fa == 1):
            raise ValueError(
                f"{stage} row #{idx}: violation cannot have at42=1 or full_acceptance=1"
            )
        if fa == 1 and (a != 1 or fp == 1 or act4200 > 0):
            raise ValueError(f"{stage} row #{idx}: invalid full_acceptance=1")
        if claim_tick is not None and not (0 <= claim_tick <= 4200):
            raise ValueError(f"{stage} row #{idx}: claim_tick out of range: {claim_tick}")

        if stage == "D" and _opt_int(r.get("attributable")) == 0:
            counters["unattributable"] += 1
        if ss == 1:
            counters["safety_stops"] += 1
        if col == 1:
            counters["collisions"] += 1
        if ifault == 1:
            counters["integrity_faults"] += 1
        if fp == 1:
            counters["false_publics"] += 1
        if final_phase == "DONE" and a == 0:
            counters["internal_false_done"] += 1
        counters["active_accept_at_or_after_4200"] += act4200
        counters["late_cmd_after_4191"] += late4191
        counters["wg_retract_unverified"] += wgunv
        if a is None:
            counters["started_undecided_at42"] += 1
        elif a == 0:
            counters["decided_fail_at42"] += 1
        if stage != "D" and j_calc is None:
            counters["unknown_j"] += 1

        by_blk.setdefault(bid, {})[arm] = r

    counters["unstarted_cells"] = max(0, counters["planned_cells"] - counters["started_cells"])
    return by_blk, counters


def exact_mcnemar_p(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2**n))


def stratified_block_bootstrap(
    values_by_stratum: dict[str, list[float]],
    *,
    seed: int = BOOTSTRAP_SEED,
    n_boot: int = BOOTSTRAP_N,
) -> dict[str, object]:
    n_tot = sum(len(v) for v in values_by_stratum.values())
    if n_tot == 0:
        return dict(ci95_two_sided="NA", lower95_one_sided="NA")
    rng = random.Random(seed)
    keys = sorted(values_by_stratum.keys())
    means: list[float] = []
    for _ in range(n_boot):
        s = 0.0
        for k in keys:
            arr = values_by_stratum[k]
            m = len(arr)
            for _j in range(m):
                s += arr[rng.randrange(m)]
        means.append(s / n_tot)
    means.sort()
    lo2 = means[int(0.025 * (n_boot - 1))]
    hi2 = means[int(0.975 * (n_boot - 1))]
    lo1 = means[int(0.05 * (n_boot - 1))]
    return dict(
        ci95_two_sided=[round(lo2 * 100.0, 3), round(hi2 * 100.0, 3)],
        lower95_one_sided=round(lo1 * 100.0, 3),
        lower95_one_sided_exact=lo1 * 100.0,
    )


def paired_contrast(
    by_blk: dict[str, dict[str, dict[str, str]]],
    blocks: list[dict[str, str]],
    arm_a: str,
    arm_b: str,
    metric: str,
    *,
    stratum_fn=None,
    require_attributable: bool = False,
) -> dict[str, object]:
    def _val(r: dict[str, str]) -> int | None:
        if require_attributable and _opt_int(r.get("attributable")) != 1:
            return None
        if metric == "delivered_exit42":
            return _row_delivered_exit42(r)
        if metric == "J":
            return _row_j(r)
        return _opt_int(r.get(metric))

    planned = len(blocks)
    n_pairs = wins = losses = a_sum = b_sum = 0
    missing_or_undecided = 0
    by_strat: dict[str, list[float]] = {}
    for b in blocks:
        bid = b["block_id"]
        arm_map = by_blk.get(bid, {})
        if arm_a not in arm_map or arm_b not in arm_map:
            missing_or_undecided += 1
            continue
        va = _val(arm_map[arm_a])
        vb = _val(arm_map[arm_b])
        if va is None or vb is None:
            missing_or_undecided += 1
            continue
        n_pairs += 1
        a_sum += va
        b_sum += vb
        diff = float(vb - va)
        if diff > 0:
            wins += 1
        elif diff < 0:
            losses += 1
        sk = stratum_fn(b) if stratum_fn else "all"
        by_strat.setdefault(sk, []).append(diff)

    if n_pairs == 0:
        return dict(
            arm_a=arm_a,
            arm_b=arm_b,
            metric=metric,
            planned_blocks=planned,
            n_pairs=0,
            missing_or_undecided_pairs=missing_or_undecided,
            a_count=0,
            b_count=0,
            a_rate_pct="NA",
            b_rate_pct="NA",
            delta_pp="NA",
            delta_pp_best_case_planned="NA",
            delta_pp_worst_case_planned="NA",
            wins=0,
            losses=0,
            mcnemar_p="NA",
            bootstrap=dict(ci95_two_sided="NA", lower95_one_sided="NA"),
        )

    delta_pp = (b_sum - a_sum) / n_pairs * 100.0
    # Best/worst-case bounds over full planned denominator (assuming missing pairs are +1 or -1)
    best_pp = ((b_sum - a_sum) + missing_or_undecided) / planned * 100.0
    worst_pp = ((b_sum - a_sum) - missing_or_undecided) / planned * 100.0
    boot = stratified_block_bootstrap(by_strat)
    return dict(
        arm_a=arm_a,
        arm_b=arm_b,
        metric=metric,
        planned_blocks=planned,
        n_pairs=n_pairs,
        missing_or_undecided_pairs=missing_or_undecided,
        a_count=a_sum,
        b_count=b_sum,
        a_rate_pct=round(a_sum / n_pairs * 100.0, 2),
        b_rate_pct=round(b_sum / n_pairs * 100.0, 2),
        delta_pp=round(delta_pp, 2),
        delta_pp_exact=delta_pp,
        delta_pp_best_case_planned=round(best_pp, 2),
        delta_pp_worst_case_planned=round(worst_pp, 2),
        wins=wins,
        losses=losses,
        mcnemar_p=exact_mcnemar_p(wins, losses),
        bootstrap=boot,
    )


def verify_matrix_shas() -> dict[str, str]:
    out = {}
    for st, exp in BLOCKS_SHA256.items():
        p = PKG / STAGE_FILES[st]
        actual = hashlib.sha256(p.read_bytes()).hexdigest()
        if actual != exp:
            raise ValueError(f"R45 {st} matrix SHA mismatch: {actual} != {exp}")
        out[st] = actual
    return out


def recount_all(ledgers_dir: Path = LEDGERS) -> dict[str, object]:
    shas = verify_matrix_shas()
    summary: dict[str, object] = dict(
        campaign="r45-agy-v1",
        matrix_shas=shas,
        stages={},
    )
    for st in ("M", "T", "D"):
        blocks = _load_csv(PKG / STAGE_FILES[st])
        lpath = ledgers_dir / f"{st}.csv"
        if not lpath.is_file():
            summary["stages"][st] = dict(
                status="not_started",
                n_rows=0,
                planned_blocks=len(blocks),
                planned_cells=sum(int(b["n_arms"]) for b in blocks),
            )
            continue
        rows = _load_csv(lpath)
        by_blk, counters = validate_stage_rows(st, blocks, rows)
        stage_out: dict[str, object] = dict(
            status="present",
            n_rows=len(rows),
            planned_blocks=len(blocks),
            counters=counters,
            contrasts={},
        )
        if st == "M":

            def sfn(b):
                return f"d{b['xr_added_ms']}_rl{b['relative_rl_phase']}"

            for a, b_arm in (("V", "V_DS"), ("V_Cap2", "V_DS"), ("V", "V_Cap2")):
                for metric in ("at42", "delivered_exit42", "J", "b_relift"):
                    stage_out["contrasts"][f"{b_arm}_vs_{a}_{metric}"] = paired_contrast(
                        by_blk, blocks, a, b_arm, metric, stratum_fn=sfn
                    )
        elif st == "T":

            def sfn(b):
                return f"{b['template']}_d{b['xr_added_ms']}"

            for a, b_arm in (("V", "V_DS"), ("V", "V_Cap2")):
                for metric in ("at42", "J"):
                    stage_out["contrasts"][f"{b_arm}_vs_{a}_{metric}"] = paired_contrast(
                        by_blk, blocks, a, b_arm, metric, stratum_fn=sfn
                    )
        elif st == "D":
            for b_arm in ("V_Cap2", "V_DS", "V_DS_Ratio"):
                for metric in ("at42", "delivered_exit42", "b_relift"):
                    stage_out["contrasts"][f"{b_arm}_vs_V_{metric}"] = paired_contrast(
                        by_blk,
                        blocks,
                        "V",
                        b_arm,
                        metric,
                        stratum_fn=lambda b: b["stratum"],
                        require_attributable=True,
                    )
        summary["stages"][st] = stage_out
    return summary


def main() -> None:
    print(json.dumps(recount_all(), indent=2))


if __name__ == "__main__":
    main()
