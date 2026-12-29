"""Original boundary cases: a cancelled proposal, a held image, and two late descents."""

import math
import sys
from pathlib import Path

import numpy as np

from research.r36_j1_results import measure
from research.r36b.runtime import effective
from research.r37.records import check, data, rows, save
from research.r38 import design as old

from .cuts import inputs, sources
from .diagnosis import frames, vote
from .evidence import G
from .prefix import compare


def read(f, c, r):
    feed = np.fromfile(f / "feed.bin", dtype="<f8").reshape(-1, 53)
    check(np.array_equal(feed[:, 0], np.arange(len(feed))), "gaps")
    s = measure.states(f)[c["origin_step"] :]
    check(len(s) >= 21000 and np.array_equal(feed[:4200, 10], s[:21000:5, 17]), "body chronology")
    return feed, s


def held(f, c, r):
    feed, z = read(f, c, r)
    last = next(q for q in reversed(r["proposals"]) if q["state"] == "sent" and q["packet"][0] == 1)
    cid = int(last["packet"][1])
    write = r["sent"][str(cid)]
    e = next(x for x in rows(f / "events.csv") if int(x["id"]) == cid)
    rx = int(e["tick"])
    busy = next(i for i in range(rx, len(feed)) if feed[i, 6] == cid and feed[i, 7])
    free = next(i for i in range(busy, len(feed)) if not feed[i, 7])
    check(
        busy <= 4180 <= 4200 < free
        and np.all(feed[busy:free, 6] == cid)
        and r["policy"]["final_phase"] == "DESCEND_PLACE"
        and not any(int(x["tick"]) >= 4200 and int(x["id"]) for x in rows(f / "events.csv")),
        "not a deadline hold",
    )
    t = next(u["tick"] for u in r["policy"]["decisions"] if u["point"] == "D3_recover_b")
    w = z[20900:21000]
    err = np.linalg.norm(w[:, 49:51] - effective(c, 4200)[0], axis=1) * 1000
    events = rows(f / "events.csv")
    k = np.flatnonzero((z[21000:, 61].astype(int) & 4) != 0)
    check(np.all(z[20900:, 59] == 3) and np.all(w[:, 61] == 0), "not held")
    paths = [
        (u["tick"], u["choice"])
        for u in r["policy"]["decisions"]
        if u["tick"] >= t and u["point"].startswith("D1")
    ]
    return dict(
        stage=c["stage"],
        arm=c["arm"],
        actual_recovery=t,
        decisions=paths,
        phase_starts=[[tick, phase] for tick, phase in r["policy"]["trace"] if tick >= t],
        move_cid=cid,
        proposal=last["tick"],
        write=write["latest_tick"],
        rx=rx,
        first_busy=busy,
        first_nonbusy=free,
        duration=last["packet"][6],
        earliest_clearance_deficit_ms=(free - 4180) * 10,
        busy_at_4200=bool(feed[4200, 7]),
        next_open=next(
            (
                int(x["tick"])
                for x in events
                if int(x["tick"]) >= t
                and x["event"] == "grip"
                and float(x["grip"]) >= 0.035
                and any(
                    int(y["tick"]) >= t
                    and int(y["step"]) < int(x["step"])
                    and y["event"] == "grip"
                    and float(y["grip"]) < 0.02
                    for y in events
                )
            ),
            None,
        ),
        complete_100=len(w),
        dual_unreleased=int((w[:, 59] == 3).sum()),
        unsupported=int((w[:, 61] == 0).sum()),
        within_15=int((err <= 15).sum()),
        peak_error_mm=float(max(err)),
        last_error_mm=float(err[-1]),
        drain_steps=len(z) - 21000,
        first_b_after_deadline_ms=42000 + int(k[0]) * 2 if len(k) else None,
        support_frames_after_deadline=len(k),
        drain_held=int((z[21000:, 59] == 3).sum()),
        physical=False,
    )


def early_veto():
    f, c, r = sources((G, 2))
    feed, _ = read(f, c, r)
    obs = frames(f, c, r, 2480)
    seq = [q for q in r["proposals"] if q["phase"] == "RETRACT" and q["packet"][0] == 1]
    check([q["state"] for q in seq] == ["sent", "withdrawn", "sent", "withdrawn"], "order")
    out = []
    for q in seq:
        n = int(q["packet"][1])
        checkrec = data(f / "gate_evidence.json")["checks"][str(n)]
        event = next((e for e in rows(f / "events.csv") if int(e["id"]) == n), None)
        out.append(
            dict(
                cid=n,
                state=q["state"],
                why=q["reason"],
                tick=q["tick"],
                check=checkrec["latest_tick"],
                rx=int(event["tick"]) if event else None,
                active_at_proposal=int(feed[q["tick"], 6]),
                busy_at_proposal=bool(feed[q["tick"], 7]),
                busy_at_gate=bool(feed[checkrec["latest_tick"], 7]),
            )
        )
    check(
        out[0]["rx"] == out[1]["tick"] == 2352
        and out[1]["rx"] is None
        and out[1]["why"] == "arm_busy"
        and out[1]["active_at_proposal"] != out[0]["cid"]
        and int(feed[2353, 6]) == out[0]["cid"]
        and np.all(feed[2353:2480, 7])
        and not feed[2480, 7],
        "busy interval",
    )
    return dict(
        commands=out,
        first_active=2353,
        first_idle=2480,
        busy_feedback_count=127,
        at_idle_vote=vote(obs, 2480, effective(c, 2480)[0]),
        alternate_at42=None,
    )


def stale():
    f, c, r = sources(("38A2", 6))
    m, attempts, win, _, _ = measure.calculate(f, c["template"], c["origin_step"], 0)
    t = r["policy"]["done_tick"]
    obs = frames(f, c, r, t)
    v = obs[t]
    z = measure.states(f)[c["origin_step"] :]
    target = effective(c, t)[0]
    releases = [a["open_ms"] for a in attempts if a["valid_release"]]
    check(
        t == 3938
        and v.source_tick == t - 4
        and v.dropped
        and len(releases) == 2
        and m["at42"]
        and win[t * 5],
        "not the second, stale decision",
    )
    return dict(
        block=c["block_id"],
        opens=releases,
        tick=t,
        source=v.source_tick,
        age_ms=v.vision_age_ms,
        original_refusal=r["policy"]["abort_reason"],
        aligned_true_mm=math.dist(z[5 * t, 49:51], target) * 1000,
        original_seen_mm=math.dist(v.row[30:32], target) * 1000,
        prior_source_mm=math.dist(obs[t - 2].row[30:32], target) * 1000,
        diagnostic_vote=vote(obs, t, target),
        original_window=bool(win[t * 5]),
        original_physical=m["at42"],
        within_first_release=False,
        alternate_at42=None,
    )


def run(out):
    inputs()
    c = old.matrix("38R1")[2]
    f = old.target("38R1") / c["run_id"]
    r = data(f / "record.json")
    p11 = compare(c, f, r, "P11", test_next=True)
    check(
        p11["divergence"]["tick"] == 3132
        and p11["divergence"]["alternate"]["reason"] == "R39_WAIT_NEW",
        "different NR02",
    )
    p01 = compare(c, f, r, "P01", through=3220)
    check(p01["divergence"] is None, "unmatched REC")
    save(
        Path(out),
        dict(
            held_G0=held(*sources((G, 2))),
            held_NR02=held(f, c, r),
            NR02_REC_prefix=p11,
            NR02_REC_control=p01,
            NA07_second=stale(),
            withdrawn=early_veto(),
        ),
    )


if __name__ == "__main__":
    run(sys.argv[1])
