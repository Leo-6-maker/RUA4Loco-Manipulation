"""Native time reconstruction and motor persistence stress in detached MuJoCo only."""

import json
import os
import subprocess
import sys
from pathlib import Path

import mujoco
import numpy as np
from branches import digest, here, load, markers, o, obj, original
from clearance import domain, forbidden
from forecast import scene
from r7_common import BENCH

root = o / "timing"
binary = root / "probe"


def build():
    root.mkdir(exist_ok=True)
    lib = Path(mujoco.__file__).parent
    subprocess.run(
        [
            "c++",
            "-O3",
            "-std=c++17",
            "-I" + str(lib / "include"),
            str(here / "contact.cpp"),
            str(lib / "libmujoco.so.3.2.7"),
            "-Wl,-rpath," + str(lib),
            "-o",
            str(binary),
        ],
        check=True,
    )
    pairs = list(forbidden(scene()))
    assert len(pairs) == 403
    (root / "pairs.txt").write_text("".join(f"{a} {b} {c}\n" for a, b, c in pairs))


def data(key):
    if key[0] in "PN":
        d = original(key)
        a, b = load(d)
        k, drive = next((k, n) for name, k, n in markers(d) if name == "reset_OCS2")
        h = next(k for name, k, n in markers(d) if name == "HOLD")
        at = b[:, 0].astype(int)
        assert (a[:, 0] == np.arange(len(a))).all() and (
            a[:, 59:79] == np.repeat(a[at, 59:79], np.diff(at, append=len(a)), axis=0)
        ).all()
        sel = (at >= k) & (at <= h)
        return np.c_[at, np.diff(at, append=len(a)), sel, a[at, 6:79]], dict(
            file=str(d), sha=digest(d / "states.bin"), start=k, last=len(a) - 1, hold=h, wall=None
        )
    if key == "A1":
        d = Path(os.environ["P28"]) / "A1"
    elif key == "R30":
        d = o / "A1"
    else:
        (d,) = Path(os.environ["G"]).glob("c*/" + key)
    s = obj(d / "score.json")
    f = d / "runs" / s["run"] / "hand.map"
    raw = np.memmap(f, mode="r", dtype="<f8").reshape(-1, 224)
    n, bad, pending = raw.view("<u8")[0, :3]
    assert not bad and not pending
    h = raw[1 : n + 1]
    t = h[:, 0]
    k = np.rint(h[:, 1] / 0.002).astype(int)
    assert np.max(abs(k * 0.002 - h[:, 1])) < 1e-8 and np.all(np.diff(k) >= 0)
    phases = s["phases"]
    end = s["tail_end"] if key == "R30" else phases.get("end", phases.get("abort"))
    sel = (t >= s["mode"]) & (t <= end)
    timing = np.flatnonzero(sel)
    start = timing[0]
    last = timing[-1]
    hold = np.searchsorted(t, s["chain"]["change"])
    return np.c_[k, np.diff(k, append=k[-1]), sel, h[:, 16:89]], dict(
        file=str(f),
        sha=digest(f),
        start=int(k[start]),
        last=int(k[last]),
        hold=int(k[hold]),
        wall=t.tolist(),
        change=s["chain"]["ms"]["change"],
        qualified=s["qualified"],
        max_wall_ms=float(np.diff(t[sel]).max() * 1000),
        raw_rows=len(h),
    )


def run(key, depth):
    d = root / key
    matrix, meta = data(key)
    d.mkdir()
    matrix.astype("<f8").tofile(d / "input.bin")
    (d / "meta.json").write_text(json.dumps(meta))
    subprocess.run(
        [binary, BENCH / "scene.xml", root / "pairs.txt", d, str(depth)]
        + (["late"] if key == "R30" else []),
        check=True,
    )
    score(key)


def score(key):
    d = root / key
    meta = obj(d / "meta.json")
    rows = np.fromfile(d / "input.bin").reshape(-1, 76)
    base = np.fromfile(d / "baseline.bin").reshape(-1, 60)
    k = meta["start"]
    u = base[k : min(len(base), meta["last"] + 1)]
    q = domain(u[:, :27], u[:, 30:33])
    hist = np.bincount(rows[rows[:, 2] == 1, 1].astype(int)).tolist()
    summary = dict(
        checkpoints=len(rows),
        steps=len(base),
        hist=hist,
        min_clearance_mm=float(1000 * u[:, 54].min()),
        non_support=int(np.sum(u[:, 53] != 15)),
        checked=len(u),
        trajectory=q,
    )
    if (d / "first.bin").stat().st_size:
        e = np.genfromtxt(d / "events.csv", names=True, delimiter=",")
        bad = e[e["status"] > 0]
        win = bad[bad["steps"].argmin()]
        first = np.fromfile(d / "first.bin").reshape(-1, 60)
        assert len(first) == 1 + win["steps"] and first[-1, 56] == win["mask"]
        assert np.array_equal(first[0, :53], base[int(win["k"]), :53])
        assert np.all(first[:-1, 56] == 15)
        summary.update(
            branches=len(e),
            faults=len(bad),
            status=np.bincount(e["status"].astype(int)).tolist(),
            first={k: float(win[k]) for k in e.dtype.names},
            coverage=domain(first[:, :27], first[:, 30:33]),
            by_steps={
                j: int(np.sum(bad["steps"] <= j)) for j in (3, 5, 8, 10, 15, 25, 50, 100, 250)
            },
            nearest=float(e["clear_through_m"].min() * 1000),
            min_root=float(e["min_z"].min()),
            min_slide=float(e["min_slide_sum"].min()),
            post_hold=int(np.sum(bad["k"] >= meta["hold"])),
            median=float(np.median(bad["steps"])),
            within=int(np.sum(bad["steps"] <= bad["observed"])),
        )
    (d / "audit.json").write_text(json.dumps(summary, allow_nan=False))
    print(key, hist, q["outside"], summary.get("first"), summary.get("by_steps"), flush=True)


if __name__ == "__main__":
    for name in sys.argv[1:]:
        if name == "build":
            build()
        elif name.startswith("="):
            score(name[1:])
        else:
            run(name, 251 if not name.startswith("-") else 0)
