"""Independent window and assigned-pair estimators."""

import collections
import math

import numpy as np


def peak(trace, end):
    if end < 500 or end >= len(trace):
        raise ValueError("incomplete second")
    w = trace[end - 500 : end + 1]
    if not np.isfinite(w).all():
        raise ValueError("missing physics")
    return float(max(w))


def ci(net, n):
    return [
        max(-1.0, net / n - math.sqrt(2 * math.log(40) / n)),
        min(1.0, net / n + math.sqrt(2 * math.log(40) / n)),
    ]


def totals(rows, arm, other):
    table = collections.Counter()
    for pair in rows:
        a, b = pair[arm], pair[other]
        table[
            "both"
            if a["clean"] and b["clean"]
            else "left"
            if a["clean"]
            else "right"
            if b["clean"]
            else "neither"
        ] += 1
    n = len(rows)
    net = table["left"] - table["right"]
    return dict(
        n=n,
        both=table["both"],
        left=table["left"],
        right=table["right"],
        neither=table["neither"],
        gain=net / n,
        interval=ci(net, n),
        missing_bounds=[
            (net - sum(int(not p[other]["known"]) for p in rows)) / n,
            (net + sum(int(not p[arm]["known"]) for p in rows)) / n,
        ],
    )
