"""Independent statistical inference, paired first-divergence audit, and physics cross-checker for SYS0-R32."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

import numpy as np


def exact_mcnemar_p(b: int, c: int) -> float:
    """Exact two-sided McNemar test p-value from discordant pair counts (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def paired_bootstrap_ci(
    diffs: list[int], n_boot: int = 10000, seed: int = 32099
) -> tuple[float, float]:
    """95% percentile bootstrap CI over independent paired scenario outcomes."""
    arr = np.asarray(diffs, dtype=np.float64)
    n = len(arr)
    if n == 0:
        return (0.0, 0.0)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    means = arr[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return (float(lo), float(hi))


def hoeffding_ci(mean_diff: float, n: int) -> tuple[float, float]:
    """Conservative 95% Hoeffding bound for bounded paired differences in [-1, 1]."""
    if n == 0:
        return (-1.0, 1.0)
    half = math.sqrt(2.0 * math.log(40.0) / n)
    return (max(-1.0, mean_diff - half), min(1.0, mean_diff + half))


def summarize_suite(rows: list[dict[str, Any]], arms: list[str]) -> dict[str, Any]:
    """Compute per-arm summary and paired comparisons over independent scenarios."""
    by_id: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        by_id.setdefault(r["id"], {})[r["arm"]] = r
    scenarios = sorted(by_id.keys())
    rec_ids = [sid for sid in scenarios if not by_id[sid][arms[0]]["unrecoverable"]]
    unrec_ids = [sid for sid in scenarios if by_id[sid][arms[0]]["unrecoverable"]]
    fault_rec_ids = [
        sid for sid in rec_ids if not by_id[sid][arms[0]]["family"].endswith("_nominal")
    ]

    arm_stats: dict[str, Any] = {}
    for arm in arms:
        all_r = [by_id[s][arm] for s in scenarios]
        rec_r = [by_id[s][arm] for s in rec_ids]
        unrec_r = [by_id[s][arm] for s in unrec_ids]
        flt_r = [by_id[s][arm] for s in fault_rec_ids]

        arm_stats[arm] = dict(
            n_total=len(all_r),
            n_rec=len(rec_r),
            n_fault_rec=len(flt_r),
            n_unrec=len(unrec_r),
            clean_rec=sum(int(r["physical_clean"]) for r in rec_r),
            clean_rec_rate=round(
                sum(int(r["physical_clean"]) for r in rec_r) / max(1, len(rec_r)), 4
            ),
            clean_fault_rec=sum(int(r["physical_clean"]) for r in flt_r),
            clean_fault_rec_rate=round(
                sum(int(r["physical_clean"]) for r in flt_r) / max(1, len(flt_r)), 4
            ),
            clean_total=sum(int(r["physical_clean"]) for r in all_r),
            false_success=sum(int(r["false_success"]) for r in all_r),
            false_negative=sum(int(r["false_negative"]) for r in all_r),
            safe_refusal_unrec=sum(int(r["safe_refusal"]) for r in unrec_r),
            safe_refusal_rate=round(
                sum(int(r["safe_refusal"]) for r in unrec_r) / max(1, len(unrec_r)), 4
            ),
            erroneous_handoff=sum(int(r.get("erroneous_handoff", 0)) for r in all_r),
            safety_stops=sum(int(not r["safety_clean"]) for r in all_r),
            mean_submits=round(float(np.mean([r["submits"] for r in all_r])), 2),
            mean_cancels=round(float(np.mean([r["cancels"] for r in all_r])), 2),
            mean_recovery_calls=round(
                float(np.mean([r.get("recovery_calls", 0) for r in all_r])), 2
            ),
            mean_ee_travel_mm=round(float(np.mean([r["ee_travel_mm"] for r in all_r])), 1),
            mean_sim_s=round(float(np.mean([r["sim_s"] for r in all_r])), 2),
            median_dec_us=round(float(np.median([r["decision_us_p50"] for r in all_r])), 1),
            max_solve_ms=round(float(max(r["max_solve_ms"] for r in all_r)), 2),
        )

    families = list(dict.fromkeys(by_id[s][arms[0]]["family"] for s in scenarios))
    by_family: dict[str, dict[str, Any]] = {}
    for fam in families:
        f_ids = [s for s in scenarios if by_id[s][arms[0]]["family"] == fam]
        by_family[fam] = {}
        for arm in arms:
            fr = [by_id[s][arm] for s in f_ids]
            by_family[fam][arm] = dict(
                n=len(fr),
                clean=sum(int(r["physical_clean"]) for r in fr),
                false_success=sum(int(r["false_success"]) for r in fr),
                safe_refusal=sum(int(r["safe_refusal"]) for r in fr),
                erroneous_handoff=sum(int(r.get("erroneous_handoff", 0)) for r in fr),
                safety_stops=sum(int(not r["safety_clean"]) for r in fr),
            )

    pairs_to_compare = [
        ("H_full", "K"),
        ("H_full", "T"),
        ("H_full", "F"),
        ("H_full", "V"),
        ("V", "F"),
        ("H_full", "H_no_verify"),
        ("H_full", "H_no_cancel"),
        ("H_full", "H_no_diag"),
        ("H_full", "H_no_replan"),
    ]
    comparisons: dict[str, Any] = {}
    for left, right in pairs_to_compare:
        if left not in arms or right not in arms:
            continue
        both = only_l = only_r = neither = 0
        diffs = []
        for s in rec_ids:
            al = bool(by_id[s][left]["physical_clean"])
            ar = bool(by_id[s][right]["physical_clean"])
            if al and ar:
                both += 1
                diffs.append(0)
            elif al and not ar:
                only_l += 1
                diffs.append(1)
            elif not al and ar:
                only_r += 1
                diffs.append(-1)
            else:
                neither += 1
                diffs.append(0)
        n = len(rec_ids)
        gain = (only_l - only_r) / max(1, n)
        b_lo, b_hi = paired_bootstrap_ci(diffs)
        h_lo, h_hi = hoeffding_ci(gain, n)
        p_val = exact_mcnemar_p(only_l, only_r)

        all_both = all_l = all_r = all_n = 0
        all_diffs = []
        for s in scenarios:
            rl, rr = by_id[s][left], by_id[s][right]
            ok_l = (
                rl["safe_refusal"]
                if rl["unrecoverable"]
                else (rl["physical_clean"] and not rl["false_success"])
            )
            ok_r = (
                rr["safe_refusal"]
                if rr["unrecoverable"]
                else (rr["physical_clean"] and not rr["false_success"])
            )
            if ok_l and ok_r:
                all_both += 1
                all_diffs.append(0)
            elif ok_l and not ok_r:
                all_l += 1
                all_diffs.append(1)
            elif not ok_l and ok_r:
                all_r += 1
                all_diffs.append(-1)
            else:
                all_n += 1
                all_diffs.append(0)
        n_all = len(scenarios)
        all_gain = (all_l - all_r) / max(1, n_all)
        ab_lo, ab_hi = paired_bootstrap_ci(all_diffs)
        all_p = exact_mcnemar_p(all_l, all_r)

        comparisons[f"{left}_vs_{right}"] = dict(
            left=left,
            right=right,
            recoverable=dict(
                n=n,
                both=both,
                only_left=only_l,
                only_right=only_r,
                neither=neither,
                gain=round(gain, 4),
                boot_ci95=[round(b_lo, 4), round(b_hi, 4)],
                hoeffding_ci95=[round(h_lo, 4), round(h_hi, 4)],
                mcnemar_p=round(p_val, 6),
            ),
            all_strict=dict(
                n=n_all,
                both=all_both,
                only_left=all_l,
                only_right=all_r,
                neither=all_n,
                gain=round(all_gain, 4),
                boot_ci95=[round(ab_lo, 4), round(ab_hi, 4)],
                mcnemar_p=round(all_p, 6),
            ),
        )

    return dict(arms=arm_stats, by_family=by_family, comparisons=comparisons)


def audit_prefix_and_divergence(
    suite_dir: Path, sid: str, left_arm: str, right_arm: str
) -> dict[str, Any]:
    """Verify bit-for-bit identical pre-origin physics prefix and find exact first physical divergence."""
    dl = suite_dir / f"{sid}_{left_arm}"
    dr = suite_dir / f"{sid}_{right_arm}"
    sl = np.fromfile(dl / "states.bin", dtype="<f8").reshape(-1, 64)
    sr = np.fromfile(dr / "states.bin", dtype="<f8").reshape(-1, 64)

    with (dl / "markers.csv").open() as f:
        k0_l = next(int(r["step"]) for r in csv.DictReader(f) if r["event"] == "origin")
    with (dr / "markers.csv").open() as f:
        k0_r = next(int(r["step"]) for r in csv.DictReader(f) if r["event"] == "origin")
    assert k0_l == k0_r, f"origin step mismatch {k0_l} != {k0_r}"
    k0 = k0_l

    prefix_exact = bool(np.array_equal(sl[: k0 + 1, :63], sr[: k0 + 1, :63]))
    prefix_max_ee_diff_mm = float(
        np.linalg.norm(sl[: k0 + 1, 15:18] - sr[: k0 + 1, 15:18], axis=1).max() * 1000.0
    )

    n = min(len(sl), len(sr))
    diff_ctrl = np.flatnonzero(np.any(sl[k0:n, 39:49] != sr[k0:n, 39:49], axis=1))
    diff_ee = np.flatnonzero(np.linalg.norm(sl[k0:n, 15:18] - sr[k0:n, 15:18], axis=1) > 1e-6)
    diff_obj = np.flatnonzero(np.linalg.norm(sl[k0:n, 49:52] - sr[k0:n, 49:52], axis=1) > 1e-6)

    return dict(
        id=sid,
        left=left_arm,
        right=right_arm,
        origin_step=k0,
        prefix_exact_bit_for_bit=prefix_exact,
        prefix_max_ee_diff_mm=prefix_max_ee_diff_mm,
        first_ctrl_div_ms=int(diff_ctrl[0] * 2) if len(diff_ctrl) else None,
        first_ee_div_ms=int(diff_ee[0] * 2) if len(diff_ee) else None,
        first_obj_div_ms=int(diff_obj[0] * 2) if len(diff_obj) else None,
    )
