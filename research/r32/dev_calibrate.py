"""Dev-only calibration & physics sanity batch (strictly disjoint from confirmation seeds)."""

from __future__ import annotations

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


def make_dev_s1() -> list[dict]:
    base_pub = dict(
        d1=[0.045, 0.032, -0.035],
        d2=[0.040, -0.035, 0.025],
        d3=[0.000, 0.000, 0.015],
        tol_mm=4.0,
        t_handoff=850,
        t_stage2_end=1400,
        t_end=1850,
        max_moves=18,
    )
    specs = [
        # 1. Nominal
        dict(
            id="dev1_nom",
            family="S1_nominal",
            phase=0,
            shift=-18,
            duration_ticks=1900,
            unrecoverable=False,
            disturbances=[],
            public_task=dict(base_pub),
        ),
        # 2. Impulsive Base Push (-Y direction, 48N x 250ms during S1 hold)
        dict(
            id="dev1_push",
            family="S1_base_push",
            phase=1,
            shift=12,
            duration_ticks=1900,
            unrecoverable=False,
            disturbances=["WRENCH 2600 2725 base_link 0.0 -36.0 0.0 0.0 0.0 0.0"],
            public_task=dict(base_pub),
        ),
        # 3. Persistent unmodeled arm payload wrench (-3.5 N Z + 1.0 N Y on x5_link6 across S1 hold + S2)
        dict(
            id="dev1_wrench",
            family="S1_arm_wrench",
            phase=2,
            shift=-8,
            duration_ticks=1900,
            unrecoverable=False,
            disturbances=["WRENCH 2200 7200 x5_link6 0.6 1.0 -3.8 0.0 0.0 0.0"],
            public_task=dict(base_pub),
        ),
        # 4. Mid-flight Target Shift + Stale-generation probe (tight S2 deadline so no-cancel runs out of time!)
        dict(
            id="dev1_shift",
            family="S1_target_shift",
            phase=3,
            shift=16,
            duration_ticks=1850,
            unrecoverable=False,
            disturbances=[],
            public_task=dict(
                base_pub,
                d2=[0.045, 0.055, -0.030],
                d2_new=[0.040, -0.055, 0.030],
                target_shift_tick=895,
                inject_stale_probe=True,
                t_handoff=850,
                t_stage2_end=1350,
                t_end=1800,
            ),
        ),
        # 5. Transient Stale Observation during S1 recovery right after a base push!
        dict(
            id="dev1_stale",
            family="S1_obs_stale",
            phase=0,
            shift=24,
            duration_ticks=1900,
            unrecoverable=False,
            disturbances=[
                "WRENCH 2500 2625 base_link 0.0 32.0 0.0 0.0 0.0 0.0",
                "STALE 2480 3550",
            ],
            public_task=dict(base_pub),
        ),
        # 6. Unrecoverable Negative Control: huge sustained lateral/downward wrench right through handoff!
        dict(
            id="dev1_unrec",
            family="S1_unrecoverable",
            phase=1,
            shift=-24,
            duration_ticks=1900,
            unrecoverable=True,
            disturbances=["WRENCH 3900 4500 x5_link6 0.0 -10.0 -14.0 0.0 0.0 0.0"],
            public_task=dict(base_pub),
        ),
    ]
    return specs


