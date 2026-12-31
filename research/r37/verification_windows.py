"""Past and source-time observations for the archived VERIFY_TERMINAL calls.

The independent safety grade controls the outcome. Nothing is reissued, and
the first 350 ms of each wait still belong to the original, unmodified H1.
"""

import argparse
import math
from pathlib import Path

import numpy as np

from research.r36_j1_results.measure import goals, states

from .pickup import sources, through
from .records import REPORT, check, csvfile, rows


def describe(tag, p, bundle, trace, table):
    windows = [
        (a, b) for (a, x), (b, _) in zip(trace, trace[1:], strict=False) if x == "VERIFY_TERMINAL"
    ]
    if not windows:
        return
    cell, record = bundle
    x = states(p)[cell["origin_step"] :]
    views = through(p, bundle, max(t for _, t in windows))
    audit = {r["tick"]: r for r in record["vision"] if not r["protected"]}
    for start, t in windows:
        item = table[tag["cohort"], str(cell["order"]), str(t)]
        check(
            t - start >= 35 and item["point"] in ("D3_recover_b", "verify", "refusal"),
            "not the shared final check",
        )
        j = t * 5
        target = next(z for k, z in reversed(goals(cell["template"])) if k <= j)
        past = {}
        for tick in range(t, start - 1, -1):
            if tick in views and views[tick] is not None:
                source = audit[tick]["source_tick"]
                if source not in past:
                    check(source <= tick <= t, "future capture")
                    past[source] = views[tick]
                if len(past) == 20:
                    break
        check(
            len(past) == 20 and min(past) * 5 >= goals(cell["template"])[-1][0], "misaligned window"
        )
        point = np.array([a[30:32] for a in past.values()])
        speed = np.array([np.linalg.norm(a[33:36]) * 1000 for a in past.values()])
        source_ids = np.array(list(past))
        truth = x[source_ids * 5, 49:51]
        diff = 1000 * np.linalg.norm(point - truth, axis=1)
        visible = 1000 * np.linalg.norm(point - target, axis=1)
        true_now = 1000 * math.dist(x[j, 49:51], target)
        source_truth = 1000 * np.linalg.norm(truth - target, axis=1)
        md = 1000 * math.dist(np.median(point[:5], axis=0), target)
        other = bool(int(views[t][37]) & 4 and views[t][36] == 0 and speed[0] < 15)
        observed = bool(visible[0] <= 15 and other)
        check(
            observed == (item["point"] == "verify")
            and observed == (item["public_pass"] == "1")
            and abs(visible[0] - float(item["visible_xy_mm"])) < 1e-7
            and abs(source_truth[0] - float(item["source_xy_mm"])) < 1e-7
            and abs(true_now - float(item["actual_xy_mm"])) < 1e-7,
            "different observed decision",
        )
        # Preceding physical windows and final grade remain separate. Earlier
        # publications may not have been selected by the asynchronous agent.
        yield dict(
            stage=tag["cohort"],
            order=cell["order"],
            block=cell["block_id"],
            arm=cell["arm"],
            template=tag["template"],
            tick=t,
            entered_tick=start,
            point=item["point"],
            source=int(source_ids[0]),
            lag_ms=10 * (t - int(source_ids[0])),
            xy_mm=visible[0],
            captured_truth_mm=source_truth[0],
            current_truth_mm=true_now,
            radial_delay_term_mm=source_truth[0] - true_now,
            radial_noise_term_mm=visible[0] - source_truth[0],
            image_offset_mm=diff[0],
            alternate_xy5_mm=md,
            observed_pass=observed,
            other_checks_pass=other,
            same_frame_xy5_pass=bool(md <= 15 and other),
            physical_prior_200ms=int(item["cutoff_pass"]),
            oldest_source=int(source_ids[-1]),
            observations_inside_15=int((visible <= 15).sum()),
            last5_inside=int((visible[:5] <= 15).sum()),
            source_truth_max_mm=source_truth.max(),
            source_xy_span_mm=float(1000 * np.linalg.norm(truth - truth[0], axis=1).max()),
            max_published_mm=float(visible.max()),
            speed_now_mm_s=speed[0],
            prior_xy_mm=[round(float(v), 6) for v in visible[::-1]],
            source_ticks=list(map(int, source_ids[::-1])),
        )


def run(destination, report):
    t = {
        (x["stage"], x["order"], x["tick"]): x
        for stage in ("D", "V")
        for x in rows(report / stage / "verification.csv")
    }
    out = []
    for tag, p, b, tr in sources():
        if tag["cohort"] not in ("D", "V"):
            break
        out.extend(describe(tag, p, b, tr, t))
    check(len(out) == 75, "different VERIFY_TERMINAL count")
    csvfile(destination, out)
    print(len(out), sum(x["observed_pass"] != x["same_frame_xy5_pass"] for x in out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reports", type=Path, default=REPORT)
    args = parser.parse_args()
    run(args.output, args.reports)
