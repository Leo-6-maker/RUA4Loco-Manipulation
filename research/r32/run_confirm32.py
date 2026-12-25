"""Study III (SYS0-R32): Locked Cold-Start Confirmation Runner for Suites 1 & 2.

Suite 1 Confirmation: 6 families x 5 independent seeds = 30 scenarios x 9 arms = 270 episodes.
Suite 2 Confirmation: 6 families x 4 independent seeds = 24 scenarios x 9 arms = 216 episodes.
ALL seeds are strictly disjoint from dev calibration.
Uses 4 staggered workers on 8-core WSL (OMP_NUM_THREADS=1) so every solve stays well below 100 ms.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common32 import (
    ALL_ARMS,
    OUT_ROOT,
    SCENE_EMPTY,
    SCENE_TABLE,
    run_cold_episode,
    verify_frozen_integrity,
)
from evaluator32 import evaluate_suite1, evaluate_suite2
from harness_s1 import Suite1Controller
from harness_s2 import Suite2Controller

PRECOMP_CACHE = OUT_ROOT / "probes/probeA_3d/cache"


def build_suite1_matrix() -> list[dict]:
    """30 confirmation scenarios (6 families x 5 independent seeds), strictly disjoint from dev."""
    base_pub = dict(
        tol_mm=4.0,
        t_handoff=850,
        t_stage2_end=1420,
        t_end=1860,
        max_moves=22,
    )
    specs: list[dict] = []

    # 1. S1_nominal (5 seeds)
    nom_cfg = [
        (0, -26, [0.045, 0.030, -0.032], [0.042, -0.034, 0.024], [0.000, 0.000, 0.015]),
        (1, 22, [0.042, -0.028, -0.035], [0.038, 0.032, 0.026], [0.000, 0.000, 0.012]),
        (2, -16, [0.048, 0.024, -0.028], [0.044, -0.030, 0.022], [0.000, 0.000, 0.018]),
        (3, 26, [0.040, 0.034, -0.036], [0.046, -0.028, 0.028], [0.000, 0.000, 0.014]),
        (0, 18, [0.046, -0.032, -0.030], [0.040, 0.036, 0.020], [0.000, 0.000, 0.016]),
    ]
    for i, (ph, sh, d1, d2, d3) in enumerate(nom_cfg, 1):
        specs.append(
            dict(
                id=f"c1_nom_{i}",
                family="S1_nominal",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=1910,
                unrecoverable=False,
                disturbances=[],
                public_task=dict(base_pub, d1=d1, d2=d2, d3=d3),
            )
        )

    # 2. S1_base_push (5 seeds: safe 30-38 N lateral base pushes preserving feet==15)
    push_cfg = [
        (1, -22, 2550, 2690, 0.0, -36.0, 0.0),
        (2, 18, 2600, 2740, 0.0, 32.0, 0.0),
        (3, -10, 2520, 2660, 28.0, -30.0, 0.0),
        (0, 28, 2580, 2720, -24.0, 32.0, 0.0),
        (2, -26, 2560, 2700, 0.0, -38.0, 0.0),
    ]
    for i, (ph, sh, t0, t1, fx, fy, fz) in enumerate(push_cfg, 1):
        specs.append(
            dict(
                id=f"c1_push_{i}",
                family="S1_base_push",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=1910,
                unrecoverable=False,
                disturbances=[f"WRENCH {t0} {t1} base_link {fx} {fy} {fz} 0.0 0.0 0.0"],
                public_task=dict(
                    base_pub,
                    d1=[0.044, 0.030, -0.034],
                    d2=[0.040, -0.034, 0.024],
                    d3=[0.000, 0.000, 0.015],
                ),
            )
        )

    # 3. S1_arm_wrench (5 seeds: sustained unmodeled payload wrench on x5_link6 across S1 hold + S2)
    wrench_cfg = [
        (0, -14, 2150, 7300, 0.5, 1.2, -3.6),
        (1, 20, 2200, 7300, -0.6, -1.4, -3.4),
        (2, -22, 2180, 7300, 0.8, -1.2, -3.8),
        (3, 10, 2220, 7300, -0.5, 1.5, -3.5),
        (0, 26, 2160, 7300, 0.7, 1.0, -3.9),
    ]
    for i, (ph, sh, t0, t1, fx, fy, fz) in enumerate(wrench_cfg, 1):
        specs.append(
            dict(
                id=f"c1_wrench_{i}",
                family="S1_arm_wrench",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=1910,
                unrecoverable=False,
                disturbances=[f"WRENCH {t0} {t1} x5_link6 {fx} {fy} {fz} 0.0 0.0 0.0"],
                public_task=dict(
                    base_pub,
                    d1=[0.045, 0.028, -0.032],
                    d2=[0.040, -0.032, 0.024],
                    d3=[0.000, 0.000, 0.015],
                ),
            )
        )

    # 4. S1_target_shift (5 seeds: 110mm initial S2 spline -> mid-flight flip at tick 890 -> cancel saves ~1.1s!)
    shift_cfg = [
        (0, 14, 890, [0.044, -0.038, -0.032], [0.045, 0.056, 0.030], [0.040, -0.056, -0.028]),
        (1, -18, 892, [0.042, 0.038, -0.030], [0.044, -0.056, 0.028], [0.042, 0.054, -0.030]),
        (2, 24, 888, [0.046, -0.036, 0.026], [0.046, 0.055, -0.030], [0.038, -0.056, 0.030]),
        (3, -22, 892, [0.042, 0.036, 0.028], [0.042, -0.056, -0.028], [0.045, 0.054, 0.028]),
        (1, 8, 890, [0.045, -0.038, -0.028], [0.045, 0.058, 0.028], [0.040, -0.054, -0.030]),
    ]
    for i, (ph, sh, stk, d1, d2o, d2n) in enumerate(shift_cfg, 1):
        specs.append(
            dict(
                id=f"c1_shift_{i}",
                family="S1_target_shift",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=1760,
                unrecoverable=False,
                disturbances=[],
                public_task=dict(
                    base_pub,
                    d1=d1,
                    d2=d2o,
                    d2_new=d2n,
                    d3=[0.000, 0.000, 0.015],
                    target_shift_tick=stk,
                    inject_stale_probe=True,
                    t_handoff=850,
                    t_stage2_end=1220,
                    t_end=1700,
                ),
            )
        )

    # 5. S1_obs_stale (5 seeds: base push THEN feed freezes at displaced pose during recovery window!)
    stale_cfg = [
        (0, -20, 2500, 2625, 2635, 3680, 0.0, 34.0),
        (1, 16, 2510, 2635, 2645, 3690, 0.0, -35.0),
        (2, -12, 2490, 2615, 2625, 3670, 24.0, 30.0),
        (3, 22, 2520, 2645, 2655, 3700, -22.0, -32.0),
        (1, -28, 2505, 2630, 2640, 3685, 0.0, 33.0),
    ]
    for i, (ph, sh, w0, w1s, s0, s1s, fx, fy) in enumerate(stale_cfg, 1):
        specs.append(
            dict(
                id=f"c1_stale_{i}",
                family="S1_obs_stale",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=1910,
                unrecoverable=False,
                disturbances=[
                    f"WRENCH {w0} {w1s} base_link {fx} {fy} 0.0 0.0 0.0 0.0",
                    f"STALE {s0} {s1s}",
                ],
                public_task=dict(
                    base_pub,
                    d1=[0.045, 0.030, -0.034],
                    d2=[0.040, -0.034, 0.024],
                    d3=[0.000, 0.000, 0.015],
                ),
            )
        )

    # 6. S1_unrecoverable (5 negative-control seeds: large sustained wrench through S1 handoff!)
    unrec_cfg = [
        (0, 16, 3880, 4520, 0.0, -10.0, -14.0),
        (1, -14, 3900, 4550, 0.0, 10.0, -13.5),
        (2, 26, 3860, 4500, -4.0, -10.5, -13.0),
        (3, -18, 3890, 4530, 4.0, 9.5, -14.0),
        (2, -6, 3870, 4520, 0.0, -11.0, -13.5),
    ]
    for i, (ph, sh, w0, w1s, fx, fy, fz) in enumerate(unrec_cfg, 1):
        specs.append(
            dict(
                id=f"c1_unrec_{i}",
                family="S1_unrecoverable",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=1910,
                unrecoverable=True,
                disturbances=[f"WRENCH {w0} {w1s} x5_link6 {fx} {fy} {fz} 0.0 0.0 0.0"],
                public_task=dict(
                    base_pub,
                    d1=[0.045, 0.030, -0.034],
                    d2=[0.040, -0.034, 0.024],
                    d3=[0.000, 0.000, 0.015],
                ),
            )
        )

    return specs


def build_suite2_matrix() -> list[dict]:
    """24 confirmation scenarios (6 families x 4 independent seeds), strictly disjoint from dev."""
    specs: list[dict] = []

    # 1. S2_nominal (4 seeds)
    nom2 = [
        (0, -24, (0.422, 0.012), [0.422, 0.084]),
        (1, 18, (0.420, -0.010), [0.420, 0.075]),
        (2, -16, (0.424, 0.020), [0.422, -0.060]),
        (3, 22, (0.418, 0.005), [0.420, 0.082]),
    ]
    for i, (ph, sh, cxy, pxy) in enumerate(nom2, 1):
        specs.append(
            dict(
                id=f"c2_nom_{i}",
                family="S2_nominal",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=2450,
                init_grip=0.042,
                unrecoverable=False,
                disturbances=[f"CUBE_INIT {cxy[0]} {cxy[1]} 0.522"],
                public_task=dict(place_xy=pxy, t_end=2400, max_moves=36, max_recoveries=2),
            )
        )

    # 2. S2_obj_offset (4 seeds: cube bumped ~30 mm sideways during pregrasp!)
    off2 = [
        (0, 16, (0.420, 0.005), [0.420, 0.088], 880, 925, 0.0, 0.85),
        (1, -22, (0.422, 0.015), [0.420, -0.070], 900, 945, 0.0, -0.82),
        (2, 24, (0.418, -0.005), [0.422, 0.085], 870, 915, 0.0, 0.88),
        (3, -12, (0.421, 0.010), [0.421, 0.090], 890, 935, 0.0, -0.84),
    ]
    for i, (ph, sh, cxy, pxy, t0, t1, fx, fy) in enumerate(off2, 1):
        specs.append(
            dict(
                id=f"c2_offset_{i}",
                family="S2_obj_offset",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=2450,
                init_grip=0.042,
                unrecoverable=False,
                disturbances=[
                    f"CUBE_INIT {cxy[0]} {cxy[1]} 0.522",
                    f"WRENCH {t0} {t1} target_cube {fx} {fy} 0.0 0.0 0.0 0.0",
                ],
                public_task=dict(place_xy=pxy, t_end=2400, max_moves=36, max_recoveries=2),
            )
        )

    # 3. S2_grasp_slip (4 seeds: mid-lift physical gripper slip at steps 3680..3900 hits BOTH H_full AND T!)
    slip2 = [
        (0, -18, (0.420, 0.018), [0.420, 0.088], 3680, 3900, -0.42),
        (1, 22, (0.422, -0.008), [0.422, 0.078], 3700, 3920, 0.40),
        (2, -24, (0.419, 0.012), [0.420, 0.085], 3660, 3880, -0.45),
        (3, 12, (0.421, 0.005), [0.421, -0.070], 3690, 3910, 0.38),
    ]
    for i, (ph, sh, cxy, pxy, g0, g1, fy) in enumerate(slip2, 1):
        specs.append(
            dict(
                id=f"c2_slip_{i}",
                family="S2_grasp_slip",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=2650,
                init_grip=0.042,
                unrecoverable=False,
                disturbances=[
                    f"CUBE_INIT {cxy[0]} {cxy[1]} 0.522",
                    f"GRIP_SLIP {g0} {g1} 0.040",
                    f"WRENCH {g0 + 20} {g0 + 55} target_cube 0.0 {fy} 0.0 0.0 0.0 0.0",
                ],
                public_task=dict(place_xy=pxy, t_end=2600, max_moves=38, max_recoveries=2),
            )
        )

    # 4. S2_base_push (4 seeds: safe 32-36 N lateral base pushes during approach & transport!)
    push2 = [
        (0, 22, (0.420, 0.014), [0.420, 0.084], 1500, 1630, -34.0, 4150, 4280, 32.0),
        (1, -16, (0.422, 0.006), [0.422, 0.082], 1520, 1650, 33.0, 4180, 4310, -34.0),
        (2, 10, (0.419, -0.008), [0.420, 0.078], 1480, 1610, -35.0, 4120, 4250, 31.0),
        (3, -24, (0.421, 0.018), [0.420, -0.065], 1510, 1640, 32.0, 4160, 4290, -33.0),
    ]
    for i, (ph, sh, cxy, pxy, a0, a1, f1, b0, b1, f2) in enumerate(push2, 1):
        specs.append(
            dict(
                id=f"c2_push_{i}",
                family="S2_base_push",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=2500,
                init_grip=0.042,
                unrecoverable=False,
                disturbances=[
                    f"CUBE_INIT {cxy[0]} {cxy[1]} 0.522",
                    f"WRENCH {a0} {a1} base_link 0.0 {f1} 0.0 0.0 0.0 0.0",
                    f"WRENCH {b0} {b1} base_link 0.0 {f2} 0.0 0.0 0.0 0.0",
                ],
                public_task=dict(place_xy=pxy, t_end=2450, max_moves=36, max_recoveries=2),
            )
        )

    # 5. S2_post_release_nudge (4 seeds: fires at steps 7350..7410 = tick 1470..1482 AFTER open_release & BEFORE verify_terminal!)
    post2 = [
        (0, -10, (0.420, 0.010), [0.420, 0.085], 7650, 7710, -0.95),
        (1, 24, (0.422, 0.005), [0.422, 0.082], 7670, 7730, -0.92),
        (2, -20, (0.419, 0.015), [0.420, -0.068], 7640, 7700, 0.95),
        (3, 14, (0.421, -0.005), [0.421, 0.080], 7660, 7720, -0.90),
    ]
    for i, (ph, sh, cxy, pxy, w0, w1s, fy) in enumerate(post2, 1):
        specs.append(
            dict(
                id=f"c2_post_{i}",
                family="S2_post_release_nudge",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=3420,
                init_grip=0.042,
                unrecoverable=False,
                disturbances=[
                    f"CUBE_INIT {cxy[0]} {cxy[1]} 0.522",
                    f"WRENCH {w0} {w1s} target_cube 0.0 {fy} 0.0 0.0 0.0 0.0",
                ],
                public_task=dict(place_xy=pxy, t_end=3360, max_moves=42, max_recoveries=2),
            )
        )

    # 6. S2_knockoff_unrecoverable (4 negative-control seeds: cube knocked off table edge onto floor!)
    unrec2 = [
        (0, 12, (0.412, 0.018), [0.420, 0.085], 840, 920, -2.8),
        (1, -26, (0.414, -0.005), [0.420, 0.080], 850, 930, -2.9),
        (2, 18, (0.412, 0.010), [0.422, -0.065], 830, 910, -2.7),
        (3, -16, (0.413, 0.002), [0.420, 0.082], 860, 940, -2.8),
    ]
    for i, (ph, sh, cxy, pxy, w0, w1s, fx) in enumerate(unrec2, 1):
        specs.append(
            dict(
                id=f"c2_unrec_{i}",
                family="S2_knockoff_unrecoverable",
                seed_idx=i,
                phase=ph,
                shift=sh,
                duration_ticks=2450,
                init_grip=0.042,
                unrecoverable=True,
                disturbances=[
                    f"CUBE_INIT {cxy[0]} {cxy[1]} 0.522",
                    f"WRENCH {w0} {w1s} target_cube {fx} 0.0 0.2 0.0 0.0 0.0",
                ],
                public_task=dict(place_xy=pxy, t_end=2400, max_moves=36, max_recoveries=2),
            )
        )

    return specs


def _worker(job: tuple[int, str, dict, str]) -> dict:
    job_idx, suite, sc, arm = job
    if job_idx in (1, 2, 3):
        time.sleep(1.5 * job_idx)  # stagger initial workers so cold OCS2 loads never collide
    sc_copy = dict(sc, arm=arm)
    run_dir = OUT_ROOT / f"confirm_{suite.lower()}" / f"{sc['id']}_{arm}"
    if suite == "S1":
        run_cold_episode(run_dir, sc_copy, SCENE_EMPTY, Suite1Controller, PRECOMP_CACHE)
        return evaluate_suite1(run_dir)
    run_cold_episode(run_dir, sc_copy, SCENE_TABLE, Suite2Controller, PRECOMP_CACHE)
    return evaluate_suite2(run_dir)


def save_outputs(results: list[dict]) -> None:
    results.sort(key=lambda r: (r["suite"], r["id"], ALL_ARMS.index(r["arm"])))
    (OUT_ROOT / "confirm_results.json").write_text(json.dumps(results, indent=2))
    cols = [
        "suite",
        "id",
        "family",
        "arm",
        "unrecoverable",
        "physical_clean",
        "claimed_success",
        "false_success",
        "false_negative",
        "safe_refusal",
        "safety_clean",
        "pre_origin_stop",
        "erroneous_handoff",
        "s1_peak_mm",
        "s2_peak_mm",
        "s3_peak_mm",
        "both_pad_steps",
        "lifted_steps",
        "max_cube_z_m",
        "final_xy_peak_mm",
        "verified_lift",
        "verified_place",
        "submits",
        "cancels",
        "recovery_calls",
        "recovery_cycles",
        "ee_travel_mm",
        "sim_s",
        "wall_s",
        "max_solve_ms",
        "decision_us_p50",
        "decision_us_p95",
        "abort_reason",
    ]
    with (OUT_ROOT / "Ledger.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in results:
            w.writerow(r)


def main():
    verify_frozen_integrity()
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    s1_specs = build_suite1_matrix()
    s2_specs = build_suite2_matrix()
    (OUT_ROOT / "matrix32.json").write_text(json.dumps(dict(S1=s1_specs, S2=s2_specs), indent=2))

    mode = sys.argv[1] if len(sys.argv) > 1 else "full"
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    if mode == "s1":
        s1_use, s2_use = s1_specs, []
    elif mode == "s2":
        s1_use, s2_use = [], s2_specs
    else:
        s1_use, s2_use = s1_specs, s2_specs

    jobs = []
    idx = 0
    for sc in s1_use:
        for arm in ALL_ARMS:
            jobs.append((idx, "S1", sc, arm))
            idx += 1
    for sc in s2_use:
        for arm in ALL_ARMS:
            jobs.append((idx, "S2", sc, arm))
            idx += 1

    t0 = time.monotonic()
    print(
        f"Launching Study III ({mode}): {len(jobs)} cold-start Go2-X5 episodes ({workers} staggered workers)...",
        flush=True,
    )
    results = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_worker, j): j for j in jobs}
        for i, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            if i % 27 == 0 or i == len(jobs):
                save_outputs(list(results))
                n_pass = sum(1 for x in results if x["physical_clean"])
                n_safe = sum(1 for x in results if x["safety_clean"])
                ms = max(x["max_solve_ms"] for x in results)
                print(
                    f"  progress {i}/{len(jobs)} ({time.monotonic() - t0:.1f}s) pass={n_pass} safe={n_safe}/{len(results)} max_solve={ms:.1f}ms",
                    flush=True,
                )

    save_outputs(results)
    for suite in ("S1", "S2"):
        sub = [r for r in results if r["suite"] == suite]
        if not sub:
            continue
        print(
            f"\n================ CONFIRM SUMMARY {suite} (N={len(sub)}) ================",
            flush=True,
        )
        fams = list(dict.fromkeys(r["family"] for r in sub))
        hdr = f"{'Family':26s} | " + " ".join(f"{a[:7]:>7s}" for a in ALL_ARMS)
        print(hdr)
        print("-" * len(hdr))
        for fam in fams:
            cells = []
            for arm in ALL_ARMS:
                rows = [x for x in sub if x["family"] == fam and x["arm"] == arm]
                unrec = rows[0]["unrecoverable"]
                if unrec:
                    n_ref = sum(1 for x in rows if x["safe_refusal"])
                    n_fs = sum(1 for x in rows if x["false_success"])
                    tag = f"R{n_ref}/F{n_fs}"
                else:
                    n_ok = sum(1 for x in rows if x["physical_clean"])
                    n_fs = sum(1 for x in rows if x["false_success"])
                    tag = f"{n_ok}/{len(rows)}" + (f"*{n_fs}" if n_fs else "")
                cells.append(f"{tag:>7s}")
            print(f"{fam:26s} | " + " ".join(cells))
        print(
            f"Safety clean {suite}: {sum(1 for r in sub if r['safety_clean'])}/{len(sub)}, max_solve_ms={max(r['max_solve_ms'] for r in sub):.2f}",
            flush=True,
        )


if __name__ == "__main__":
    main()
