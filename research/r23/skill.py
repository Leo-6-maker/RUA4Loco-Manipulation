"""Local response inverse for free-space, world-frame displacements. No joint access."""

import json
import sys
from pathlib import Path

import numpy as np
from experiment import run

GOALS = {"Up": [0, 0, 5], "Down": [0, 0, -5], "Oblique": [0, 1, 4], "Side": [1, 0, 0]}
TEST = [(3, -38), (0, -14), (1, 16), (2, 34)]


def endpoint(d):
    a = np.fromfile(d / "states.bin", dtype="<f8").reshape(-1, 134)
    assert len(a) == 7550 and a[-1, 3] == 1720
    return (a[7501, 91:94] - a[5751, 91:94]) * 1000


def calibration(d):
    j = np.stack(
        [
            (endpoint(d / ("g0" + axis + "p")) - endpoint(d / ("g0" + axis + "n"))) / 20
            for axis in "XYZ"
        ],
        axis=1,
    )
    return j, endpoint(d / "g0M")


def propose(goal, j, offset):
    u = np.linalg.solve(j, np.array(goal) - offset)
    if not np.isfinite(u).all() or np.linalg.norm(u) > 10:
        raise ValueError("outside reference envelope")
    return u.tolist()


def plan(o):
    j, drift = calibration(o)
    cells = []
    for i, (ph, shift) in enumerate(TEST):
        for task, goal in GOALS.items():
            for m in ("direct", "inverse"):
                u = goal if m == "direct" else propose(goal, j, drift)
                cells.append([f"t{i}_{task}_{m}", ph, 2, 0, shift, 0, *u])
    return dict(
        training="g0 only",
        goals=GOALS,
        J=j.tolist(),
        drift=drift.tolist(),
        criterion="3D endpoint residual <= 0.5 mm at +3.5 s. Also score entire final second. No absolute gate credit.",
        cells=cells,
    )


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    item = plan(out)
    with (out / "ext/test.json").open("x") as f:
        json.dump(item, f, indent=2)
    for cell in item["cells"]:
        run(out / "ext", *cell)
