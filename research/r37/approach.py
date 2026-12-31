"""Post-stop, descriptive first pickup traces. No online code or action.

Distinguish a measured pattern at actual receiver binds from proposal-time
observability in the XR cohorts. Include first lift, unrelated later failures
and smaller and larger scales. No estimates of outcomes under a different rule.
"""

import argparse
from collections import defaultdict
from pathlib import Path

import numpy as np

from research.r36_j1_results.measure import states

from .pickup import sources, through
from .records import REPORT, check, csvfile, rows, save


def runs(series, scale):
    """Return the indices of the first one, two and three consecutive instances."""
    first = [None] * 3
    length = 0
    for i, (a, b) in enumerate(zip(series, series[1:], strict=False), 1):
        qualifies = a["dz"] < 0 and b["dz"] < 0 and a["z"] - b["z"] <= scale and b["confirmed"]
        length = length + 1 if qualifies else 0
        if 0 < length <= 3 and first[length - 1] is None:
            first[length - 1] = i
    return first


def first_lift(s, ev, origin):
    close = next(
        (int(x["step"]) for x in ev if x["event"] == "grip" and float(x["grip"]) < 0.020), None
    )
    if close is None:
        return None
    stop = next(
        (int(x["step"]) for x in ev if x["event"] == "grip" and int(x["step"]) > close), len(s)
    )
    part = s[close:stop]
    idx = np.flatnonzero((part[:, 59] == 3) & (part[:, 61] == 0) & (part[:, 51] >= 0.580))
    return None if not len(idx) else 2 * int(close + idx[0] - origin)


def stream(views, packets):
    """All proposed moves. No event, receipt, fate or future frame input.

    A repeated active ID while a newer command has not been seen is never
    additional progress evidence. Use each ID's own proposal-time position.
    """
    past = {}
    counted = set()
    chain = []
    previous_tick = -1
    for tick, cid, dz in packets:
        frame = views[tick]
        check(tick > previous_tick and cid not in past, "duplicate proposal")
        check(
            not frame[7] and not frame[29] and 0 <= frame[1] - frame[2] <= 0.025, "proprioception"
        )
        previous_tick = tick
        active = int(frame[6])
        epoch = int(frame[5])
        now = dict(
            cid=cid, ms=tick * 10, z=float(frame[10]) * 1000, dz=dz, epoch=epoch, confirmed=True
        )
        fresh = active in past and active not in counted and epoch == past[active]["epoch"]
        if fresh:
            point = past[active]
            check(not chain or chain[-1]["ms"] < point["ms"], "active chronology")
            if chain and chain[-1]["epoch"] != epoch:
                chain = []
            chain.append(point)
            counted.add(active)
        result = dict(
            tick=tick,
            cid=cid,
            dz_mm=dz,
            z_mm=now["z"],
            active=active,
            epoch=epoch,
            fresh_previous=fresh,
            n_prior=len(chain),
            one=fresh and runs(chain[-1:] + [now], 2)[0] is not None,
            two=fresh and runs(chain[-2:] + [now], 2)[1] is not None,
            three=fresh and runs(chain[-3:] + [now], 2)[2] is not None,
            fifth=fresh and len(chain) >= 4 and dz < 0,
        )
        yield result
        past[cid] = now


