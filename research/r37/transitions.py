"""Check the first post-arrival physical signal, and every refusal or verification.

Export actual measured states only. No new action, alternative control, or future
sample enters the historical decision. The interval after that decision is
reported separately as subsequent evidence.
"""

import argparse
import math
from pathlib import Path

import numpy as np

from research.r36_j1_results import measure
from research.r36_j1_results.mechanisms import image_clock

from .records import REPORT, check, csvfile, data, sha


def records(folder, c):
    r = data(folder / "record.json")
    _, views = image_clock(folder, r, c["vision_seed"])
    x = measure.states(folder)[c["origin_step"] :][:21000]
    trace = r["policy"]["trace"]
    points = []
    for (a, name), (b, next_phase) in zip(trace, trace[1:], strict=False):
        if name == "CHECK_ALIGN_B":
            points.append((b, "alignment", next_phase, a))
    for d in r["policy"]["decisions"]:
        if d["point"] in ("refusal", "verify", "D3_recover_b", "D3_recover_a"):
            points.append((d["tick"], d["point"], d["choice"], None))
    for t, label, action, entered in sorted(points):
        j = 5 * t
        if j >= len(x):
            continue
        row = views[t]
        v = r["vision"][t]
        actual = x[j]
        z = actual[51] * 1000
        width = 500 * (row[24] + row[25])
        body = row[44]
        valid = 9 <= width <= 26 and body > 0.2
        check((row[36] == 3) == valid, "proxy reconstruction")
        active = next(g for k, g in reversed(measure.goals(c["template"])) if k <= j)
        true_xy = 1000 * math.dist(actual[49:51], active)
        claim_xy = 1000 * math.dist(row[30:32], active)
        drop = row[36] == 0 or row[32] < 0.555
        if label == "alignment":
            check(row[45] >= 55 and drop == (action == "RECOVER_WAIT_DROP"), "drop gate mismatch")
        future = x[j:]
        uninterrupted = (future[:, 59] == 3) & (future[:, 61] == 0) & (future[:, 51] >= 0.580)
        until = measure.first(~uninterrupted)
        # One local diagnostic: would a median of the last five distinct images
        # put this same parcel inside 15 mm? No repeated exposure is counted.
        obs = {}
        for k in range(t, max(-1, t - 18), -1):
            if k in views and (q := r["vision"][k]["source_tick"]) not in obs:
                obs[q] = views[k][30:33]
                if len(obs) == 5:
                    break
        smooth = (
            1000 * math.dist(np.median(list(obs.values()), axis=0)[:2], active)
            if len(obs) == 5
            else None
        )
        yield dict(
            order=c["order"],
            block_id=c["block_id"],
            arm=c["arm"],
            tick=t,
            point=label,
            action=action,
            entered=entered,
            source_tick=v["source_tick"],
            visible_xy_mm=claim_xy,
            median_five_xy_mm=smooth,
            actual_xy_mm=true_xy,
            visible_z_mm=1000 * row[32],
            actual_z_mm=float(z),
            visible_pad=int(row[36]),
            actual_pad=int(actual[59]),
            visible_support=int(row[37]),
            actual_support=int(actual[61]),
            mean_jaw_mm=width,
            force_N=body,
            true_held=bool(uninterrupted[0]),
            held_continuous_ms=2 * (len(future) if until is None else until),
            held_to_cutoff=until is None,
            dual_through_end=bool((future[:, 59] == 3).all()),
            unsupported_through_end=bool((future[:, 61] == 0).all()),
            last_z_mm=1000 * float(future[-1, 51]),
            cutoff_ms=2 * len(x),
        )


def export(stage, report, dest):
    root = Path.home() / "rua-experiments" / ("r37-progress-20261229-v1-" + stage)
    meta = data(report / stage / "stage.json")
    check(meta["complete"] and sha(root / "batch-seal.json") == meta["batch"], "unsealed results")
    files = data(root / "batch-seal.json")["files"]
    check(sha(root / "assigned.json") == files["assigned.json"], "wrong allocation")
    result = []
    for c in data(root / "assigned.json"):
        folder = root / c["run_id"]
        for name in ("states.bin", "feed.bin", "record.json"):
            check(sha(folder / name) == files[folder.name + "/" + name], "source mismatch")
        result.extend(records(folder, c))
    csvfile(dest, result, columns=None if result else ["order", "point", "tick", "action"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("D", "V"))
    cli.add_argument("dest", type=Path)
    cli.add_argument("--reports", type=Path, default=REPORT)
    opt = cli.parse_args()
    export(opt.stage, opt.reports, opt.dest)
