"""Offline R29 world-pose metrics. Geometry only. Never grants robot authority."""

import argparse
import json
import math
from pathlib import Path


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def pose(values):
    check(isinstance(values, list) and len(values) == 7, "expected xyz and quaternion xyzw")
    check(all(type(v) in (int, float) and math.isfinite(v) for v in values), "nonfinite pose")
    q = values[3:]
    norm = math.hypot(*q)
    check(abs(norm - 1.0) <= 1e-3, "expected an approximately unit quaternion")
    return values[:3], tuple(v / norm for v in q)


def summarize(data):
    check(
        data["schema"] == "rua.r29.pose.v1" and data["frame"] == "world" and data["unit"] == "m",
        "expected R29 world poses in metres",
    )
    ref, quat = pose(data["reset_xyzw"])
    dt = data["step_ns"]
    check(
        type(dt) is int and 0 < dt <= 20_000_000, "helper requires full physics ticks up to 20 ms"
    )
    ticks = data["ticks"]
    check(isinstance(ticks, list) and ticks, "no ticks")
    first = ticks[0][0]
    check(type(first) is int and first >= 0, "invalid first step")
    end = data["active_end_step"]
    check(type(end) is int and first <= end < first + len(ticks), "invalid active end")
    cut = end - first
    check(cut * dt >= 1_000_000_000, "incomplete active second")
    hold = data.get("hold_request_step")
    if hold is not None:
        check(type(hold) is int and end <= hold < first + len(ticks), "invalid HOLD step")
    eps = 1e-9
    distances = []
    angles = []
    for index, row in enumerate(ticks):
        check(
            isinstance(row, list)
            and len(row) == 8
            and type(row[0]) is int
            and row[0] == first + index,
            "expected consecutive integer physics ticks",
        )
        x, q = pose(row[1:])
        mm = 1000 * math.dist(x, ref)
        check(math.isfinite(mm), "invalid distance")
        distances.append(mm)
        dot = abs(math.fsum(a * b for a, b in zip(q, quat, strict=True)))
        angles.append(math.degrees(2 * math.acos(min(1.0, dot))))
    tail = slice(cut - 1_000_000_000 // dt, cut + 1)
    xyz = max(distances[tail])
    deg = max(angles[tail])
    start = cut + 1
    while start and distances[start - 1] <= 10 + eps:
        start -= 1
    result = {
        "scope": "sampled_geometry_only",
        "active_final_mm": distances[cut],
        "active_final_deg": angles[cut],
        "tail_peak_mm": xyz,
        "tail_peak_deg": deg,
        "tail_position_ok": xyz <= 10 + eps,
        "tail_pose_5deg_ok": xyz <= 10 + eps and deg <= 5 + eps,
        "in_band_tail_span_s": None if start > cut else (cut - start) * dt / 1e9,
        "hold": None,
    }
    if hold is not None:
        h = hold - first
        anchor = ticks[h][1:4]
        after = distances[h:]
        out = next((j for j, v in enumerate(after) if v > 10 + eps), None)
        sweep = 1000 * max(math.dist(row[1:4], anchor) for row in ticks[h:])
        check(math.isfinite(sweep), "invalid sweep")
        result["hold"] = {
            "observed_ms": (len(after) - 1) * dt / 1e6,
            "first_outside_ms": None if out is None else out * dt / 1e6,
            "outside_at_request": out == 0,
            "final_observed_error_mm": after[-1],
            "max_tcp_excursion_from_request_mm": sweep,
            "position_1s": False
            if out is not None and out * dt <= 1_000_000_000
            else (True if (len(after) - 1) * dt >= 1_000_000_000 else None),
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                summarize(json.loads(args.trace.read_text(encoding="utf-8"))),
                allow_nan=False,
                indent=2,
            )
        )
    except (ValueError, KeyError, TypeError, OverflowError, IndexError, OSError) as error:
        parser.error(str(error))
