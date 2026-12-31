"""Read-only B recovery clocks. No command generation or roll-forward."""

import json
import math
import sys
from pathlib import Path
from statistics import median

from research.r37.records import check, csvfile, data, rows, save

from .recount import HIST, MON, REPORT

BASE = REPORT / "release"


def clocks(key, folder, c, record, ref):
    import numpy as np

    from research.r36b.runtime import effective

    from .diagnosis import frames

    check(key["seal"] == ref["seal"] and key["run_id"] == ref["run_id"], "history join")
    start = int(ref["start_ms"]) // 10
    trace = [(t, phase) for t, phase in record["policy"]["trace"] if t >= start]
    desc = next((t for t, p in trace if p == "DESCEND_PLACE"), None)
    if desc is None:
        return [dict(key, number=0)]
    release = next((t for t, p in trace if p == "RELEASE"), None)
    proposals = [
        x
        for x in record["proposals"]
        if desc <= x["tick"] < (release or 4200)
        and x["phase"] == "DESCEND_PLACE"
        and x["state"] == "sent"
        and x["packet"][0] == 1
    ]
    if not proposals:
        return [dict(key, number=0)]
    feed = np.fromfile(folder / "feed.bin", dtype="<f8").reshape(-1, 53)
    if feed[-1, 29] and feed[-1, 0] == feed[-2, 0]:
        # An alarm may repeat the last ordinary publication tick. Keep it
        # in the sealed safety verdict and never count it as an idle frame.
        feed = feed[:-1]
    check(np.array_equal(feed[:, 0], np.arange(len(feed))), "nonconsecutive")
    by_id = {int(q["id"]): q for q in rows(folder / "events.csv") if int(q["id"])}
    out = []
    for j, p in enumerate(proposals, 1):
        cid = int(p["packet"][1])
        ev = by_id[cid]
        check(ev["event"] == "submit" and float(ev["dur"]) >= 0.45, "unaccepted motion")
        rx = int(ev["tick"])
        write = record["sent"][str(cid)]["latest_tick"]
        free = next(
            (i for i in range(rx + 1, len(feed)) if feed[i, 6] == cid and feed[i, 7] == 0), None
        )
        check(
            free is not None
            and np.all(feed[rx + 1 : free, 6] == cid)
            and np.all(feed[rx + 1 : free, 7] == 1),
            "lost active ID",
        )
        active_ms = 10 * (free - rx)
        check(
            active_ms >= 450 and abs(active_ms - float(ev["dur"]) * 1000) < 10.01, "busy duration"
        )
        nxt = int(by_id[int(proposals[j]["packet"][1])]["tick"]) if j < len(proposals) else None
        # Look at pre-existing publications, including audit-only post-deadline HOLD.
        book = dict(
            key,
            number=j,
            total=len(proposals),
            start=start,
            descend=desc,
            release=release,
            cid=cid,
            proposal=p["tick"],
            write=write,
            rx=rx,
            free=free,
            duration_ms=1000 * float(ev["dur"]),
            next_rx=nxt,
            z0_mm=1000 * feed[write, 10],
            z_mm=1000 * feed[free, 10],
            final_post_deadline_min_z_mm=None,
            measured_xy_mm=math.dist(feed[free, 30:32], effective(c, free)[0]) * 1000,
            at42=ref["at42"],
            observed_exit=ref["known_exit"],
        )
        if free >= 4200:
            check(
                not release
                and not nxt
                and np.all(feed[free:, 6] == cid)
                and np.all(feed[free:, 7] == 0),
                "late writes",
            )
            book["final_post_deadline_min_z_mm"] = float(feed[free:, 10].min() * 1000)
        out.append(book)
    obs = frames(folder, c, record, out[-1]["free"])
    for q in out:
        t = q["free"]
        v = obs[t]
        check(
            v.row[10] * 1000 == q["z_mm"] and v.row[6] == q["cid"] and v.row[7] == 0, "publication"
        )
        q.update(
            source=v.source_tick,
            age_ms=v.vision_age_ms,
            visible_xy_mm=math.dist(v.row[30:32], effective(c, t)[0]) * 1000,
            visible_sha=v.audit()["row_sha256"],
        )
    return out


def read_raw():
    from .cohort import population

    out = []
    seen = set()
    a = rows(HIST / "recovery_time.csv")
    r = {x["run_id"]: x for x in a}
    for key, folder, c, rec, _ in population():
        i = c["run_id"]
        if i in r:
            part = clocks(key, folder, c, rec, r[i])
            out.extend(part)
            seen.add(i)
    check(len(a) == len(r) == len(seen) == 54, "recovery set")
    return out


