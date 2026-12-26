"""A second, independently confirmed increment. Numerical copy only."""

import json
import sys
from pathlib import Path

import numpy as np
from build import sha
from experiment import run
from skill import calibration, propose

BLOCKS = [(2, -32), (0, 38), (3, 12), (1, -8)]


def register(o):
    d = o / "pair"
    j, drift = calibration(o)
    cells = []
    for i, (ph, shift) in enumerate(BLOCKS):
        cells.append([f"p{i}_H", ph, -1, 0, shift, 0, 0, 0, 0, 1])
        for sense, sign in [("Up", 1), ("Down", -1)]:
            u = propose([0, 0, sign * 5], j, drift)
            for method, m in [("raw", 1), ("fixed", 2), ("feedback", 3)]:
                cmd = [0, 0, 10 * sign] if m == 1 else u
                cells.append([f"p{i}_{sense}_{method}", ph, 2, 0, shift, 0, *cmd, m])
    with (d / "gain.txt").open("x") as f:
        np.savetxt(f, np.linalg.inv(j))
    spec = dict(
        cells=cells,
        gain=sha(d / "gain.txt"),
        goals="Signed 10 mm world Z. Each reference change <=10 mm. One direct or two increments, no overwrite.",
        qualification="all 201 observed servo samples in final second of first increment within 0.5 mm 3-D of physical half goal, previous trajectory elapsed",
        endpoint="3-D relative miss <=0.5 mm at t=7 s. Also test t=6 to 7 s. Absolute gates unchanged.",
    )
    with (d / "design.json").open("x") as f:
        json.dump(spec, f, indent=2)
    for cell in cells:
        if sha(d / "gain.txt") != spec["gain"]:
            raise RuntimeError("gain changed")
        run(d, *cell)


if __name__ == "__main__":
    register(Path(sys.argv[1]).resolve())
