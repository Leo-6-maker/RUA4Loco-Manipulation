"""S4 post-hoc check of physical support. Extract only from previously observed D/V.

All gates and chosen actions are already sealed. Never expose these labels to
a policy or use them to choose an index, an alternative action or an outcome.
"""

import argparse
from collections import defaultdict
from itertools import groupby
from pathlib import Path

import numpy as np

from research.r37.records import REPORT, check, csvfile, rows

from .sources import BASE, observed, output, stamp, state


def gather(out):
    groups = defaultdict(list)
    for row in rows(BASE / "reach/steps.csv"):
        groups[row["name"], row["placement"]].append(row)
    events = []
    spans = []
    measures = []
    for tag, p, _, _, _ in observed(("D", "V")):
        name, stage = tag["name"], tag["group"]
        source = REPORT / stage
        openings = [q for q in rows(source / "placements.csv") if int(q["order"]) == tag["order"]]
        st = stamp(p)
        raw = state(p)[st:]
        grips = {
            int(q["step"]) - st: float(q["grip"])
            for q in rows(p / "events.csv")
            if q["event"] == "grip"
        }
        for q in openings:
            seq = groups.pop((name, q["placement"]))
            start = 5 * int(seq[0]["tick"])
            first = min(5 * int(z["source"]) for z in seq)
            op = int(q["open_ms"]) // 2
            check(grips[op] >= 0.035 and 2 * start == int(q["segment_start_ms"]), "opening")
            check(first <= start <= 5 * int(seq[-1]["tick"]) < op, "phase order")
            lim = min([k for k in grips if k > op] + [len(raw) - 1, 21000])
            off = op + 1 + int(np.flatnonzero(raw[op + 1 : lim, 59] == 0)[0])
            end = min(lim, off + 100)
            check(not (raw[start:end, 7].astype(int) & 1).any(), "active wrench in early support")
            token = dict(name=name, place=q["placement"])
            for d in seq:
                r = raw[5 * int(d["source"])]
                cur = raw[5 * int(d["tick"])]
                measures.append(
                    dict(
                        token,
                        tick=d["tick"],
                        source=d["source"],
                        capture_y_m=r[50],
                        capture_z_m=r[51],
                        now_y_m=cur[50],
                        now_z_m=cur[51],
                    )
                )
            events.append(
                dict(
                    token,
                    stage=stage,
                    arm=tag["arm"],
                    start_ms=2 * start,
                    first_capture_ms=2 * first,
                    open_ms=2 * op,
                    detach_ms=2 * off,
                    until_ms=2 * end,
                    detach_z_mm=1000 * raw[off, 51],
                    detach_vz_mm_s=1000 * raw[off, 58],
                )
            )
            for (pad, surface), seq2 in groupby(
                range(first, end + 1), lambda k, raw=raw: (int(raw[k, 59]), int(raw[k, 61]))
            ):
                indices = list(seq2)
                spans.append(
                    dict(
                        token,
                        start_ms=2 * indices[0],
                        until_ms=2 * (indices[-1] + 1),
                        pad=pad,
                        surface=surface,
                    )
                )
    check(not groups and len(events) == 75 and len(measures) == 329, "all recorded placements")
    print("observed releases", len(events), "poses", len(measures), "runs", len(spans))
    for file, doc in [("gates", measures), ("releases", events), ("mask_runs", spans)]:
        csvfile(out / (file + ".csv"), doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    gather(output(cli.parse_args().destination))
