"""Offline R27 geometry check for an active +5/-3 mm pair and a silent control.

Input is one aligned pair of complete, consecutive physical ticks. No robot I/O.
This does not authenticate timestamps, authority, command use or safety.
"""

import argparse
import json
import math
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse_run(run):
    require(isinstance(run["id"], str) and run["id"].strip(), "missing run id")
    points = []
    start = None
    for row in run["ticks"]:
        require(isinstance(row, list) and len(row) == 4, "expected [step,x,y,z]")
        step, *xyz = row
        require(type(step) is int and step >= 0, "invalid physics step")
        if start is None:
            start = step
        require(step == start + len(points), "missing, duplicate or reordered step")
        require(all(type(x) in (int, float) and math.isfinite(x) for x in xyz), "invalid TCP")
        points.append(tuple(xyz))
    return points


def measure(points, a_end, b_start, b_end, width):
    x0, y0, z0 = points[0]
    a_goal = (x0, y0, z0 + 0.005)
    b_goal = (x0, y0, z0 + 0.002)

    def peak(end, goal):
        return 1000 * max(math.dist(p, goal) for p in points[end - width : end + 1])

    a = peak(a_end, a_goal)
    b = peak(b_end, b_goal)
    result = {
        "a_peak_mm": a,
        "b_peak_mm": b,
        "b_final_error_mm": 1000 * math.dist(points[b_end], b_goal),
        "net_z_mm": 1000 * (points[b_end][2] - z0),
        "b_down_mm": 1000 * (points[b_start][2] - points[b_end][2]),
        "gap_drift_mm": 1000
        * max(math.dist(p, points[a_end]) for p in points[a_end : b_start + 1]),
        "gap_peak_to_a_goal_mm": 1000
        * max(math.dist(p, a_goal) for p in points[a_end : b_start + 1]),
    }
    require(all(math.isfinite(v) for v in result.values()), "nonfinite result")
    # Numerical slack only for binary conversion of a millimetre-scale boundary.
    result["a_geometry_ok"] = a <= 0.5 + 1e-9
    result["b_geometry_ok"] = b <= 0.5 + 1e-9
    return result


def score(data):
    require(data["schema"] == "rua.r27.fixed_pair.v1", "wrong schema")
    require(
        data["frame"] == "world" and data["unit"] == "m", "expected world coordinates in metres"
    )
    require(data["active"]["id"].strip() != data["silent"]["id"].strip(), "same run")
    dt, ae, bs, be = [data[k] for k in ("dt_ns", "a_end", "b_start", "b_end")]
    require(all(type(x) is int for x in (dt, ae, bs, be)), "expected integer step metadata")
    require(0 < dt <= 20_000_000, "helper expects a physical timestep up to 20 ms")
    width = 1_000_000_000 // dt
    require(
        0 < ae <= bs < be and min(ae, be - bs) * dt >= 1_000_000_000, "short or unordered windows"
    )
    metrics = {}
    for role in ("active", "silent"):
        points = parse_run(data[role])
        require(len(points) == be + 1, "incomplete window or unexpected tail")
        metrics[role] = measure(points, ae, bs, be, width)
    a, n = metrics["active"], metrics["silent"]
    delta = a["b_down_mm"] - n["b_down_mm"]
    require(math.isfinite(delta), "nonfinite contrast")
    return {
        "scope": "geometry_only",
        "tail_points": width + 1,
        "gap_sim_ms": (bs - ae) * dt / 1e6,
        **metrics,
        "extra_down_mm": delta,
        "geometry_contrast": a["a_geometry_ok"]
        and n["a_geometry_ok"]
        and a["b_geometry_ok"]
        and not n["b_geometry_ok"]
        and delta >= 2.0 - 1e-9,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pair", type=Path)
    args = cli.parse_args()
    try:
        result = score(json.loads(args.pair.read_text(encoding="utf-8")))
        print(json.dumps(result, allow_nan=False, indent=2))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
