"""Second, sparse read of verified V archives. No access to future frames in prediction."""

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

from research.r46c.archives import digest, pause_if_busy, require, save
from research.r46c.onset import STATE, TICK, read_at
from research.r46c.targets import imu

from .history import FEED, WIRE, selection
from .kinematics import diagnostics, forward
from .mechanism import scale
from .sources import panel


def prior_commands(d, r, tick):
    with (d / "decisions.csv").open() as f, (d / "policy.bin").open("rb") as q:
        moves = []
        for meta in csv.DictReader(f):
            t = int(meta["tick"])
            if t >= tick:
                break
            p = WIRE.unpack(q.read(WIRE.size))
            if p[0] == 1 and p[2] == r["epoch"] and r["first_cid"] <= p[1] <= r["last_cid"]:
                moves.append((t, int(p[1]), p[3:6]))
    # Keep only moves acknowledged in the visible history. A withdrawn
    # proposal has no active CID. No use of events.csv or future receipts.
    with (d / "feed.bin").open("rb") as input_feed:
        frames = list(FEED.iter_unpack(input_feed.read(FEED.size * (tick + 1))))

    def confirmed(t, cid):
        busy = None
        for row in frames[t + 1 :]:
            if row[5] != r["epoch"] or row[6] != cid or row[29]:
                continue
            if row[7]:
                busy = row[0]
            elif busy is not None and row[0] > busy:
                return True
        return False

    seq = [item for item in moves if confirmed(*item[:2])]
    require(
        len(seq) == r["arm_moves"] and seq[0][1] == r["first_cid"] and seq[-1][1] == r["last_cid"],
        "confirmation",
    )
    return seq


def decompose(d, seq, tick, d0, at_rx, azimuth, goal, ticks):
    """Decompose in the SAME carry frame. Not a time series of actual saturation."""
    with (d / "events.csv").open() as f:
        events = {
            int(e["id"]): int(e["tick"])
            for e in csv.DictReader(f)
            if e["event"] == "submit" and int(e["tick"]) < tick
        }
    with (d / "decisions.csv").open() as f:
        phases = {int(e["tick"]): e["phase"] for e in csv.DictReader(f) if int(e["tick"]) < tick}
    prev = None
    out = dict(
        pre_count=0,
        desc_count=0,
        lift_count=0,
        other_count=0,
        pre_dx=0.0,
        desc_dx=0.0,
        lift_dx=0.0,
        other_dx=0.0,
        first_excess="none",
    )
    for t, cid, delta in seq:
        name = {"PRE_GRASP": "pre", "DESCEND_GRASP": "desc", "LIFT": "lift"}.get(phases[t], "other")
        d_rx = d0 + events[cid] * 2
        before = read_at(ticks, TICK, d_rx - 1)
        after = read_at(ticks, TICK, d_rx)
        if prev is None:
            out["predecessor"] = forward(at_rx, azimuth, before[9:11])
        else:
            require(prev[9:12] == before[9:12], "non-contiguous reference")
        require(
            after[6] == 51
            and math.dist([before[9 + j] + delta[j] for j in range(3)], after[9:12]) < 1e-9,
            "endpoint increment",
        )
        prev = after
        x = forward(at_rx, azimuth, after[9:11])
        out[name + "_dx"] += x - forward(at_rx, azimuth, before[9:11])
        out[name + "_count"] += 1
        out["after_" + name] = x
        if out["first_excess"] == "none" and x > 560:
            out["first_excess"] = name
    require(prev[9:12] == goal[9:12], "last reference")
    return events[seq[-1][1]], out


def clip(mm):
    return mm - max(180, min(560, mm))


