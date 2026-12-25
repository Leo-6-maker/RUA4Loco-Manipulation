"""Unmodified model. Enumerate forbidden geometry pairs at every available sensor tick."""

import csv
import os
import subprocess
import sys
from pathlib import Path

import mujoco
import numpy as np
from paired import encode
from quant28 import markers
from r7_common import BENCH

o = Path(os.environ["O"])
prior = Path(os.environ["P28"])
out = o / "distances"
exe = out / "probe"


def prepare():
    out.mkdir()
    table = {}
    with (Path(os.environ["E"]) / "clearance.csv").open() as f:
        for r in csv.DictReader(f):
            a, b = int(r["i"]), int(r["j"])
            table[a, b] = float(r["contact_margin"])
    assert len(table) == 403
    (out / "pairs.txt").write_text("".join(f"{a} {b} {v}\n" for (a, b), v in table.items()))
    lib = Path(mujoco.__file__).parent
    subprocess.run(
        [
            "c++",
            "-O2",
            "-I" + str(lib / "include"),
            str(Path(__file__).with_name("clearance.cpp")),
            str(lib / "libmujoco.so.3.2.7"),
            "-Wl,-rpath," + str(lib),
            "-o",
            str(exe),
        ],
        check=True,
    )


def scan(d, name):
    if (out / (name + ".json")).exists():
        return
    marks = markers(d)
    first = next(k for n, k, v in marks if n == "reset_OCS2")
    end = marks[-1][0] if marks[-1][0] == "simulation_end" else "short"
    f = out / (name + ".csv")
    points = out / (name + ".bin")
    subprocess.run(
        [exe, BENCH / "scene.xml", out / "pairs.txt", d / "states.bin", str(first), f, points],
        check=True,
    )
    a = np.fromfile(points, dtype="<f8").reshape(-1, 17)
    pairs = np.loadtxt(f, delimiter=",", skiprows=1)
    ix = np.argmin(pairs[:, 5])
    assert len(pairs) == 403 and abs(min(a[:, 14]) - pairs[ix, 5]) < 1e-9
    z = dict(
        case=name,
        status=end,
        first=first,
        phases=marks,
        frames=len(a),
        pair=pairs[ix, :2],
        k=pairs[ix, 2],
        margin_mm=pairs[ix, 4] * 1000,
        raw_mm=pairs[ix, 3] * 1e3,
        net_mm=pairs[ix, 5] * 1e3,
    )
    for n, h, _v in marks:
        if n == "HOLD":
            p = a[int(h) - first :, 1:4] * 1000
            z.update(
                tail_frames=len(p), sweep=max(np.linalg.norm(p - p[0], axis=1)), end=p[-1] - p[0]
            )
    (out / (name + ".json")).write_text(encode(z))
    print(
        name,
        z["pair"],
        round(z["net_mm"], 5),
        end,
        z.get("tail_frames"),
        round(z.get("sweep", 0), 3),
        flush=True,
    )


if __name__ == "__main__":
    for k in sys.argv[1:]:
        if k == "build":
            prepare()
        else:
            parent = prior / "line" if k == "prior" else o / k
            for d in sorted(parent.iterdir()):
                if not (d / "markers.csv").exists():
                    continue
                if k in ("line", "prior") and not (d / "after.json").exists():
                    continue
                if k == "prior" and (not d.name.endswith(("R", "Y", "Z", "Q"))):
                    continue
                if not any(n == "reset_OCS2" for n, _, _ in markers(d)):
                    continue
                scan(d, k + "-" + d.name)
