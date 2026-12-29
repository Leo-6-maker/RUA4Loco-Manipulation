"""Post-stop measurement study of wrist/object separation at real proposals.

Scores fixed geometry from published frames, never retunes a policy. Proposal
snapshots and archival physical quantities are evaluated separately. The last
executed descent can be located only in retrospect. No counterfactual grade.
"""

import argparse
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

from research.r36_j1_results.measure import states
from research.r36_j1_results.review.geometry import rot, seg

from .contact import setup
from .pickup import sources, through
from .records import REPORT, check, csvfile, rows


def separation(g, h, tcp, orientation, cube, quat):
    a, b, r = g.capsules[6]
    inverse = rot(np.array(quat)).T

    def point(v):
        return inverse @ (np.asarray(tcp) + orientation @ (v - g.site) - cube)

    return float((seg(point(a), point(b), (-h, h))[0] - r) * 1000)


def preview(g, h, views, source, t):
    # Evaluate the already public mismatched-age wrist and object observation.
    # Use most recent publication for each of five distinct camera source ticks.
    out = []
    used = set()
    for j in range(t, max(-1, t - 30), -1):
        if j not in views or views[j] is None or source[j] in used:
            continue
        check(source[j] <= j <= t, "future frame")
        x = views[j]
        matrix = rot(np.array([x[14], *x[11:14]]))
        out.append(separation(g, h, x[8:11], matrix, x[30:33], x[48:52]))
        used.add(source[j])
        if len(out) == 5:
            break
    check(len(out) == 5, "insufficient past")
    return dict(
        tick=t,
        source=source[t],
        oldest_source=min(used),
        visible_mm=out[0],
        trailing5_mm=statistics.median(out),
        min5_mm=min(out),
        max5_mm=max(out),
        votes5=sum(d < 0 for d in out),
    )


def phases(tag, bundle, p, tr, intervals):
    rec = bundle[1]
    prop = {int(q["packet"][1]): q for q in rec["proposals"] if q["state"] == "sent"}
    ev = [r for r in rows(p / "events.csv") if r["event"] in ("submit", "grip")]
    close = next(i for i, r in enumerate(ev) if r["event"] == "grip" and float(r["grip"]) < 0.02)
    first = ev[close - 1]
    check(
        first["event"] == "submit" and prop[int(first["id"])]["phase"] == "DESCEND_GRASP",
        "not approach",
    )

    def action(seg, station, point, r):
        q = prop[int(r["id"])]
        return dict(
            name=tag["name"],
            cohort=tag["cohort"],
            arm=tag["arm"],
            station=station,
            segment=seg,
            point=point,
            cid=int(r["id"]),
            t=q["tick"],
            bind_ms=int(r["tick"]) * 10,
        )

    yield action(1, "A", "final_approach", first)
    yield action(1, "A", "close", ev[close])
    for key in intervals:
        cid = int(key["cid"])
        i = int(key["segment"])
        ix = next(j for j, r in enumerate(ev) if int(r["id"]) == cid)
        down, opening, up = ev[ix - 2 : ix + 1]
        check(
            down["event"] == "submit"
            and prop[int(down["id"])]["phase"] == "DESCEND_PLACE"
            and opening["event"] == "grip"
            and int(opening["tick"]) * 10 == int(key["open_ms"])
            and int(up["tick"]) * 10 == int(key["up_ms"]),
            "missing release bracket",
        )
        for name, e in [("final_place", down), ("open", opening), ("up", up)]:
            yield action(i, "B", name, e)


def run(dest, report):
    g, h = setup()
    departures = defaultdict(list)
    for x in rows(report / "outgoing/departures.csv"):
        if x["cohort"] != "R34":
            departures[x["name"]].append(x)
    output = []
    for label, p, b, t in sources():
        if b is None:
            continue
        name = label["name"]
        points = list(phases(label, b, p, t, departures.pop(name, [])))
        src = {r["tick"]: r["source_tick"] for r in b[1]["vision"] if not r["protected"]}
        views = through(p, b, max(x["t"] for x in points))
        # First freeze all past-only estimates. Read measured truth afterwards.
        estimates = [preview(g, h, views, src, x["t"]) for x in points]
        s = states(p)
        ori = b[0]["origin_step"]

        def actual(j, s=s):
            return separation(
                g, h, s[j, 15:18], s[j, 18:27].reshape(3, 3), s[j - 1, 49:52], s[j - 1, 52:56]
            )

        for key, pre in zip(points, estimates, strict=True):
            j = ori + 5 * key.pop("t")
            k = ori + key["bind_ms"] // 2
            check(
                j <= k and np.max(abs(np.array(views[pre["tick"]][8:11]) - s[j, 15:18])) < 1e-9,
                "clock mismatch",
            )
            expected = actual(j)
            output.append(
                dict(
                    key,
                    **pre,
                    same_tick_mm=expected,
                    bound_mm=actual(k),
                    instant_error_mm=pre["visible_mm"] - expected,
                    median_error_mm=pre["trailing5_mm"] - expected,
                    through_bind_mm=actual(k) - expected,
                )
            )
    check(
        not departures and len(output) == 2 * (17 + 32 + 22) + 3 * (25 + 50 + 39),
        "incomplete samples",
    )
    csvfile(dest, output)
    print(len(output))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--reports", type=Path, default=REPORT)
    a = p.parse_args()
    run(a.dest, a.reports)
