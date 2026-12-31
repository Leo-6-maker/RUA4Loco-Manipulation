"""Zero-dependency pure-stdlib recount script for R43 (`Y`, `S`, `M`, `C`, `X`).

Runs standalone via `python3 -S -B -m research.r43.recount` directly from committed ledgers.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BLOCKS_PATH = Path(__file__).resolve().parent / "blocks.csv"
LEDGERS_DIR = ROOT / "reports/r43/ledgers"
BOOTSTRAP_SEED = 430043
BOOTSTRAP_N = 20000


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _opt_int(val: str | None) -> int | None:
    if val in ("", "NA", "None", None):
        return None
    return int(val)


def _opt_float(val: str | None) -> float | None:
    if val in ("", "NA", "None", None):
        return None
    return float(val)


def _row_j(row: dict[str, str]) -> int | None:
    a = _opt_int(row.get("at42"))
    m = _opt_int(row.get("measured_exit42"))
    f = _opt_int(row.get("full_acceptance"))
    if a is None or m is None or f is None:
        return None
    return int(a == 1 and m == 1 and f == 1)


def _row_time_s(row: dict[str, str]) -> float:
    f = _opt_int(row.get("full_acceptance"))
    dt = _opt_int(row.get("done_tick"))
    if f == 1 and dt is not None and 0 <= dt <= 4200:
        return dt * 0.01
    return 42.0


def exact_binomial_two_sided_p(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def stratified_bootstrap_ci(
    values_by_stratum: dict[str, list[float]],
    *,
    seed: int = BOOTSTRAP_SEED,
    n_boot: int = BOOTSTRAP_N,
) -> list[float]:
    n_tot = sum(len(v) for v in values_by_stratum.values())
    if n_tot == 0:
        return [0.0, 0.0]
    rng = random.Random(seed)
    strata_keys = sorted(values_by_stratum.keys())
    means: list[float] = []
    for _ in range(n_boot):
        s = 0.0
        for sk in strata_keys:
            arr = values_by_stratum[sk]
            m = len(arr)
            for _j in range(m):
                s += arr[rng.randrange(m)]
        means.append(s / n_tot)
    means.sort()
    lo = means[int(0.025 * n_boot)]
    hi = means[min(n_boot - 1, int(0.975 * n_boot))]
    return [round(lo, 4), round(hi, 4)]


def summarize_paired_binary(
    pairs: list[tuple[dict[str, str], dict[str, str]]],
    getter,
    *,
    strata_fn=None,
    n_boot: int = BOOTSTRAP_N,
) -> dict[str, object]:
    both_1 = both_0 = wins = losses = 0
    by_st: dict[str, list[float]] = {}
    for ctrl, cand in pairs:
        bv = getter(ctrl)
        vv = getter(cand)
        if bv == 1 and vv == 1:
            both_1 += 1
        elif bv == 0 and vv == 0:
            both_0 += 1
        elif vv == 1 and bv == 0:
            wins += 1
        else:
            losses += 1
        if strata_fn is not None:
            by_st.setdefault(strata_fn(ctrl, cand), []).append(100.0 * (vv - bv))
    n = len(pairs)
    ctrl_c = both_1 + losses
    cand_c = both_1 + wins
    out: dict[str, object] = dict(
        n_pairs=n,
        control=ctrl_c,
        candidate=cand_c,
        control_rate=round(ctrl_c / n, 6) if n else 0.0,
        candidate_rate=round(cand_c / n, 6) if n else 0.0,
        diff_pp=round(100.0 * (cand_c - ctrl_c) / n, 4) if n else 0.0,
        both_1=both_1,
        both_0=both_0,
        wins=wins,
        losses=losses,
        mcnemar_two_sided_p=round(exact_binomial_two_sided_p(wins, losses), 8),
    )
    if strata_fn is not None:
        out["bootstrap_95ci_pp"] = stratified_bootstrap_ci(by_st, n_boot=n_boot)
    return out


def summarize_paired_time(
    pairs: list[tuple[dict[str, str], dict[str, str]]],
    *,
    strata_fn=None,
    n_boot: int = BOOTSTRAP_N,
) -> dict[str, object]:
    diffs: list[float] = []
    c_times: list[float] = []
    v_times: list[float] = []
    faster = slower = ties = 0
    by_st: dict[str, list[float]] = {}
    for ctrl, cand in pairs:
        bt = _row_time_s(ctrl)
        vt = _row_time_s(cand)
        c_times.append(bt)
        v_times.append(vt)
        d = bt - vt
        diffs.append(d)
        if d > 1e-9:
            faster += 1
        elif d < -1e-9:
            slower += 1
        else:
            ties += 1
        if strata_fn is not None:
            by_st.setdefault(strata_fn(ctrl, cand), []).append(d)
    out: dict[str, object] = dict(
        n_pairs=len(pairs),
        control_mean_s=round(statistics.fmean(c_times), 4) if c_times else 0.0,
        candidate_mean_s=round(statistics.fmean(v_times), 4) if v_times else 0.0,
        mean_saved_s=round(statistics.fmean(diffs), 4) if diffs else 0.0,
        median_saved_s=round(statistics.median(diffs), 4) if diffs else 0.0,
        faster=faster,
        slower=slower,
        ties=ties,
        sign_test_two_sided_p=round(exact_binomial_two_sided_p(faster, slower), 8),
    )
    if strata_fn is not None:
        out["bootstrap_95ci_s"] = stratified_bootstrap_ci(by_st, n_boot=n_boot)
    return out


def partial_bounds(
    planned_blocks: list[str],
    rows_by_block: dict[str, dict[str, dict[str, str]]],
    *,
    ctrl_arm: str,
    cand_arm: str,
    getter,
) -> dict[str, object]:
    n_plan = len(planned_blocks)
    lo_sum = hi_sum = 0
    complete = half_known = half_unknown = unstarted = 0
    for bid in planned_blocks:
        arms = rows_by_block.get(bid, {})
        b = arms.get(ctrl_arm)
        v = arms.get(cand_arm)
        bv = getter(b) if b is not None else None
        vv = getter(v) if v is not None else None
        if b is not None and v is not None and bv is not None and vv is not None:
            complete += 1
            lo_sum += vv - bv
            hi_sum += vv - bv
        elif b is not None or v is not None:
            if (b is not None and bv is None) or (v is not None and vv is None):
                half_unknown += 1
            else:
                half_known += 1
            b_lo, b_hi = (bv, bv) if bv is not None else (0, 1)
            v_lo, v_hi = (vv, vv) if vv is not None else (0, 1)
            lo_sum += v_lo - b_hi
            hi_sum += v_hi - b_lo
        else:
            unstarted += 1
            lo_sum -= 1
            hi_sum += 1
    return dict(
        planned_pairs=n_plan,
        complete_pairs=complete,
        half_pairs_known=half_known,
        half_pairs_unknown=half_unknown,
        unstarted_pairs=unstarted,
        bounds_pairs=[lo_sum, hi_sum],
        bounds_pp=[round(100.0 * lo_sum / n_plan, 4), round(100.0 * hi_sum / n_plan, 4)]
        if n_plan
        else [0.0, 0.0],
    )


def summarize_paired_stage(
    stage: str,
    rows: list[dict[str, str]],
    planned_blocks: list[str],
    *,
    ctrl_arm: str,
    cand_arm: str,
    with_ci: bool = False,
    n_boot: int = BOOTSTRAP_N,
) -> dict[str, object]:
    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in rows:
        by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    complete_pairs = [
        (by_blk[b][ctrl_arm], by_blk[b][cand_arm])
        for b in planned_blocks
        if ctrl_arm in by_blk.get(b, {})
        and cand_arm in by_blk.get(b, {})
        and _row_j(by_blk[b][ctrl_arm]) is not None
        and _row_j(by_blk[b][cand_arm]) is not None
    ]
    strata_fn = (lambda b, _v: f"{b['delay_ms']}_{b['position']}") if with_ci else None
    out: dict[str, object] = dict(
        stage=stage,
        ctrl_arm=ctrl_arm,
        cand_arm=cand_arm,
        n_cells_started=len(rows),
        n_cells_planned=2 * len(planned_blocks),
        complete_pairs=len(complete_pairs),
        safety_stops=sum(int(r["safety_stop"]) for r in rows),
        integrity_faults=sum(int(r["integrity_fault"]) for r in rows),
        false_public_known=sum(
            int(r["false_public"]) for r in rows if _opt_int(r.get("false_public")) is not None
        ),
        false_public_unknown=sum(1 for r in rows if _opt_int(r.get("false_public")) is None),
        wg_retract_unverified=sum(int(r.get("wg_retract_unverified", 0)) for r in rows),
        at42=summarize_paired_binary(
            complete_pairs, lambda r: int(r["at42"]), strata_fn=strata_fn, n_boot=n_boot
        ),
        measured_exit42=summarize_paired_binary(
            complete_pairs, lambda r: int(r["measured_exit42"]), n_boot=n_boot
        ),
        delivered_exit42=summarize_paired_binary(
            complete_pairs, lambda r: int(r["delivered_exit42"]), strata_fn=strata_fn, n_boot=n_boot
        ),
        full_acceptance=summarize_paired_binary(
            complete_pairs, lambda r: int(r["full_acceptance"]), n_boot=n_boot
        ),
        J=summarize_paired_binary(
            complete_pairs, lambda r: int(_row_j(r) or 0), strata_fn=strata_fn, n_boot=n_boot
        ),
        time_cost=summarize_paired_time(complete_pairs, strata_fn=strata_fn, n_boot=n_boot),
        at42_bounds=partial_bounds(
            planned_blocks,
            by_blk,
            ctrl_arm=ctrl_arm,
            cand_arm=cand_arm,
            getter=lambda r: _opt_int(r.get("at42")),
        ),
        J_bounds=partial_bounds(
            planned_blocks, by_blk, ctrl_arm=ctrl_arm, cand_arm=cand_arm, getter=_row_j
        ),
    )
    both_cred = [p for p in complete_pairs if _row_j(p[0]) == 1 and _row_j(p[1]) == 1]
    out["conditional_both_credible_time"] = summarize_paired_time(both_cred, n_boot=n_boot)
    if stage in ("M", "C"):
        out["by_delay"] = {
            f"{d}ms": dict(
                at42=summarize_paired_binary(
                    [p for p in complete_pairs if int(p[0]["delay_ms"]) == d],
                    lambda r: int(r["at42"]),
                    n_boot=n_boot,
                ),
                delivered_exit42=summarize_paired_binary(
                    [p for p in complete_pairs if int(p[0]["delay_ms"]) == d],
                    lambda r: int(r["delivered_exit42"]),
                    n_boot=n_boot,
                ),
                J=summarize_paired_binary(
                    [p for p in complete_pairs if int(p[0]["delay_ms"]) == d],
                    lambda r: int(_row_j(r) or 0),
                    n_boot=n_boot,
                ),
                time_cost=summarize_paired_time(
                    [p for p in complete_pairs if int(p[0]["delay_ms"]) == d], n_boot=n_boot
                ),
            )
            for d in (0, 40)
        }
    if stage == "X":
        out["by_template"] = {
            tmpl: dict(
                at42=summarize_paired_binary(
                    [p for p in complete_pairs if p[0]["template"] == tmpl],
                    lambda r: int(r["at42"]),
                    n_boot=n_boot,
                ),
                delivered_exit42=summarize_paired_binary(
                    [p for p in complete_pairs if p[0]["template"] == tmpl],
                    lambda r: int(r["delivered_exit42"]),
                    n_boot=n_boot,
                ),
                J=summarize_paired_binary(
                    [p for p in complete_pairs if p[0]["template"] == tmpl],
                    lambda r: int(_row_j(r) or 0),
                    n_boot=n_boot,
                ),
                time_cost=summarize_paired_time(
                    [p for p in complete_pairs if p[0]["template"] == tmpl], n_boot=n_boot
                ),
            )
            for tmpl in ("F1", "F2", "F3", "F4", "F6")
        }
    return out


def summarize_stage_y(rows: list[dict[str, str]]) -> dict[str, object]:
    y0 = [r for r in rows if r["arm"] == "Y0"]
    y1 = [r for r in rows if r["arm"] == "Y1"]

    def _signed_vals(sub: list[dict[str, str]], col: str) -> list[float]:
        out = []
        for r in sub:
            v = _opt_float(r.get(col))
            if v is not None:
                out.append(v * int(r["yaw_sign"]))
        return out

    y1_seg1_signed = _signed_vals(y1, "seg1_body_rel_dyaw_rad")
    y1_seg2_signed = _signed_vals(y1, "seg2_body_rel_dyaw_rad")
    y0_seg1_abs = [
        abs(v) for r in y0 if (v := _opt_float(r.get("seg1_body_rel_dyaw_rad"))) is not None
    ]
    y1_ret_abs = [abs(v) for r in y1 if (v := _opt_float(r.get("return_residual_rad"))) is not None]
    y1_lat = [v for r in y1 if (v := _opt_float(r.get("seg1_lat_drift_mm"))) is not None]
    y0_lat = [v for r in y0 if (v := _opt_float(r.get("seg1_lat_drift_mm"))) is not None]
    y1_onset = [v for r in y1 if (v := _opt_float(r.get("seg1_onset_delay_ms"))) is not None]

    return dict(
        stage="Y",
        non_g1_diagnostic=True,
        n_cells=len(rows),
        safety_stops=sum(int(r["safety_stop"]) for r in rows),
        integrity_faults=sum(int(r["integrity_fault"]) for r in rows),
        completed_diagnostic=sum(1 for r in rows if r["final_phase"] == "DONE_DIAGNOSTIC"),
        y1_seg1_ref_matched=sum(int(r["seg1_ref_matches"]) for r in y1),
        y1_seg2_ref_matched=sum(int(r["seg2_ref_matches"]) for r in y1),
        y1_signed_seg1_mean_rad=round(statistics.fmean(y1_seg1_signed), 5)
        if y1_seg1_signed
        else None,
        y1_signed_seg1_min_rad=round(min(y1_seg1_signed), 5) if y1_seg1_signed else None,
        y1_signed_seg1_max_rad=round(max(y1_seg1_signed), 5) if y1_seg1_signed else None,
        y1_signed_seg2_mean_rad=round(statistics.fmean(y1_seg2_signed), 5)
        if y1_seg2_signed
        else None,
        y0_abs_seg1_max_rad=round(max(y0_seg1_abs), 5) if y0_seg1_abs else None,
        y1_return_residual_abs_max_rad=round(max(y1_ret_abs), 5) if y1_ret_abs else None,
        y1_lat_drift_max_mm=round(max(y1_lat), 3) if y1_lat else None,
        y0_lat_drift_max_mm=round(max(y0_lat), 3) if y0_lat else None,
        y1_onset_delay_med_ms=round(statistics.median(y1_onset), 1) if y1_onset else None,
        min_nose_a_raw_mm=min(
            (v for r in rows if (v := _opt_float(r.get("min_nose_a_raw_mm"))) is not None),
            default=None,
        ),
        min_wrist_a_mm=min(
            (v for r in rows if (v := _opt_float(r.get("min_wrist_a_mm"))) is not None),
            default=None,
        ),
    )


def recount_available(ledgers_dir: Path = LEDGERS_DIR, *, n_boot: int = BOOTSTRAP_N) -> dict:
    blocks = _load_csv(BLOCKS_PATH)
    out: dict[str, object] = dict(
        blocks_sha256=hashlib.sha256(BLOCKS_PATH.read_bytes()).hexdigest(),
    )
    yp = ledgers_dir / "Y.csv"
    if yp.is_file():
        out["stage_y"] = summarize_stage_y(_load_csv(yp))
    for st, fname, ctrl, cand, with_ci in (
        ("S", "S_v1.csv", "V", "R", False),
        ("S2", "S2.csv", "V", "R2", False),
        ("M", "M.csv", "V", "R2", True),
        ("C", "C.csv", "B", "R2", True),
        ("X", "X.csv", "B", "R2", False),
    ):
        lp = ledgers_dir / fname
        if lp.is_file():
            planned = [b["block_id"] for b in blocks if b["stage"] == st]
            out[f"stage_{st.lower()}"] = summarize_paired_stage(
                st,
                _load_csv(lp),
                planned,
                ctrl_arm=ctrl,
                cand_arm=cand,
                with_ci=with_ci,
                n_boot=n_boot,
            )
    if "stage_c" in out and "stage_x" in out:
        sc = out["stage_c"]
        sx = out["stage_x"]
        at_diffs = [sc["at42"]["diff_pp"]] + [
            sx["by_template"][t]["at42"]["diff_pp"] for t in ("F1", "F2", "F3", "F4", "F6")
        ]
        j_diffs = [sc["J"]["diff_pp"]] + [
            sx["by_template"][t]["J"]["diff_pp"] for t in ("F1", "F2", "F3", "F4", "F6")
        ]
        out["descriptive_six_template_equal_weight"] = dict(
            at42_mean_diff_pp=round(sum(at_diffs) / 6.0, 4),
            J_mean_diff_pp=round(sum(j_diffs) / 6.0, 4),
            note="Descriptive only; never pooled with primary Stage C test.",
        )
    return out


if __name__ == "__main__":
    print(json.dumps(recount_available(), indent=2, sort_keys=True))