def cases(tag, p, bundle, ref, known, checks=None):
    s = states(p)
    (ori,) = [int(m["step"]) for m in rows(p / "markers.csv") if m["event"] == "origin"]
    ev = rows(p / "events.csv")
    start = int(ref["t_probe_ms"])
    last = int(ref["last_ms"])
    cmd = [r for r in ev if r["event"] == "submit" and start <= 2 * (int(r["step"]) - ori) <= last]
    check(len(cmd) == int(ref["n_descent"]), "approach membership")
    binds = [
        dict(
            dz=float(r["dz"]) * 1000,
            z=s[int(r["step"]), 17] * 1000,
            ms=2 * (int(r["step"]) - ori),
            cid=int(r["id"]),
            confirmed=True,
        )
        for r in cmd
    ]
    groups = [("measured_bind", binds)]
    if bundle:
        ticks = {
            int(x["packet"][1]): int(x["tick"])
            for x in bundle[1]["proposals"]
            if x["state"] == "sent"
        }
        last_tick = next(t for t, label in bundle[1]["policy"]["trace"] if label == "CLOSE_GRIP")
        views = through(p, bundle, last_tick)
        proposals = [
            (x["tick"], int(x["packet"][1]), float(x["packet"][5]) * 1000)
            for x in bundle[1]["proposals"]
            if x["phase"] == "DESCEND_GRASP" and x["tick"] <= last_tick and x["packet"][0] == 1
        ]
        prefix = list(stream(views, proposals))
        busy = {int(x["id"]) for x in ev if x["event"] == "busy"}
        accepted = {r["cid"] for r in binds}
        for f in prefix:
            disposition = (
                "accepted" if f["cid"] in accepted else "busy" if f["cid"] in busy else "withdrawn"
            )
            check((disposition == "withdrawn") == (f["cid"] not in ticks), "disposition")
            checks.append(dict(cohort=tag["cohort"], name=tag["name"], **f, later=disposition))
        earlier = []
        for i, rec in enumerate(binds):
            t = ticks[rec["cid"]]
            v = views[t]
            ok = not i or (
                int(v[6]) == binds[i - 1]["cid"]
                and binds[i - 1]["ms"] < 10 * t
                and v[5] == views[ticks[binds[i - 1]["cid"]]][5]
            )
            check(
                not v[7] and not v[29] and 0 <= v[1] - v[2] <= 0.025 and 10 * t <= rec["ms"],
                "proprioception",
            )
            earlier.append(dict(rec, z=float(v[10]) * 1000, ms=10 * t, confirmed=ok))
        groups.append(("published_proposal", earlier))
    observed_lift = first_lift(s, ev, ori)
    for phase, u in groups:
        one, two, three = runs(u, 2.0)
        info = dict(
            cohort=tag["cohort"],
            name=tag["name"],
            block_id=tag.get("block_id"),
            template=tag["template"],
            arm=tag["arm"],
            clock=phase,
            stop=int(ref["stop"]),
            n=len(u),
            first_lift_ms=observed_lift,
            original_at42=known,
            min_wrist_mm=float(ref["min_wrist_mm"]),
            all_prior_ids=all(r["confirmed"] for r in u),
            fifth_negative_ms=next(
                (v["ms"] for i, v in enumerate(u) if i >= 4 and v["dz"] < 0), None
            ),
            one_ms=u[one]["ms"] if one is not None else None,
            two_ms=u[two]["ms"] if two is not None else None,
            three_ms=u[three]["ms"] if three is not None else None,
        )
        if two is not None:
            a, b, c = u[two - 2 : two + 1]
            info.update(
                cid=c["cid"],
                prior_a_mm=a["z"] - b["z"],
                prior_b_mm=b["z"] - c["z"],
                dz_mm=c["dz"],
                before_bind_ms=binds[two]["ms"] - c["ms"],
                before_stop_ms=int(ref["stop_ms"]) - c["ms"] if ref["stop"] == "1" else None,
            )
        for v in (1, 3, 4):
            i = runs(u, v)[1]
            info[f"two_at_{v}mm_ms"] = u[i]["ms"] if i is not None else None
        if phase == "published_proposal":
            for k, out in (
                ("one", "one_ms"),
                ("two", "two_ms"),
                ("three", "three_ms"),
                ("fifth", "fifth_negative_ms"),
            ):
                check(
                    next((r["tick"] * 10 for r in prefix if r[k]), None) == info[out],
                    "current bind filtering",
                )
        yield info


def group_summary(tab):
    results = {}
    keys = (
        "fifth_negative_ms",
        "one_ms",
        "two_ms",
        "three_ms",
        "two_at_1mm_ms",
        "two_at_3mm_ms",
        "two_at_4mm_ms",
    )
    pool = defaultdict(list)
    for row in tab:
        pool[row["cohort"] + "-" + row["clock"]].append(row)
    for name, items in pool.items():

        def read(i, name=name):
            return dict(
                n=len(i),
                stops=sum(r["stop"] for r in i),
                lifts=sum(r["first_lift_ms"] is not None for r in i),
                later_credits=sum(r["original_at42"] == "1" for r in i),
                blocks=len({r["block_id"] for r in i}) if not name.startswith("R34") else None,
            )

        results[name] = {
            "all": read(items),
            **{k: read([z for z in items if z[k] is not None]) for k in keys},
        }
    return results


def run(dest, base):
    prior = {x["name"]: x for x in rows(base / "pickup/first_pick.csv")}
    grade = {x["name"]: x["at42"] for x in rows(base / "retrospective/r34.csv")}
    for key in ("J1", "V", "D"):
        src = base / key if key != "J1" else REPORT.parent / "r36_joint/results/evidence"
        for i in rows(src / "ledger.csv"):
            grade[key + "-" + i["order"].zfill(2)] = i["at42"]
    result = []
    checks = []
    for tag, p, b, _ in sources():
        name = tag["name"]
        ref = prior[name]
        if ref["entered"] == "1":
            result.extend(cases(tag, p, b, ref, grade[name], checks))
    check(len(result) == 118 + 71, "incomplete pickup coverage")
    check(
        len(checks) == 262 and sum(r["later"] == "accepted" for r in checks) == 256,
        "total proposals",
    )
    csvfile(dest / "all_proposals.csv", checks)
    csvfile(dest / "approach.csv", result)
    save(dest / "approach_summary.json", group_summary(result))
    print("approach", len(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reports", type=Path, default=REPORT)
    a = parser.parse_args()
    run(a.dest, a.reports)
