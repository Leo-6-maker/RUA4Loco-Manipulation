"""Repeat the calibrated successor on the isolated paced worker."""

import json
import os
import sys
from pathlib import Path

from campaign import batch, matrix
from extension import second


def cases_for(root):
    a = second(root)
    bias = a["XM"]["bias"]
    cases = {
        k + "cal": dict(matrix()[k], bias=bias)
        for k in ["NasyncC", "NasyncD", "FasyncC", "FasyncD"]
    }
    cases.update({p + "worker": dict(a[p + "M"], paced=True) for p in "XYZ"})
    return cases


if __name__ == "__main__":
    root = Path(os.environ["O"]) / "lab"
    cases = cases_for(root)
    p = root / "async26.json"
    if not p.exists():
        with p.open("x") as stream:
            json.dump(cases, stream, indent=2)
    assert json.loads(p.read_text()) == cases
    batch(root, {k: cases[k] for k in sys.argv[1:]} if sys.argv[1:] else cases)
