"""Vary only time under uninterrupted HOLD. No actual successor or controller changes."""

import os
import sys
from pathlib import Path

import numpy as np
from campaign import batch
from forecast import scene
from paired import encode, eq, load, norm, obj, verify


def score(o):
    root = o / "tail"
    m = scene()
    results = []
    for v in obj(o / "sweeps.json")[1:]:
        path = root / v["name"]
        a = load(path)[0]
        c = load(o / "lab" / v["name"])[0]
        eq(a[: len(c)], c)
        check = verify(path, m)
        assert all(a[v["brake"] :, 2] == 3)
        sensor = a[v["brake"] :, 91:94] * 1000
        rows = {}
        for method, info in v["shadows"].items():
            j = round(info["wait"] * 500)
            d = norm(sensor[j:] - sensor[j])
            np.testing.assert_allclose(
                max(d[: len(c) - v["brake"] - j]), info["remaining"], atol=1e-9
            )
            over = np.flatnonzero(d > 0.5)
            rows[method] = dict(
                wait=info["wait"],
                first_over=over[0] * 0.002 if len(over) else None,
                max_error=max(d),
                fixed_horizons={str(t): max(d[: round(t * 500) + 1]) for t in (0.1, 0.5, 1, 2, 4)},
            )
        results.append(
            dict(
                name=path.name,
                observed=(len(sensor) - 1) * 0.002,
                check=check,
                methods=rows,
                creep=sensor[-1] - sensor[1000],
                base=1000 * (a[-1, 6:9] - a[v["brake"] + 1000, 6:9]),
                dq=max(abs(a[-1, 25:31] - a[v["brake"] + 1000, 25:31])),
            )
        )
        np.savetxt(
            root / (v["name"] + ".csv"),
            np.c_[np.arange(len(sensor)) * 0.002, sensor],
            delimiter=",",
            fmt="%.9f",
            header="time,x,y,z",
            comments="",
        )
    (o / "tail.json").write_text(encode(results))


def run(o):
    import shutil

    root = o / "tail"
    lab = o / "lab"
    cases = {
        v["name"]: dict(obj(lab / v["name"] / "scenario.json"), duration=600)
        for v in obj(o / "sweeps.json")[1:]
    }
    if not root.exists():
        root.mkdir()
        (root / "build").mkdir()
        for f in ("build/testbed", "build.py", "cal.json", "launch.py", "agent.py", "settle.py"):
            shutil.copy2(lab / f, root / f)
        (root / "design.json").write_text(encode(cases))
    assert obj(root / "design.json") == cases
    batch(root, {k: cases[k] for k in sys.argv[1:]} if sys.argv[1:] else cases)


if __name__ == "__main__":
    o = Path(os.environ["O"])
    if "--score" not in sys.argv:
        run(o)
    score(o)
