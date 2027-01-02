"""Exploratory carry-over of a single calibrated reset through pre-grasp docking.
Only the calibration pass reads archived targets, only from fixed non-panel G2 V.
At inference: published poses, walk-busy transitions and acknowledged displacements.
"""

import argparse
import json
import math
from pathlib import Path
from statistics import median

from research.r46c.archives import digest, pause_if_busy, require, save
from research.r46c.onset import TICK, read_at

from .contrast import errors
from .enrich import clip, prior_commands
from .history import FEED, selection
from .kinematics import cached, forward
from .recount import rows
from .sources import panel


def transform(start, end, xy):
    """XY of previous target after one body-follow segment."""
    a, yaw = start
    b, beta = end
    x = forward(a, yaw, xy) / 1000
    y = -(xy[0] - a[0]) * math.sin(yaw) + (xy[1] - a[1]) * math.cos(yaw)
    x = min(0.56, max(0.18, x))
    y = min(0.22, max(-0.22, y))
    return b[0] + x * math.cos(beta) - y * math.sin(beta), b[1] + x * math.sin(beta) + y * math.cos(
        beta
    )


def estimate(poses, commands, reset):
    def fk(j):
        value = poses[j][0]
        return cached(value[:3], value[3:7], value[7:])

    busy = [i for i, (_, b) in enumerate(poses) if b]
    xy = reset[:2]
    if busy:
        require(
            busy[0] > 3
            and busy == list(range(busy[0], busy[-1] + 1))
            and busy[-1] < len(poses) - 1,
            "unsupported walk sequence",
        )
        # FEED precedes receipt at tick t. First busy at t+1. Last busy is
        # the last 100 Hz publication before post-walk grace expires.
        xy = transform(fk(busy[0] - 1), fk(busy[-1]), xy)
    n = tuple(x + sum(p[j] for p in commands) for j, x in enumerate(xy))
    origin, heading = fk(-1)
    return dict(
        dock_first=busy[0] - 1 if busy else None,
        dock_last=busy[-1] if busy else None,
        proposed_x=n[0] * 1000,
        proposed_y=n[1] * 1000,
        carried=clip(forward(origin, heading, n)),
        no_transport=clip(
            forward(
                origin,
                heading,
                tuple(x + sum(p[j] for p in commands) for j, x in enumerate(reset[:2])),
            )
        ),
    )


def fit(inputs):
    bias = {}
    require(
        len(inputs) == 123 and all(r["block"].startswith("R44_G2_") for r in inputs),
        "calibration population",
    )
    for dock in (0, 1):
        g = [r for r in inputs if int(r["dock"]) == dock]
        # Same residual correction family without full pose reconstruction.
        require(all(float(r["level"]) > 0 for r in g), "ambiguous pre-clip predictor")
        bias[dock] = dict(
            level=median(560 + float(r["level"]) - float(r["signed_true"]) for r in g),
            reach=median(float(r["reach"]) - float(r["signed_true"]) for r in g),
        )
    return bias


def run(root, records, folder):
    ids = {p["source"] for p in panel()}
    history = {
        r["block"]: r for r in records if r["arm"] == "V" and r["cohort"] in ("r45M", "r44G2")
    }
    estimates = rows(folder / "lift_v.csv")
    train = [
        r | dict(reach=history[r["block"]]["reach"])
        for r in estimates
        if r["block"].startswith("R44_G2")
        and r["block"] not in ids
        and history[r["block"]]["status"] == "aligned"
    ]
    bias = fit(train)
    locations = {
        k["block"]: d
        for k, d, _ in selection(root)
        if k["arm"] == "V" and k["cohort"] in ("r45M", "r44G2")
    }
    resets = []
    for value in train:
        r = history[value["block"]]
        d = locations[value["block"]]
        with (d / "ticks.bin").open("rb") as ticks:
            resets.append(read_at(ticks, TICK, 2300 + int(r["shift"]))[9:12])
    reset = tuple(median(x) for x in zip(*resets, strict=True))
    out = []
    for item in estimates:
        k = item["block"]
        if not (k.startswith("R45_M_") or k in ids):
            continue
        pause_if_busy()
        d = locations[k]
        r = history[k]
        require(digest(d / "hashes.json") == r["seal"], "binding")
        tick = (r["walk_k"] - (2300 + int(r["shift"])) * 5 // 2) // 5 - r["rx_age_ms"] // 10
        seq = prior_commands(d, r, tick)
        with (d / "feed.bin").open("rb") as f:
            poses = [
                (v[8:15] + v[18:24], v[38])
                for v in FEED.iter_unpack(f.read((tick + 1) * FEED.size))
            ]
        result = estimate(poses, [v[2] for v in seq], reset)
        dock = int(result["dock_first"] is not None)
        require(dock == int(item["dock"]) and float(item["level"]) > 0, "support")
        b = bias[dock]
        out.append(
            dict(
                block=k,
                dock=str(dock),
                **result,
                level_cal=clip(560 + float(item["level"]) - b["level"]),
                reach_cal=clip(float(r["reach"]) - b["reach"]),
                simple=float(item["simple"]),
                corrected=float(item["corrected"]),
                clip=float(item["clip"]),
                endpoint_error=math.hypot(
                    result["proposed_x"] - r["old_x"], result["proposed_y"] - r["old_y"]
                ),
            )
        )
    require(len(out) == 110, "transfer")
    names = ("simple", "reach_cal", "level_cal", "corrected", "no_transport", "carried")
    save(
        folder / "carry_cal.csv",
        [
            dict(
                dock=k,
                level_offset=v["level"],
                reach_offset=v["reach"],
                reset_x=reset[0],
                reset_y=reset[1],
            )
            for k, v in bias.items()
        ],
    )
    save(folder / "carry_estimate.csv", out)
    save(
        folder / "carry_error.csv",
        errors("M", [r for r in out if r["block"].startswith("R45")], names)
        + errors("panel", [r for r in out if r["block"] in ids], names),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("derived", type=Path)
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    with args.derived.open() as f:
        run(args.root, [json.loads(x) for x in f], args.folder)