def audit(path):
    a = rows(HIST / "recovery_time.csv")
    index = {x["run_id"]: x for x in a}
    dat = rows(path / "clocks.csv")
    by_id = {}
    for x in dat:
        rid = x["run_id"]
        ref = index[rid]
        check(
            all(
                x[k] == ref[k]
                for k in (
                    "group",
                    "order",
                    "arm",
                    "run_id",
                    "seal",
                    "block",
                    "template",
                    "delay_ms",
                )
            ),
            "descent link",
        )
        by_id.setdefault(rid, []).append(x)
    check(set(by_id) == set(index) and len(index) == len(a), "full coverage")
    m = [x for x in dat if x["number"] != "0"]
    for rid, events in by_id.items():
        if events[0]["number"] == "0":
            check(len(events) == 1 and index[rid]["open_ms"] == "NA", "orphan open")
            continue
        for i, q in enumerate(events):
            check(
                int(q["number"]) == i + 1
                and int(q["total"]) == len(events)
                and q["next_rx"] == (events[i + 1]["rx"] if i + 1 < len(events) else "NA")
                and int(q["proposal"]) <= int(q["write"]) <= int(q["rx"]) < int(q["free"])
                and 450 <= 10 * (int(q["free"]) - int(q["rx"]))
                and int(q["start"]) * 10 == int(index[rid]["start_ms"])
                and index[rid]["at42"] == q["at42"],
                "order",
            )

    def high(x):
        return float(x["z_mm"]) > 536.5 and float(x["z0_mm"]) - float(x["z_mm"]) > 2

    def ready(x):
        return abs(float(x["z_mm"]) - 530) <= 6.5 and float(x["visible_xy_mm"]) <= 9

    first = [x for x in m if x["number"] == "1"]
    second = [x for x in m if x["number"] == "2"]
    edge = data(MON / "edges.json")
    cases = {}
    for q in m:
        if int(q["free"]) < 4200:
            continue
        g = q["group"] == "39G0"
        name = "G0" if g else "NR02"
        k = edge["held_" + name]
        anchor = (
            edge["withdrawn"]["first_idle"]
            if g
            else edge["NR02_REC_prefix"]["prewrite_probe"]["next"]["tick"]
        )
        check(
            q["group"] == k["stage"]
            and q["arm"] == k["arm"]
            and int(q["cid"]) == k["move_cid"]
            and int(q["free"]) == k["first_nonbusy"]
            and q["release"] == "NA"
            and int(q["start"]) == k["actual_recovery"]
            and q["at42"] == "0"
            and name not in cases,
            "mismatched idle",
        )
        lead = 10 * (int(q["start"]) - anchor)
        cases[name] = dict(
            run_id=q["run_id"],
            number=int(q["number"]),
            lead_ms=lead,
            first_free_ms=10 * int(q["free"]),
            z_error_mm=float(q["z_mm"]) - 530,
            visible_xy_mm=float(q["visible_xy_mm"]),
            progress_mm=float(q["z0_mm"]) - float(q["z_mm"]),
            normal_release_geometry=ready(q),
            high=high(q),
            slack_ms_if_full_shift=42000 - 10 * int(q["free"]) + lead,
            alternate_at42=None,
        )

    def summary(w, limit):
        def remaining(key):
            obs = []
            for x in w:
                v = index[x["run_id"]][key + "_ms"]
                if v != "NA":
                    dt = int(v) + 10 * (int(x["start"]) - int(x["free"]))
                    check(dt > 0, "wrong clock")
                    obs.append(dt)
            return dict(
                n=len(obs),
                within=sum(v <= limit for v in obs),
                minimum=min(obs, default=None),
                median=median(obs) if obs else None,
                maximum=max(obs, default=None),
            )

        return dict(
            records=len(w),
            blocks=len({(x["group"], x["block"]) for x in w}),
            high=sum(map(high, w)),
            in_release_geometry=sum(map(ready, w)),
            next_move=sum(x["next_rx"] != "NA" for x in w),
            limit_ms=limit,
            **{k: remaining(k) for k in ("open", "stable", "exit")},
        )

    check(set(cases) == {"G0", "NR02"}, "late motion coverage")
    g0 = cases["G0"]["slack_ms_if_full_shift"]
    nr = cases["NR02"]["slack_ms_if_full_shift"]
    return dict(
        recoveries=len(by_id),
        motions=len(m),
        late=cases,
        first_z_range_mm=[
            min(float(x["z_mm"]) for x in first),
            max(float(x["z_mm"]) for x in first),
        ],
        first_in_xy_only=sum(float(x["visible_xy_mm"]) <= 9 for x in first),
        first_min_progress_mm=min(float(x["z0_mm"]) - float(x["z_mm"]) for x in first),
        first_done=summary(first, g0),
        first_done_40_same_placement=summary(
            [x for x in first if x["delay_ms"] == "40" and x["arm"] in ("C2", "S0", "S30", "REC")],
            g0,
        ),
        first_done_40=summary([x for x in first if x["delay_ms"] == "40"], g0),
        second_done=summary(second, nr),
        second_in_band=summary([x for x in second if ready(x)], nr),
        second_in_band_40=summary([x for x in second if ready(x) and x["delay_ms"] == "40"], nr),
    )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        new = Path(sys.argv[1])
        new.mkdir(exist_ok=False)
        csvfile(new / "clocks.csv", read_raw())
        result = audit(new)
        save(new / "stats.json", result)
    else:
        result = audit(BASE)
        check(data(BASE / "stats.json") == result, "release counts")
    print(json.dumps(result, sort_keys=True))
