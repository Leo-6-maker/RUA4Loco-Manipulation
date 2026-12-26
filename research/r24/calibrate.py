"""Locked R23 data only, before R24 evaluation."""

import json
import sys
from pathlib import Path

import numpy as np


def fit(h):
    a = json.loads((h / "ext/test.json").read_text())
    r = dict(J=a["J"], drift=a["drift"], source="R23 ext g0, pair p0:3")
    for tag in ["Up", "Down"]:
        steps = []
        for p in range(4):
            t = (
                np.loadtxt(h / f"pair/p{p}_{tag}_feedback/targets.csv", delimiter=",", skiprows=1)[
                    :, 1:4
                ]
                * 1000
            )
            assert t.shape == (103, 3)
            steps.append(t[-1] - 2 * t[51] + t[0])
        r[tag] = np.median(steps, axis=0).tolist()
    return r


if __name__ == "__main__":
    print(json.dumps(fit(Path(sys.argv[1])), indent=2))
