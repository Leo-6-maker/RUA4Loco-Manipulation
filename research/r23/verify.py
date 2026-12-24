"""Portable check on an extracted R23 data bundle. Python 3.11+ and NumPy only."""

import csv
import json
import sys
from pathlib import Path

import numpy as np
from outcomes import score


def rows(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def verify(o):
    a = rows(o / "A.csv") + rows(o / "segments.csv")
    assert len(a) == 94 and len({r["name"] for r in a}) == 94
    for r in a:
        k = r["name"]
        group = "pair" if k.startswith("p") else "ext" if k.startswith("t") else ""
        z = np.load(o / group / k / "track.npz")
        p = z["p"]
        miss = np.linalg.norm(p - z["requested"], axis=1)
        err = z["abs_error"]
        assert len(p) == (3501 if group == "pair" else 1751)
        assert np.linalg.norm(p[0]) == 0
        x = [*p[-1], miss[-1], miss[-501:].max(), np.sqrt(np.mean(err**2)), max(err)]
        np.testing.assert_allclose(
            x,
            [float(r[q]) for q in "x y z residual hold_residual rms peak".split()],
            atol=1e-10,
            rtol=0,
        )
    for method in ("direct", "inverse", "raw", "fixed", "feedback"):
        rr = [r for r in a if r["name"].endswith("_" + method)]
        print(
            method,
            len(rr),
            "median 3D endpoint mm",
            np.median([float(r["residual"]) for r in rr]),
            "last second within 0.5 mm",
            sum(float(r["hold_residual"]) <= 0.5 for r in rr),
        )
    b = rows(o / "bmain.csv")
    assert len(b) == 1100
    for r in b:
        p = o / "bmain" / ("_".join(r[q] for q in ("seed", "scene", "method")))
        metrics = score(
            np.load(p.with_suffix(".npz"))["trace"], json.loads(p.with_suffix(".json").read_text())
        )
        for name, value in metrics.items():
            if value is None:
                assert not r[name]
            else:
                assert abs(float(r[name]) - value) < 1e-8
    for m in ("XC", "Wait1", "XD", "Check", "Stop"):
        rr = [r for r in b if r["method"] == m]
        print(
            m,
            {
                k: sum(int(r[k]) for r in rr)
                for k in ("old_motion", "task", "clean_task", "clean_timely")
            },
        )
    c = rows(o / "brake.csv")
    assert len(c) == 400
    for r in c:
        path = o / "brake" / ("_".join(r[q] for q in ("seed", "issued", "delay")) + ".npz")
        a = np.load(path)["trace"]
        d = 1000 * np.linalg.norm(a[:, 1:4] - a[:, 13:16], axis=1)
        t = int(r["issued"])
        assert min(d[: t + 1]) >= 15 and int(min(d[t:]) < 15) == int(r["entered"])
    print("Verified", 94, "Go2-X5 tracks, 1100 E002 handoffs, 400 cancellation probes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("requires assertions")
    verify(Path(sys.argv[1] if len(sys.argv) > 1 else "."))
