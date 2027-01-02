"""Reconstruct the *recorded* first carry target from the IMU site, without simulation."""

import argparse
import csv
import math
from pathlib import Path

from .archives import cases, digest, load, pause_if_busy, require, save
from .motion import rotation
from .onset import STATE, TICK, read_at, step


def imu(r):
    # scene_two_station.xml:100,359-364. s[64:67] is not qpos[:3].
    rot = rotation(r[11:15])
    return tuple(
        r[8 + i] - 0.02557 * rot[i][0] + 0.04232 * rot[i][2] for i in range(3)
    ), math.atan2(rot[1][0], rot[0][0])


def clamp(v, lo, hi):
    return min(hi, max(lo, v))


def mapped(initial, current, goal):
    a, alpha = imu(initial)
    b, beta = imu(current)
    dx, dy = goal[0] - a[0], goal[1] - a[1]
    x = math.cos(alpha) * dx + math.sin(alpha) * dy
    y = -math.sin(alpha) * dx + math.cos(alpha) * dy
    u, v = clamp(x, 0.18, 0.56), clamp(y, -0.22, 0.22)
    return (
        (
            b[0] + math.cos(beta) * u - math.sin(beta) * v,
            b[1] + math.sin(beta) * u + math.cos(beta) * v,
            clamp(goal[2], 0.45, 0.74),
        ),
        x - u,
        y - v,
    )


def observe(folder, on):
    require(digest(folder / "hashes.json") == on["seal"], "wrong seal")
    manifest = load(folder / "hashes.json")
    for f in ("ticks.bin", "states.bin"):
        require(digest(folder / f) == manifest[f], "clock identity")
    d = int(on["walk_drive"])
    k = step(d)
    with (folder / "ticks.bin").open("rb") as t, (folder / "states.bin").open("rb") as s:
        prior = read_at(t, TICK, d - 1)
        rx = read_at(t, TICK, d)
        j = next(i for i in range(d + 1, d + 6) if read_at(t, TICK, i)[6] == 1)
        carry = read_at(t, TICK, j)
        require(
            abs(carry[5] - step(j) * 0.002) < 1e-7 and abs(carry[7] - carry[5]) < 1e-7,
            "binding clock",
        )

        def estimate(lag):
            return mapped(read_at(s, STATE, k - lag), read_at(s, STATE, step(j) - lag), prior[9:12])

        xyz, dx, dy = estimate(1)
        alt = estimate(0)[0]
        return dict(
            old_knots=int(prior[6]),
            rx_knots=int(rx[6]),
            bind_ms=2 * (step(j) - k),
            old_x=round(prior[9] * 1000, 5),
            clip_x=round(dx * 1000, 5),
            clip_y=round(dy * 1000, 5),
            target_dx=round(1000 * (carry[9] - prior[9]), 5),
            error_um=round(1e6 * math.dist(carry[9:12], xyz), 6),
            same_row_error_um=round(1e6 * math.dist(carry[9:12], alt), 6),
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("sources", nargs="+", type=Path)
    a = p.parse_args()
    db = {}
    for path in a.sources:
        with path.open() as f:
            for r in csv.DictReader(f):
                db[r["cohort"], r["order"]] = r
    rows = []
    for k, d, _, _ in cases(a.root, "all"):
        on = db.pop((k["cohort"], k["order"]))
        require(all(on[field] == val for field, val in k.items()), "join")
        if on["walk_k"]:
            pause_if_busy()
            rows.append(dict(**k, **observe(d, on)))
        else:
            rows.append(k)
    require(not db, "extra")
    save(a.output, rows)


if __name__ == "__main__":
    main()
