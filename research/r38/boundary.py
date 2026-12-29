"""Where did NR02 spend its remaining time? Read-only measurement, no extrapolation."""

import math
import sys

import numpy as np

from research.r36_j1_results import measure
from research.r37.records import check, data, rows, save, sha

from .design import REPORT, matrix, target
from .verification import observations


def intervals(feed, start, end):
    """Contiguous busy spans on the 10 ms grid, with exclusive ends."""
    res = []
    for lo, hi in measure.intervals(feed[start:end, 7] == 1):
        ids = set(map(int, feed[start + lo : start + hi, 6]))
        check(len(ids) == 1, "overlapping busy commands")
        res.append([ids.pop(), start + lo, start + hi])
    return res


def read(c):
    stage, rid = c["stage"], c["run_id"]
    g = REPORT / "groups" / stage
    ledger = next(x for x in rows(g / "ledger.csv") if x["run_id"] == rid)
    p = target(stage) / rid
    seal = p.parent / f"checked-{c['order']:03d}.json"
    check(sha(seal) == ledger["checked_sha"], "different episode")
    index = data(seal)["files"]
    for key in ["states.bin", "record.json", "feed.bin"]:
        check(index[key] == sha(p / key), "different source")
    (wave,) = [
        w for w in rows(g / "waves.csv") if w["run_id"] == rid and w["trigger"] == "release_b"
    ]
    rec = data(p / "record.json")
    feed = np.fromfile(p / "feed.bin", dtype="<f8").reshape(-1, 53)
    s = measure.states(p)[c["origin_step"] :]
    frames = observations(p, c, rec)
    ver = next(
        x
        for x in rows(REPORT / "verification.csv")
        if x["stage"] == stage and x["order"] == str(c["order"])
    )
    t = int(ver["tick"])
    onset = int(wave["on_ms"]) // 10
    xy = measure.goals(c["template"])[-1][1]
    received = [w for w in rows(g / "commands.csv") if w["run_id"] == rid and w["accepted"] == "1"]
    enter = next(j for j, n in rec["policy"]["trace"] if n == "VERIFY_TERMINAL")

    def sample(j):
        f = frames[j]
        return dict(
            tick=j,
            source=f.source_tick,
            busy=int(feed[j, 7]),
            active=int(feed[j, 6]),
            visible_xy_mm=1000 * math.dist(f.row[30:32], xy),
            true_xy_mm=1000 * math.dist(s[j * 5, 49:51], xy),
            visible_speed_mm_s=1000 * math.hypot(*f.row[33:36]),
            tcp_height_mm=f.row[10] * 1000,
            measured_b=bool(int(s[j * 5, 61]) & 4),
            measured_pad=int(s[j * 5, 59]),
        )

    first_free = next(j for j in range(onset, t + 1) if not feed[j, 7])
    first_out = next(j for j in range(onset, t + 1) if sample(j)["visible_xy_mm"] > 15)
    cutoff = 4200 - round(100 * float(ver["need_s"]))
    base = dict(
        run_id=rid,
        arm=c["arm"],
        first_wrench_tick=onset,
        last_tick_with_nominal_budget=cutoff,
        first_visible_excursion=first_out,
        first_idle_after_onset=first_free,
        actual_verification_phase=enter,
        actual_decision=t,
        busy_spans_cid_start_end_exclusive=intervals(feed, onset, t),
        checks=[sample(j) for j in sorted({onset, first_out, cutoff, first_free, enter, t})],
        at42=int(ledger["at42"]),
    )
    if c["arm"] == "C2":
        check(received[-1]["op"] == "release", "expected handback")
        return dict(base, handback_tick=int(received[-1]["rx_tick"]))
    last = received[-1]
    proposed = int(last["propose"])
    (entry,) = [x for x in rec["choices"] if x["tick"] == proposed]
    start = int(last["rx_tick"])
    free = next(j for j in range(start + 1, len(feed)) if feed[j, 7] == 0)
    check(
        last["op"] == "submit"
        and int(last["cid"]) == entry["candidate"][1]
        and free > 4200
        and np.all(feed[start + 1 : free, 6] == int(last["cid"]))
        and not any(x["packet"][0] for x in rec["proposals"] if x["tick"] > proposed),
        "last descent or drain",
    )
    window = s[20900:21000]
    xy_err = np.linalg.norm(window[:, 49:51] - xy, axis=1) * 1000
    check(
        len(window) == 100 and np.all(window[:, 59] == 3) and np.all(window[:, 61] == 0), "contact"
    )
    return dict(
        base,
        recovery_spans_cid_start_end_exclusive=intervals(feed, t, len(feed)),
        relift_ms=int(ver["relift_ms"]),
        last_proposal=entry,
        last_sent_tick=int(last["sent_tick"]),
        last_rx_tick=start,
        last_drive_ms=int(last["drive_ms"]),
        first_free_tick_in_drain=free,
        last_200ms=dict(
            frames=len(window),
            dual_no_support=int(np.sum((window[:, 59] == 3) & (window[:, 61] == 0))),
            xy_le_15=int(sum(xy_err <= 15)),
            xy_peak_mm=xy_err.max(),
            xy_end_mm=xy_err[-1],
            speed_peak_mm_s=float(np.linalg.norm(window[:, 56:59], axis=1).max() * 1000),
        ),
        final_observations=[
            sample(j) for j in (proposed, start, start + 1, 4180, 4199, 4200, free)
        ],
        first_b_in_drain_ms=measure.ms(measure.first(s[:, 61].astype(int) & 4 != 0, 21000)),
        dual_full_drain=bool((s[21000:, 59] == 3).all()),
    )


if __name__ == "__main__":
    save(sys.argv[1], [read(c) for c in matrix("38R1") if c["block_id"] == "NR02"])
