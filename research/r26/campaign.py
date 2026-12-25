"""Controlled matches. The reader can fail independently and never sits on the stop path."""

import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
from forecast import get_gains, scene, trajectory


def matrix():
    group = {}
    for name, ph, shift, prior, brake, z in [
        ("N", 0, -12, None, 160, 3),
        ("P", 3, 24, [0, 0, 5], 125, -3),
        ("D", 2, -30, [0, 0, -5], 105, 3),
        ("F", 1, 8, [0, 0, 5], 360, 3),
        ("G", 2, 16, [0, 0, -5], 360, -3),
        ("K", 3, -20, None, 280, -3),
    ]:
        for letter, kind in [("A", "observe"), ("B", "fixed"), ("C", "quiet"), ("D", "predicted")]:
            group[name + letter] = dict(
                phase=ph,
                shift=shift,
                prior=prior,
                brake=brake,
                delta=[0, 0, z],
                duration=220 if letter == "A" else 1100,
                method=kind,
                paced=False,
                intent="relative",
            )
        if name in ["F", "G"]:
            group[name + "S"] = dict(group[name + "C"], normal=True, method="same", duration=390)
        if name in ["N", "D"]:
            group[name + "W"] = dict(
                group[name + "C"], intent="world", delta=[0, 0, 0], duration=220
            )
        if name in ["N", "F"]:
            for k in ("C", "D"):
                group[name + "async" + k] = dict(group[name + k], paced=True)
    return group


def sample(path, s, done):
    # A low-rate independent reader watches flushed bytes in the simulation journal.
    m = scene()
    gains = get_gains(Path(os.environ["W"]))
    prior = path / "states.bin"
    stop = (2300 + s["shift"] + s["brake"] * 2) * 5 // 2
    index = (stop // 100 - 2) * 100
    while not done.wait(0.01):
        if not prior.exists() or prior.stat().st_size < (index + 1) * 134 * 8:
            continue
        t = time.monotonic_ns()
        with prior.open("rb") as stream:
            stream.seek(index * 134 * 8)
            a = np.frombuffer(stream.read(134 * 8), dtype="<f8")
        assert a[0] == index and a[2] == 2 and a[4] == 15 and a[5] == 0
        pathpred, eq, dynamic, qeq = trajectory(m, *gains, a[6:33], a[33:59])
        with (path / "forecast.npz").open("xb") as f:
            np.savez(f, step=index, curve=pathpred, equilibrium=eq, joints=dynamic, qeq=qeq)
            f.flush()
            os.fsync(f.fileno())
        (path / "forecast.json").write_text(
            json.dumps(dict(step=index, stop=stop, read=t, done=time.monotonic_ns()))
        )
        return


def batch(o, cases):
    sys.path.insert(0, str(o))
    from launch import run

    for name, spec in cases.items():
        done = threading.Event()
        worker = threading.Thread(target=sample, args=(o / name, spec, done), daemon=True)
        if spec["method"] == "observe":
            worker.start()
        try:
            run(o, name, spec)
        finally:
            done.set()
            if worker.ident:
                worker.join()


if __name__ == "__main__":
    out = Path(os.environ["O"]) / "lab"
    cases = matrix()
    key = out / "frozen.json"
    if not key.exists():
        key.write_text(json.dumps(cases, indent=2))
    assert json.loads(key.read_text()) == cases
    batch(out, {k: cases[k] for k in sys.argv[1:]})
