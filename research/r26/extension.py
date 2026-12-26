"""Second-stage comparison. New F/Q and prediction use the same locked calibration."""

import json
import os
import sys
from pathlib import Path

import numpy as np
from campaign import batch, matrix


def second(root):
    cases = matrix()
    extra = {"NW2": cases["NW"]}
    a = np.fromfile(root / "pilot1/states.bin", dtype="<f8").reshape(-1, 134)
    target = json.loads((root / "pilot1/client.jsonl").read_text().splitlines()[-1])["goal"]
    bias = np.median(a[9680 + 1300 : 9680 + 1801, 91:94] * 1000 - target, axis=0).tolist()
    for prefix in "NPDFGK":
        base = cases[prefix + "C"]
        extra[prefix + "L"] = dict(base, method="fixed120")
        extra[prefix + "M"] = dict(base, method="measured")
    for p, ph, sh, b, prior in [
        ("X", 0, 33, 140, None),
        ("Y", 1, -22, 100, [0, 0, 5]),
        ("Z", 3, 14, 180, [0, 0, -5]),
    ]:
        v = dict(cases["NC"], phase=ph, shift=sh, brake=b, prior=prior)
        extra[p + "A"] = dict(v, method="observe", duration=220)
        extra[p + "raw"] = dict(v, method="measured")
        for j, kind in [("L", "fixed120"), ("M", "measured"), ("D", "predicted")]:
            extra[p + j] = dict(v, method=kind, bias=bias)
    return extra


if __name__ == "__main__":
    root = Path(os.environ["O"]) / "lab"
    p = root / "extension.json"
    x = second(root)
    if not p.exists():
        p.write_text(json.dumps(x, indent=2))
    assert json.loads(p.read_text()) == x
    batch(root, {k: x[k] for k in sys.argv[1:]})
