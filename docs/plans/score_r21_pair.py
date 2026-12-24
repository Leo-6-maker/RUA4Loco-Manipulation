"""Decompose matched static errors on a pre-aligned window. No admission logic."""

import argparse
import json
import math
from pathlib import Path


def vector(v):
    if (
        not isinstance(v, list)
        or len(v) != 3
        or not all(type(x) in (int, float) and math.isfinite(x) for x in v)
    ):
        raise ValueError("expected a finite world XYZ vector in metres")
    return v


def rms(trace, ref):
    return math.sqrt(math.fsum(math.dist(row, ref) ** 2 for row in trace) / len(trace))


def score(doc):
    if doc["frame"] != "world" or doc["unit"] != "m" or doc["phase"] != "static_B":
        raise ValueError("world metres in static_B only")
    t = doc["time_s"]
    if (
        not isinstance(t, list)
        or len(t) < 2
        or not all(type(x) in (int, float) and math.isfinite(x) for x in t)
        or any(x >= y for x, y in zip(t, t[1:], strict=False))
    ):
        raise ValueError("one shared strictly increasing relative time grid required")
    n, i = doc["N"], doc["I"]
    if (
        not all(isinstance(r["run"], str) and r["run"].strip() for r in (n, i))
        or n["run"].strip() == i["run"].strip()
    ):
        raise ValueError("two distinct run IDs required")
    for r in (n, i):
        if not isinstance(r["tcp"], list) or len(r["tcp"]) != len(t):
            raise ValueError("aligned static observations required")
        for point in r["tcp"]:
            vector(point)
    rn, ri, gi = vector(n["reset"]), vector(i["reset"]), vector(i["goal"])
    a, b, c = rms(n["tcp"], rn), rms(i["tcp"], ri), rms(i["tcp"], gi)
    shift = math.dist(ri, gi)
    values = {
        "N_reset_rms": a,
        "I_reset_rms": b,
        "I_goal_rms": c,
        "anchor_distance": shift,
        "apparent_gain": a - c,
        "reset_frame_gain": a - b,
        "rescoring_gain": b - c,
        "unchanged_path_lower_bound_on_I_trace": max(0.0, b - shift),
    }
    if not all(math.isfinite(x) for x in values.values()) or abs(b - c) > shift + 1e-10:
        raise ValueError("nonfinite or inconsistent error decomposition")
    return {
        "scope": "descriptive_only",
        "unit": "mm",
        "samples": len(t),
        "metrics": {k: 1000 * v for k, v in values.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    print(json.dumps(score(json.loads(args.input.read_text(encoding="utf-8"))), allow_nan=False))