def make_dev_s2() -> list[dict]:
    specs = [
        # 1. Nominal tabletop pick-lift-transport-place
        dict(
            id="dev2_nom",
            family="S2_nominal",
            phase=0,
            shift=-14,
            duration_ticks=2450,
            init_grip=0.042,
            unrecoverable=False,
            disturbances=["CUBE_INIT 0.422 0.015 0.522"],
            public_task=dict(place_xy=[0.422, 0.085], t_end=2400, max_moves=32, max_recoveries=2),
        ),
        # 2. Pre-grasp object bump (cube nudged +30 mm in Y at tick 180 = step 900 during pregrasp!)
        dict(
            id="dev2_offset",
            family="S2_obj_offset",
            phase=1,
            shift=10,
            duration_ticks=2450,
            init_grip=0.042,
            unrecoverable=False,
            disturbances=[
                "CUBE_INIT 0.420 0.005 0.522",
                "WRENCH 900 945 target_cube 0.0 0.85 0.0 0.0 0.0 0.0",
            ],
            public_task=dict(place_xy=[0.420, 0.090], t_end=2400, max_moves=32, max_recoveries=2),
        ),
        # 3. Mid-lift physical grasp slip (GRIP_SLIP opens gripper during lift at steps 3050..3250, cube drops on table!)
        dict(
            id="dev2_slip",
            family="S2_grasp_slip",
            phase=2,
            shift=-6,
            duration_ticks=2550,
            init_grip=0.042,
            unrecoverable=False,
            disturbances=[
                "CUBE_INIT 0.420 0.020 0.522",
                "GRIP_SLIP 3100 3300 0.040",
                "WRENCH 3120 3155 target_cube 0.0 -0.45 0.0 0.0 0.0 0.0",
            ],
            public_task=dict(place_xy=[0.420, 0.090], t_end=2500, max_moves=34, max_recoveries=2),
        ),
        # 4. Quadruped base push during approach/transport (45N lateral push on base_link!)
        dict(
            id="dev2_push",
            family="S2_base_push",
            phase=3,
            shift=14,
            duration_ticks=2450,
            init_grip=0.042,
            unrecoverable=False,
            disturbances=[
                "CUBE_INIT 0.420 0.015 0.522",
                "WRENCH 1500 1640 base_link 0.0 -34.0 0.0 0.0 0.0 0.0",
                "WRENCH 4200 4340 base_link 0.0 32.0 0.0 0.0 0.0 0.0",
            ],
            public_task=dict(place_xy=[0.420, 0.085], t_end=2400, max_moves=32, max_recoveries=2),
        ),
        # 5. Post-release placement nudge (cube bumped ~35 mm out of goal zone right after release!)
        dict(
            id="dev2_post",
            family="S2_post_release_nudge",
            phase=0,
            shift=20,
            duration_ticks=2650,
            init_grip=0.042,
            unrecoverable=False,
            disturbances=[
                "CUBE_INIT 0.420 0.010 0.522",
                "WRENCH 5720 5775 target_cube 0.0 -0.95 0.0 0.0 0.0 0.0",
            ],
            public_task=dict(place_xy=[0.420, 0.085], t_end=2600, max_moves=36, max_recoveries=2),
        ),
        # 6. Negative Control: Unrecoverable knock-off-table (cube knocked off front edge onto floor!)
        dict(
            id="dev2_unrec",
            family="S2_knockoff_unrecoverable",
            phase=1,
            shift=-20,
            duration_ticks=2450,
            init_grip=0.042,
            unrecoverable=True,
            disturbances=[
                "CUBE_INIT 0.412 0.020 0.522",
                "WRENCH 850 930 target_cube -2.8 0.0 0.2 0.0 0.0 0.0",
            ],
            public_task=dict(place_xy=[0.420, 0.085], t_end=2400, max_moves=32, max_recoveries=2),
        ),
    ]
    return specs


def _worker(job: tuple[int, str, dict, str]) -> dict:
    jidx, suite, sc, arm = job
    if jidx == 1:
        time.sleep(2.0)
    sc_copy = dict(sc, arm=arm)
    dev_root = OUT_ROOT / f"dev_{suite.lower()}"
    run_dir = dev_root / f"{sc['id']}_{arm}"
    if suite == "S1":
        run_cold_episode(run_dir, sc_copy, SCENE_EMPTY, Suite1Controller, PRECOMP_CACHE)
        return evaluate_suite1(run_dir)
    else:
        run_cold_episode(run_dir, sc_copy, SCENE_TABLE, Suite2Controller, PRECOMP_CACHE)
        return evaluate_suite2(run_dir)


def main():
    verify_frozen_integrity()
    jobs = []
    jidx = 0
    for sc in make_dev_s1():
        for arm in ALL_ARMS:
            jobs.append((jidx, "S1", sc, arm))
            jidx += 1
    for sc in make_dev_s2():
        for arm in ALL_ARMS:
            jobs.append((jidx, "S2", sc, arm))
            jidx += 1

    t0 = time.monotonic()
    print(f"Launching {len(jobs)} dev calibration episodes (2 parallel workers)...", flush=True)
    results = []
    with ProcessPoolExecutor(max_workers=2) as pool:
        futs = {pool.submit(_worker, j): j for j in jobs}
        for i, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            if i % 12 == 0 or i == len(jobs):
                print(f"  progress {i}/{len(jobs)} ({time.monotonic() - t0:.1f}s)", flush=True)

    results.sort(key=lambda r: (r["suite"], r["id"], ALL_ARMS.index(r["arm"])))
    (OUT_ROOT / "dev_results.json").write_text(json.dumps(results, indent=2))

    for suite in ("S1", "S2"):
        print(f"\n================ DEV SUMMARY {suite} ================")
        sub = [r for r in results if r["suite"] == suite]
        fams = list(dict.fromkeys(r["family"] for r in sub))
        hdr = f"{'Family':26s} | " + " ".join(f"{a[:7]:>7s}" for a in ALL_ARMS)
        print(hdr)
        print("-" * len(hdr))
        for fam in fams:
            cells = []
            for arm in ALL_ARMS:
                r = next(x for x in sub if x["family"] == fam and x["arm"] == arm)
                if not r["safety_clean"]:
                    tag = "SAFE!!"
                elif r["false_success"]:
                    tag = "FALSE*"
                elif r["physical_clean"]:
                    tag = "PASS"
                elif r["safe_refusal"]:
                    tag = "REF_OK"
                else:
                    tag = "FAIL"
                cells.append(f"{tag:>7s}")
            print(f"{fam:26s} | " + " ".join(cells))
        print(f"Max solve_ms across {suite}: {max(r['max_solve_ms'] for r in sub):.2f} ms")


if __name__ == "__main__":
    main()