def extra(d, r):
    d0 = 2300 + int(r["shift"])
    k0 = d0 * 5 // 2
    k = r["walk_k"]
    j = (k - k0) // 5
    tick = j - r["rx_age_ms"] // 10
    seq = prior_commands(d, r, tick)
    with (d / "feed.bin").open("rb") as f:

        def frame(t):
            require(0 <= t <= tick, "noncausal")
            row = read_at(f, FEED, t)
            require(row[0] == t and row[5] == r["epoch"] and not row[29], "selected frame")
            return row

        now = frame(tick)
        begin = frame(seq[0][0])
        pre = frame(seq[-1][0])
    forecast = diagnostics(
        now[8:15] + now[18:24], begin[8:11], [v[2] for v in seq], pre[8:11], pre[42]
    )
    # Ground truth joined below only. Do not pass it to diagnostics().
    cached = forecast.pop("cache_xyz")
    heading = forecast.pop("cache_yaw")
    with (d / "ticks.bin").open("rb") as f, (d / "states.bin").open("rb") as s:
        current, yaw = imu(read_at(s, STATE, k0 + 5 * tick - 1))
        at_rx, azimuth = imu(read_at(s, STATE, k - 1))
        goal, rx, mid, bound = [read_at(f, TICK, d0 + 2 * j + x) for x in (-1, 0, 1, 2)]
        arm_rx, parts = decompose(d, seq, tick, d0, at_rx, azimuth, goal, f)
        prev = read_at(f, TICK, d0 + 2 * arm_rx - 1)
        require(
            math.dist(current, cached) < 1e-9
            and abs(math.remainder(heading - yaw, math.tau)) < 1e-9,
            "FK closure",
        )
        require(
            goal[6:12] == rx[6:12] == mid[6:12]
            and goal[6] == 51
            and bound[6] == 1
            and all(abs(bound[i] - (k + 5) * 0.002) < 1e-7 for i in (5, 7, 8)),
            "change timing",
        )
        require(
            math.dist(tuple(prev[ix + 9] + seq[-1][2][ix] for ix in range(3)), goal[9:12]) < 1e-9,
            "last increment",
        )
        target = forward(at_rx, azimuth, goal[9:11])
        before = forward(at_rx, azimuth, prev[9:11])
        require(
            abs(clip(target) - r["clip_x"]) < 1e-6
            and abs(clip(before) - r["before_clip_same_body"]) < 1e-6,
            "truth",
        )
    origin = forward(current, yaw, goal[9:11])
    return dict(
        **forecast,
        **parts,
        block=r["block"],
        dock=int(bool(r["prior_walk"])),
        imu_error_nm=math.dist(current, cached) * 1e9,
        heading_error_rad=abs(math.remainder(heading - yaw, math.tau)),
        signed_true=target,
        clock_shift=target - origin,
        anchor_bias=forecast["fk_forward"] - origin,
        fk_bias=forecast["fk_forward"] - target,
        clip=clip(target),
        unadjusted=clip(forecast["fk_forward"]),
        direct=clip(forecast["ee_forward"]),
        level=r["proxy_clip"],
        eligible_before=int(0 if forecast["previous_err_mm"] > 14 and r["lift_moves"] <= 5 else -1),
    )


def calibrate(src, blocks):
    fixed = {}
    for dock in (0, 1):
        sample = [r for r in src if r["dock"] == dock and r["block"] in blocks]
        require(sample, "empty calibration set")
        fixed[dock] = dict(
            dock=dock,
            n=len(sample),
            bias=median(r["fk_bias"] for r in sample),
            simple=median(r["clip"] for r in sample),
        )
    return fixed


def apply(estimate, fixed):
    f = fixed[estimate["dock"]]
    return dict(**estimate, simple=f["simple"], corrected=clip(estimate["fk_forward"] - f["bias"]))


def run(root, records, dest):
    ids = {r["source"] for r in panel()}
    scores = []
    lookup = {r["run_id"]: r for r in records}
    cal = []
    for k, d, _ in selection(root):
        if k["arm"] != "V" or k["cohort"] not in ("r45M", "r44G2"):
            continue
        r = lookup[k["run_id"]]
        require(k["seal"] == r["seal"] and digest(d / "hashes.json") == k["seal"], "identity")
        train = k["cohort"] == "r44G2" and k["block"] not in ids and r["status"] == "aligned"
        if train:
            cal.append(r)
        if r.get("progress") != "confirmed":
            continue
        pause_if_busy()
        scores.append(extra(d, r))
    require(len(cal) == 123, "same-anchor calibration")
    fixed = calibrate(scores, {r["block"] for r in cal})
    save(dest / "calibration.csv", list(fixed.values()))
    save(dest / "resolution.csv", scale(cal))
    save(dest / "lift_v.csv", [apply(r, fixed) for r in scores])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("derived", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    with args.derived.open() as inp:
        run(args.root, [json.loads(s) for s in inp], args.out)
