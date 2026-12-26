"""Workstream 4 (SYS0-R33): Study I Installed ROS 2 EETrajectoryManager Expansion (N = 12 prefixes).

Runs strictly SOLO on the exact installed ROS 2 Jazzy EETrajectoryManager + go2_x5_ocs2_node +
isolated MuJoCo consumer (ros29.py), with ALL 10.00 mm ball guards and frozen controller binaries
100% unmodified.

Expands R32's N=4 pilot to N=12 fresh prefixes spanning all 4 RL gait phases x 3 distinct shifts:
  N01=(0,-12), N02=(0,8),  N03=(0,24),
  N04=(1,-28), N05=(1,-8), N06=(1,16),
  N07=(2,-20), N08=(2,4),  N09=(2,28),
  N10=(3,-16), N11=(3,12), N12=(3,36)
across 3 primary policies: P0_r31_arc, P3_joint_T, P3_joint_R (36 strictly solo runs).
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

R33 = Path("/home/leon/projects/rua-sys0-r33-mobile")
R32 = Path("/home/leon/projects/rua-sys0-r32-harness")
P = R33.parent
OUT_DIR = R33 / "outputs/SYS0-R33/installed_n12"

os.environ.update(
    R=str(R32),
    P=str(P),
    Y=str(R32 / "research/r31"),
    O=str(OUT_DIR),
    B=str(P / "rua-sys0-r27-session/outputs/SYS0-R27/c01"),
    P28=str(P / "rua-sys0-r28-owner/outputs/SYS0-R28/c01"),
    P29=str(P / "rua-sys0-r29-goal/outputs/SYS0-R29/c01"),
    P30=str(P / "rua-sys0-r30-stop/outputs/SYS0-R30/c01"),
    W=str(P / "wbc_mujoco_minimal"),
    OMP_NUM_THREADS="1",
    OPENBLAS_NUM_THREADS="1",
)
sys.path.insert(0, str(R32 / "research/r32"))

import run_installed_r32 as r32_inst  # noqa: E402

PREFIXES_N12: list[tuple[str, int, int]] = [
    ("N01", 0, -12),
    ("N02", 0, 8),
    ("N03", 0, 24),
    ("N04", 1, -28),
    ("N05", 1, -8),
    ("N06", 1, 16),
    ("N07", 2, -20),
    ("N08", 2, 4),
    ("N09", 2, 28),
    ("N10", 3, -16),
    ("N11", 3, 12),
    ("N12", 3, 36),
]

POLICIES_N12: list[tuple[str, int, bool]] = [
    ("P0_r31_arc", 1520, False),
    ("P3_joint_T", 2280, True),
    ("P3_joint_R", 2280, True),
]


def exact_mcnemar_p(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bench = r32_inst.bench
    rows: list[dict] = []
    total = len(PREFIXES_N12) * len(POLICIES_N12)
    idx = 0
    t_all = time.monotonic()
    print(
        f"Launching Study I Installed ROS 2 Expansion (N=12, {total} STRICTLY SOLO runs)...",
        flush=True,
    )

    for pid, ph, shift in PREFIXES_N12:
        for policy, ext, two_hop in POLICIES_N12:
            idx += 1
            name = f"{pid}_{policy}"
            d = OUT_DIR / name
            t0 = time.monotonic()
            err = ""
            if not ((d / "events.json").exists() and (d / "paths.json").exists()):
                if d.exists():
                    shutil.rmtree(d)
                bench.root = OUT_DIR
                src = r32_inst.make_ros_source(policy)
                bench.source = lambda s=src: s
                orig_write, orig_island = bench.write, bench.island

                def w(path, x, _ext=ext, _ow=orig_write):
                    if path.name == "scenario.json":
                        x["env"]["EXTEND"] = str(_ext)
                    _ow(path, x)

                def isl(dd, script, slot, program, params, _ext=ext, _oi=orig_island):
                    params["EXTEND"] = str(_ext)
                    return _oi(dd, script, slot, program, params)

                bench.write, bench.island = w, isl
                try:
                    bench.run(name, "A", ph, shift)
                except Exception as exc:
                    err = f"{type(exc).__name__}: {exc}"
                finally:
                    bench.write, bench.island = orig_write, orig_island

            rec = r32_inst.evaluate_run(d, pid, ph, shift, policy, two_hop)
            if err and not rec["error"]:
                rec["error"] = err
            rec["wall_s"] = round(time.monotonic() - t0, 2)
            rows.append(rec)
            (OUT_DIR / "installed_n12_runs.json").write_text(json.dumps(rows, indent=2))
            el = (time.monotonic() - t_all) / 60.0
            print(
                f"[{idx:2d}/{total}] {name:<18} done={int(rec['done'])} clean={int(rec['clean'])} "
                f"s1={rec['first_mm']:.3f} s2={rec['second_mm']:.3f} ori={rec['max_ori_deg']:.2f}deg "
                f"ball={rec.get('max_wp_ball_mm', -1):.2f}mm err={rec['error'][:30]} ({el:.1f}m)",
                flush=True,
            )

    by_pol = {pol: [r for r in rows if r["policy"] == pol] for pol, _, _ in POLICIES_N12}
    pass_counts = {
        pol: {
            "clean": sum(1 for r in rs if r["clean"]),
            "done": sum(1 for r in rs if r["done"]),
            "n": len(rs),
            "s2_mm_clean": [round(r["second_mm"], 3) for r in rs if r["clean"]],
            "max_ori_clean": [round(r["max_ori_deg"], 2) for r in rs if r["clean"]],
        }
        for pol, rs in by_pol.items()
    }

    r_map = {r["prefix"]: bool(r["clean"]) for r in by_pol["P3_joint_R"]}
    p0_map = {r["prefix"]: bool(r["clean"]) for r in by_pol["P0_r31_arc"]}
    t_map = {r["prefix"]: bool(r["clean"]) for r in by_pol["P3_joint_T"]}

    b_p0 = sum(1 for k in r_map if r_map[k] and not p0_map[k])
    c_p0 = sum(1 for k in r_map if (not r_map[k]) and p0_map[k])
    b_t = sum(1 for k in r_map if r_map[k] and not t_map[k])
    c_t = sum(1 for k in r_map if (not r_map[k]) and t_map[k])

    summary = {
        "n_prefixes": len(PREFIXES_N12),
        "n_runs": len(rows),
        "prefixes": PREFIXES_N12,
        "policy_pass_counts": pass_counts,
        "mcnemar_r_vs_p0": {"b": b_p0, "c": c_p0, "p": exact_mcnemar_p(b_p0, c_p0)},
        "mcnemar_r_vs_t": {"b": b_t, "c": c_t, "p": exact_mcnemar_p(b_t, c_t)},
        "mcnemar_p_vs_p0": exact_mcnemar_p(b_p0, c_p0),
        "mcnemar_p_vs_t": exact_mcnemar_p(b_t, c_t),
        "runs": rows,
    }
    (OUT_DIR / "installed_n12_summary.json").write_text(json.dumps(summary, indent=2))
    print("\n=== STUDY I (N=12 INSTALLED ROS 2 MANAGER) SUMMARY ===", flush=True)
    print(json.dumps(pass_counts, indent=2), flush=True)
    print(
        f"McNemar P3_joint_R vs P0_r31_arc: b={b_p0}, c={c_p0}, p={summary['mcnemar_p_vs_p0']:.6f}",
        flush=True,
    )
    print(
        f"McNemar P3_joint_R vs P3_joint_T: b={b_t}, c={c_t}, p={summary['mcnemar_p_vs_t']:.6f}",
        flush=True,
    )


if __name__ == "__main__":
    main()
