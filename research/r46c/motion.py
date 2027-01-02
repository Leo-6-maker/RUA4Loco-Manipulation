"""Read-only onset kinematics. An exact displacement decomposition, not force attribution."""

import argparse
import csv
import math
from pathlib import Path

from .archives import cases, digest, load, pause_if_busy, require, save
from .onset import STATE, read_at, step


def rotation(q):
    w, x, y, z = q
    require(abs(sum(v * v for v in q) - 1) < 1e-6, "base quaternion")
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)),
        (2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)),
        (2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)),
    )


def terms(a, b, site_a, site_b):
    """Delta TCP.x = translation + rigid rotation of initial lever + residual."""
    prior = rotation(a[11:15])
    now = rotation(b[11:15])
    lever = [site_a[15 + i] - a[8 + i] for i in range(3)]
    local = [sum(prior[i][j] * lever[i] for i in range(3)) for j in range(3)]
    rigid = sum(now[0][j] * local[j] for j in range(3)) - lever[0]
    dx = b[8] - a[8]
    tcp = site_b[15] - site_a[15]
    obj = b[49] - a[49]
    return dict(base=dx, rotation=rigid, arm=tcp - dx - rigid, tcp=tcp, obj=obj, relative=obj - tcp)


def sample(folder, on):
    require(digest(folder / "hashes.json") == on["seal"], "seal mismatch")
    hashes = load(folder / "hashes.json")
    for file in ("states.bin", "events.csv"):
        require(digest(folder / file) == hashes[file], "unverified")
    k = int(on["walk_k"])
    with (folder / "states.bin").open("rb") as s:
        frames = [read_at(s, STATE, j) for j in range(k, k + 247)]
    with (folder / "events.csv").open() as f:
        e = next(
            e
            for e in csv.DictReader(f)
            if e["event"] == "walk" and int(e["step"]) == k and e["id"] == on["walk_cid"]
        )
    duration = int(on["walk_live_ms"])
    speed = math.hypot(float(e["dx"]), float(e["dy"]))
    infer = int(on["walk_infer_k"]) - k
    drive = int(on["walk_drive"]) + 1
    while step(drive) < k + infer:
        drive += 1
    earliest = step(drive + 1) - k
    out = dict(
        nominal_mm=round(0.25 * speed * duration, 4),
        apply_bound_ms=2 * earliest,
        start_mask=int(frames[0][4]),
        mask_after=next((int(r[4]) for r in frames if r[4] != frames[0][4]), None),
    )
    for name, off in (
        ("infer", infer),
        ("apply_bound", earliest),
        ("t50", 25),
        ("t100", 50),
        ("t140", 70),
        ("replace", duration // 2),
    ):
        require(0 < off < 246, "short window")
        out.update(
            {
                name + "_" + t: round(1000 * v, 5)
                for t, v in terms(frames[0], frames[off], frames[0], frames[off]).items()
            }
        )
    out.update(
        {
            "t100_lag_" + t: round(1000 * v, 5)
            for t, v in terms(frames[0], frames[50], frames[1], frames[51]).items()
        }
    )
    return out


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
            rows.append(dict(**k, **sample(d, on)))
        else:
            rows.append(k)
    require(not db, "extra allocation")
    save(a.output, rows)


if __name__ == "__main__":
    main()
