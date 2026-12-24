"""Compile an offline viewer. Every displayed pose comes from physical replay."""

import csv
import json
import sys
from pathlib import Path

import numpy as np


def mat(x):
    return np.asarray(x).round(4).tolist()


def specimen(d, body):
    a = np.load(d / "track.npz")
    p = a["p"][::10]
    data = dict(
        key=d.name,
        z=mat(p[:, 2]),
        p=mat(p),
        ref=mat(a["target"][::10, 2]),
        abs=mat(a["abs_error"][::10]),
        goal=mat(a["requested"]),
    )
    if body:
        xyz = np.load(d / "bones.npz")["xyz"]
        data["bones"] = mat(1000 * xyz[-len(p) - 4 : -4])
        assert len(data["bones"]) == len(p)
        assert np.max(abs((np.array(data["bones"])[:, -1] - data["bones"][0][-1]) - p)) < 0.0002
    return data


def packet(d):
    a = np.load(d.with_suffix(".npz"))["trace"]
    events = json.loads(d.with_suffix(".json").read_text())
    xyz = (a[:, 1:4] - a[:, 13:16]) * 1000
    return dict(
        xyz=mat(xyz),
        gap=mat(np.linalg.norm(xyz, axis=1)),
        who=mat(a[:, -2]),
        events=[r[:3] for r in events if r[1] not in ("schedule", "issue", "end", "retired")],
    )


def build(o, path):
    scenes = {}
    for sense in ["Up", "Down"]:
        runs = [o / "pair" / ("p0_" + sense + "_" + m) for m in ["feedback", "fixed", "raw"]] + [
            o / "pair/p0_H"
        ]
        scenes[sense] = [specimen(d, i == 0) for i, d in enumerate(runs)]
    for sense, key in [("Plus", "Zp"), ("Minus", "Zn")]:
        scenes[sense] = [specimen(o / ("g0" + k), i == 0) for i, k in enumerate([key, "M", "H"])]
    design = json.loads((o / "bmain/design.json").read_text())
    b = {
        s: {m: packet(o / "bmain" / f"101_{s}_{m}") for m in design["methods"]}
        for s in design["scenes"]
    }
    lags = {}
    with (o / "brake_summary.csv").open() as f:
        for r in csv.DictReader(f):
            a = np.load(o / "brake" / f"101_{r['tick']}_{int(r['lag_ms']) // 20}.npz")["trace"]
            r["gap"] = mat(1000 * np.linalg.norm(a[:, 1:4] - a[:, 13:16], axis=1))
            lags.setdefault(r["tick"], []).append(r)
    data = json.dumps(dict(A=scenes, B=b, C=lags), separators=(",", ":"), allow_nan=False)
    page = Path(__file__).with_name("review.html").read_text()
    path.write_text(page.replace("/*DATA*/null", data))


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
