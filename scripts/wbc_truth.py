"""Isolated evaluator. Reads raw streams and timestamp receipts, never agent results."""

import bisect
import math
import sys
from pathlib import Path

import numpy as np
from check_e005 import lines, need, read

from rua.evaluation.record import write_json


def evaluate(folder, receipts):
    raw = lines(folder / "ros.jsonl")
    timing = read(receipts)
    need(timing["episode"] == folder.name, "episode")
    start = timing["opened"]
    k = timing["source_event"]
    stamp, kind, pre = raw[k - 1]
    need(kind == "precheck" and stamp <= start, "timing")
    phase = next(w for w, tag, x in raw[:k] if tag == "phase" and x == "B_hold")
    need(
        stamp - phase >= 4.0 and all(a[0] <= b[0] for a, b in zip(raw, raw[1:], strict=False)),
        "clock",
    )
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    hand = np.memmap(folder / "hand.map", mode="r", dtype="<f8").reshape(-1, 224)
    n, fault = hand[0, :2].view("<u8")
    hand = hand[1 : int(n) + 1]
    need(
        not fault
        and len(hand) == len(sim)
        and np.array_equal(hand[:, 1], sim[:, 1])
        and np.array_equal(hand[:, 16:41], sim[:, 7:]),
        "aligned",
    )
    b = sim[(sim[:, 0] >= phase) & (sim[:, 0] <= stamp)]
    need(len(b) > 1 and np.all(b[-1, 1:6] > b[0, 1:6]) and (b[:, 6] == 0).all(), "integration")

    def inspect(seq, wall):
        t, topic, payload = raw[seq - 1]
        need(topic == "ee" and 0 <= t <= wall, "causal")
        u = bisect.bisect_right(hand[:, 0], t) - 1
        need(u >= 0, "sample")
        ref = hand[u]
        latest = {}
        for w, tag, x in raw[:seq]:
            if tag in ("ee", "obs", "odom", "ac", "bc", "policy", "arm", "mode"):
                latest[tag] = (w, x)
        ages = [t - latest[tag][0] for tag in ("obs", "odom", "ac", "bc", "arm")]
        good = (
            phase <= t
            and latest["mode"][1] == "WBC"
            and 0.15 < latest["odom"][1][2] < 0.5
            and ref[10] == 15
            and ref[11] == 0
            and 0 <= t - ref[0] <= 0.1
            and max(ages) <= 0.1
            and 0 <= t - latest["policy"][0] <= 0.25
            and len(payload[1]) == 7
            and all(math.isfinite(x) for x in payload[1])
            and not any(
                tag == "abort_cause" or (tag == "mode" and v != "WBC")
                for w, tag, v in raw[seq:]
                if w <= wall
            )
        )
        return dict(
            source=t,
            seq=seq,
            sim=float(ref[1]),
            age=wall - t,
            valid=bool(good),
            fresh=wall - t <= 0.1,
        )

    initial = inspect(timing["initial"], start)
    result = dict(initial=initial, delivered=False, status="UNKNOWN", first_possible=stamp)
    if not initial["valid"]:
        return result
    calls = timing["reads"]
    if not calls:
        return dict(result, status="FAIL", reason="NO_DELIVERY")
    need(
        len(calls) == 1 and calls[0]["source"] == folder.name and calls[0]["request"] == "status",
        "receipt",
    )
    item = calls[0]
    end = item["delivered"]
    final = inspect(item["seq"], end)
    good = (
        start <= item["wall"] <= end <= start + 0.50
        and final["fresh"]
        and final["valid"]
        and final["source"] <= item["wall"]
        and item["seq"] >= initial["seq"]
    )
    return dict(
        result,
        status="PASS" if good else "FAIL",
        delivered=True,
        final=final,
        first_possible=max(stamp, final["source"]),
        latency=end - start,
    )


if __name__ == "__main__":
    folder, receipt, out = map(Path, sys.argv[1:])
    need(not out.exists(), "immutable")
    write_json(out, evaluate(folder, receipt))
