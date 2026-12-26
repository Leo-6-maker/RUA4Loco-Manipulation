"""Main 2x2 Equal-Skill Confirmation Runner for SYS0-R34 (256 Oracle + 96 Deployable Cold-Start Runs).

Strictly enforces PROTOCOL34.md:
  - Verifies 10 frozen SHA256 digests + PROTOCOL34.md SHA256 lock before execution.
  - Runs 8 families x 8 fresh disjoint seeds x 4 arms {B0, B1, H0, H1} = 256 oracle episodes
    (--mode oracle, default) OR 8 families x 6 seeds x 2 arms {B1, H1} = 96 deployable obs episodes
    (--mode deployable).
  - 100% resumable: skips episodes whose states.bin + agent_report.json + eval.json already exist.
  - Saves complete Ledger CSV/JSON + paired 2x2 contingency + exact McNemar/Holm + DiD bootstrap summary.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any

import numpy as np
from common34 import (
    OUT_ROOT,
    ROOT,
    SCENE_TWO_STATION,
    ensure_cache_template,
    run_cold_episode,
    sha256_file,
    verify_frozen_integrity,
)
from dev_calibrate34 import ARMS_2X2, R34_FAMILY_SPECS
from evaluator34 import evaluate_r34_episode
from policies34 import EqualSkillDecisionController

CONFIRM_SEEDS: list[tuple[int, int]] = [
    (0, 0),
    (1, 10),
    (2, -12),
    (3, 14),
    (1, -18),
    (0, 20),
    (2, 6),
    (3, -22),
]

PROTOCOL_MD = ROOT / "research/r34/PROTOCOL34.md"
PROTOCOL_SHA = OUT_ROOT / "PROTOCOL34.sha256"


def verify_protocol_lock() -> str:
    actual = sha256_file(PROTOCOL_MD)
    if not PROTOCOL_SHA.exists():
        raise RuntimeError(f"Missing pre-registration lock file: {PROTOCOL_SHA}")
    expected = PROTOCOL_SHA.read_text().strip().split()[0]
    if actual != expected:
        raise RuntimeError(f"PROTOCOL34.md SHA256 mismatch! expected={expected} actual={actual}")
    return actual


def build_confirm_matrix(mode: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if mode == "oracle":
        seeds = CONFIRM_SEEDS
        arms = ARMS_2X2
        prefix = "C34"
    elif mode == "deployable":
        seeds = CONFIRM_SEEDS[:6]
        arms = ["B1", "H1"]
        prefix = "D34"
    else:
        raise ValueError(f"Unknown mode: {mode}")

    for fam, spec in R34_FAMILY_SPECS:
        for s_idx, (phase, shift) in enumerate(seeds):
            for arm in arms:
                out.append(
                    {
                        "id": f"{prefix}_{fam}_s{s_idx}_{arm}",
                        "scenario_key": f"{prefix}_{fam}_s{s_idx}",
                        "family": fam,
                        "seed_idx": s_idx,
                        "phase": phase,
                        "shift": shift,
                        "arm": arm,
                        "obs_mode": mode,
                        "init_grip": 0.044,
                        **spec,
                    }
                )
    return out


def _task_ok(ev: dict[str, Any]) -> bool:
    return bool(ev["refusal_correct"] if ev["expect_refusal"] else ev["physical_success"])


def exact_mcnemar_p(b_wins: int, h_wins: int) -> float:
    n = b_wins + h_wins
    if n == 0:
        return 1.0
    k = min(b_wins, h_wins)
    tail = sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n)
    return min(1.0, 2.0 * tail)


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n)
    return (max(0.0, center - half), min(1.0, center + half))


def holm_adjust(p_map: dict[str, float]) -> dict[str, float]:
    items = sorted(p_map.items(), key=lambda kv: kv[1])
    m = len(items)
    out: dict[str, float] = {}
    prev = 0.0
    for idx, (name, p) in enumerate(items):
        adj = min(1.0, max(prev, p * (m - idx)))
        out[name] = adj
        prev = adj
    return out


def paired_contingency(rows: list[dict[str, Any]], arm_a: str, arm_b: str) -> dict[str, Any]:
    by_key: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        by_key.setdefault(r["scenario_key"], {})[r["arm"]] = r
    both_ok = b_only = a_only = both_fail = 0
    a_only_ids: list[str] = []
    b_only_ids: list[str] = []
    for key in sorted(by_key):
        ra = by_key[key][arm_a]
        rb = by_key[key][arm_b]
        oa = _task_ok(ra)
        ob = _task_ok(rb)
        if oa and ob:
            both_ok += 1
        elif oa and not ob:
            a_only += 1
            a_only_ids.append(key)
        elif (not oa) and ob:
            b_only += 1
            b_only_ids.append(key)
        else:
            both_fail += 1
    n = len(by_key)
    p_val = exact_mcnemar_p(b_only, a_only)
    rate_a = (both_ok + a_only) / max(n, 1)
    rate_b = (both_ok + b_only) / max(n, 1)
    return {
        "contrast": f"{arm_a}_vs_{arm_b}",
        "n_pairs": n,
        "both_ok": both_ok,
        f"{arm_a}_only": a_only,
        f"{arm_b}_only": b_only,
        "both_fail": both_fail,
        f"{arm_a}_rate": round(rate_a, 4),
        f"{arm_b}_rate": round(rate_b, 4),
        "diff_pp": round((rate_a - rate_b) * 100.0, 2),
        "mcnemar_p": p_val,
        f"{arm_a}_only_ids": a_only_ids,
        f"{arm_b}_only_ids": b_only_ids,
    }


def compute_did_bootstrap(rows: list[dict[str, Any]], n_boot: int = 10000) -> dict[str, Any]:
    by_key: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        by_key.setdefault(r["scenario_key"], {})[r["arm"]] = r
    keys = sorted(by_key)
    if not keys or not all(a in by_key[keys[0]] for a in ("B0", "B1", "H0", "H1")):
        return {}
    mat = np.array(
        [[int(_task_ok(by_key[k][a])) for a in ("B0", "B1", "H0", "H1")] for k in keys],
        dtype=np.float64,
    )
    # Skill effect under B, Skill effect under H, Decision effect under G0, Decision effect under G1, DiD
    did_vec = (mat[:, 3] - mat[:, 1]) - (mat[:, 2] - mat[:, 0])
    rng = np.random.default_rng(2026034)
    idx = rng.integers(0, len(keys), size=(n_boot, len(keys)))
    boots = did_vec[idx].mean(axis=1) * 100.0
    skill_b = float((mat[:, 1] - mat[:, 0]).mean() * 100.0)
    skill_h = float((mat[:, 3] - mat[:, 2]).mean() * 100.0)
    dec_g0 = float((mat[:, 2] - mat[:, 0]).mean() * 100.0)
    dec_g1 = float((mat[:, 3] - mat[:, 1]).mean() * 100.0)
    return {
        "skill_under_B_pp": round(skill_b, 2),
        "skill_under_H_pp": round(skill_h, 2),
        "decision_under_G0_pp": round(dec_g0, 2),
        "decision_under_G1_pp": round(dec_g1, 2),
        "did_interaction_pp": round(float(did_vec.mean() * 100.0), 2),
        "did_ci95_pp": [
            round(float(np.percentile(boots, 2.5)), 2),
            round(float(np.percentile(boots, 97.5)), 2),
        ],
    }


def summarize_arm(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    sub = [r for r in rows if r["arm"] == arm]
    rec = [r for r in sub if not r["expect_refusal"]]
    unrec = [r for r in sub if r["expect_refusal"]]
    n_all = len(sub)
    n_rec = len(rec)
    n_unrec = len(unrec)
    ok_all = sum(int(_task_ok(r)) for r in sub)
    ok_rec = sum(int(r["physical_success"]) for r in rec)
    ok_unrec = sum(int(r["refusal_correct"]) for r in unrec)
    fs = sum(int(r["false_success"]) for r in sub)
    fr = sum(int(r["false_refusal"]) for r in rec)
    tsc = sum(int(r["true_success_confirmed"]) for r in rec)
    unrep = sum(int(r["unreported_success"]) for r in rec)
    stops = sum(int(r["safety_stop"]) for r in sub)
    viols = sum(int(r["indep_phys_violation"]) for r in sub)
    ok_rec_rows = [r for r in rec if r["physical_success"]]
    return {
        "arm": arm,
        "n_total": n_all,
        "task_ok": ok_all,
        "task_ok_rate": round(ok_all / max(n_all, 1), 4),
        "task_ok_ci95": [round(x, 4) for x in wilson_ci(ok_all, n_all)],
        "n_recoverable": n_rec,
        "delivery_ok": ok_rec,
        "delivery_rate": round(ok_rec / max(n_rec, 1), 4),
        "delivery_ci95": [round(x, 4) for x in wilson_ci(ok_rec, n_rec)],
        "n_unrecoverable": n_unrec,
        "refusal_ok": ok_unrec,
        "refusal_rate": round(ok_unrec / max(n_unrec, 1), 4),
        "refusal_ci95": [round(x, 4) for x in wilson_ci(ok_unrec, n_unrec)],
        "false_success": fs,
        "false_refusal": fr,
        "true_success_confirmed": tsc,
        "unreported_success": unrep,
        "safety_stops": stops,
        "indep_phys_violations": viols,
        "mean_completion_s_all": round(float(np.mean([r["completion_s"] for r in sub])), 2),
        "mean_completion_s_delivered": round(
            float(np.mean([r["completion_s"] for r in ok_rec_rows])), 2
        )
        if ok_rec_rows
        else 0.0,
        "mean_base_path_m": round(float(np.mean([r["base_path_m"] for r in sub])), 3),
        "mean_recovery_actions": round(float(np.mean([r["recovery_actions"] for r in sub])), 2),
        "mean_inhand_polish": round(float(np.mean([r["inhand_polish_count"] for r in sub])), 2),
        "mean_err_mm_delivered": round(
            float(np.mean([r["final_xy_err_mm"] for r in ok_rec_rows])), 2
        )
        if ok_rec_rows
        else 0.0,
        "min_table_clearance_m": round(float(np.min([r["min_table_clearance_m"] for r in sub])), 4),
    }


def _run_one(args: tuple[str, dict[str, Any]]) -> dict[str, Any]:
    out_sub, sc = args
    rdir = OUT_ROOT / out_sub / sc["id"]
    ev_path = rdir / "eval.json"
    if (
        ev_path.exists()
        and (rdir / "states.bin").exists()
        and (rdir / "agent_report.json").exists()
    ):
        return json.loads(ev_path.read_text())
    run_cold_episode(rdir, sc, SCENE_TWO_STATION, EqualSkillDecisionController)
    ev = evaluate_r34_episode(rdir)
    ev_path.write_text(json.dumps(ev, indent=2))
    return ev


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["oracle", "deployable"], default="oracle")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()

    verify_frozen_integrity()
    proto_sha = verify_protocol_lock()
    ensure_cache_template()

    out_sub = "confirm34_oracle" if args.mode == "oracle" else "confirm34_deployable"
    out_dir = OUT_ROOT / out_sub
    out_dir.mkdir(parents=True, exist_ok=True)
    matrix = build_confirm_matrix(args.mode)

    t0 = time.monotonic()
    print(
        f"[SYS0-R34 {args.mode.upper()}] PROTOCOL34 sha={proto_sha[:12]} | running {len(matrix)} cold-start episodes ({args.workers} workers)...",
        flush=True,
    )

    rows_by_id: dict[str, dict[str, Any]] = {}
    done_n = 0
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(_run_one, (out_sub, sc)): sc["id"] for sc in matrix}
        for fut in as_completed(futs):
            ev = fut.result()
            rows_by_id[ev["id"]] = ev
            done_n += 1
            if done_n % 16 == 0 or done_n == len(matrix):
                dt = time.monotonic() - t0
                ok_so_far = sum(int(_task_ok(r)) for r in rows_by_id.values())
                fs_so_far = sum(int(r["false_success"]) for r in rows_by_id.values())
                safe_so_far = sum(int(r["safety_ok"]) for r in rows_by_id.values())
                print(
                    f"  progress {done_n:3d}/{len(matrix)} ({dt / 60:5.1f}m) | task_ok={ok_so_far}/{done_n} | safe={safe_so_far}/{done_n} | FS={fs_so_far}",
                    flush=True,
                )

    rows = [rows_by_id[sc["id"]] for sc in matrix]
    (out_dir / "ledger.json").write_text(json.dumps(rows, indent=2))
    fieldnames = list(rows[0].keys())
    with (out_dir / "ledger.csv").open("w", newline="") as cf:
        w = csv.DictWriter(cf, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    arms = ARMS_2X2 if args.mode == "oracle" else ["B1", "H1"]
    arm_summaries = {a: summarize_arm(rows, a) for a in arms}
    contrasts: dict[str, Any] = {}
    if args.mode == "oracle":
        pairs = [("H1", "B1"), ("H0", "B0"), ("B1", "B0"), ("H1", "H0")]
    else:
        pairs = [("H1", "B1")]
    for a, b in pairs:
        c = paired_contingency(rows, a, b)
        contrasts[c["contrast"]] = c
    holm = holm_adjust({k: v["mcnemar_p"] for k, v in contrasts.items()})
    for k, adj in holm.items():
        contrasts[k]["mcnemar_p_holm"] = adj

    # Separate recoverable & unrecoverable contrasts for H1 vs B1
    rec_rows = [r for r in rows if not r["expect_refusal"]]
    unrec_rows = [r for r in rows if r["expect_refusal"]]
    sub_contrasts = {
        "H1_vs_B1_recoverable": paired_contingency(rec_rows, "H1", "B1"),
        "H1_vs_B1_unrecoverable": paired_contingency(unrec_rows, "H1", "B1"),
    }
    if args.mode == "oracle":
        sub_contrasts["H0_vs_B0_recoverable"] = paired_contingency(rec_rows, "H0", "B0")
        sub_contrasts["H0_vs_B0_unrecoverable"] = paired_contingency(unrec_rows, "H0", "B0")

    # Per-family breakdown
    per_family: dict[str, dict[str, Any]] = {}
    for fam, _ in R34_FAMILY_SPECS:
        f_rows = [r for r in rows if r["family"] == fam]
        per_family[fam] = {}
        for a in arms:
            fa = [r for r in f_rows if r["arm"] == a]
            per_family[fam][a] = {
                "ok": sum(int(_task_ok(r)) for r in fa),
                "n": len(fa),
                "fs": sum(int(r["false_success"]) for r in fa),
                "fr": sum(int(r["false_refusal"]) for r in fa),
                "safe": sum(int(r["safety_ok"]) for r in fa),
                "mean_t": round(float(np.mean([r["completion_s"] for r in fa])), 2),
                "mean_path": round(float(np.mean([r["base_path_m"] for r in fa])), 2),
            }

    summary = {
        "mode": args.mode,
        "protocol_sha256": proto_sha,
        "n_episodes": len(rows),
        "wall_seconds": round(time.monotonic() - t0, 1),
        "arms": arm_summaries,
        "contrasts": contrasts,
        "sub_contrasts": sub_contrasts,
        "did": compute_did_bootstrap(rows) if args.mode == "oracle" else {},
        "per_family": per_family,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))

    print(
        f"\n=== SYS0-R34 {args.mode.upper()} SUMMARY ({len(rows)} episodes, {summary['wall_seconds'] / 60:.1f} min) ==="
    )
    for a in arms:
        s = arm_summaries[a]
        print(
            f"  {a}: task_ok={s['task_ok']:2d}/{s['n_total']} ({s['task_ok_rate'] * 100:5.1f}%) | "
            f"deliv={s['delivery_ok']:2d}/{s['n_recoverable']} ({s['delivery_rate'] * 100:5.1f}%) | "
            f"ref={s['refusal_ok']:2d}/{s['n_unrecoverable']} ({s['refusal_rate'] * 100:5.1f}%) | "
            f"FS={s['false_success']} FR={s['false_refusal']} stops={s['safety_stops']} viol={s['indep_phys_violations']} | "
            f"t={s['mean_completion_s_all']:4.1f}s path={s['mean_base_path_m']:.2f}m"
        )
    print("\nPaired Contrasts:")
    for k, c in contrasts.items():
        print(
            f"  {k:<12}: diff={c['diff_pp']:+6.2f} pp | both_ok={c['both_ok']} "
            f"A_only={c[k.split('_vs_')[0] + '_only']} B_only={c[k.split('_vs_')[1] + '_only']} both_fail={c['both_fail']} | "
            f"p={c['mcnemar_p']:.5f} p_holm={c['mcnemar_p_holm']:.5f}"
        )
    if summary["did"]:
        print("\nSkill vs Decision DiD:", json.dumps(summary["did"]))


if __name__ == "__main__":
    main()
