"""Read-only alignment of control stalls with the B gate, including aborted attempts."""

import argparse
import json
from pathlib import Path

import numpy as np

from rua.evaluation.r1 import percentiles
from rua.evaluation.r2 import table
from rua.evaluation.record import write_json
from rua.studio.native import SCENE, NativeModel


def evidence(folder, limits):
    events = [json.loads(x) for x in (folder / "ros.jsonl").read_text().splitlines()]
    phases = [(t, v) for t, k, v in events if k == "phase"]
    start = next((t for t, v in phases if v == "B_hold"), None)
    if start is None or not (folder / "sim2.bin").exists():
        return None
    end = next(t for t, v in phases if t > start)
    raw = table(folder, "sim2")
    controls = raw[(raw[:, 3] == 10) & (raw[:, 1] >= start) & (raw[:, 1] < end)]
    sim = np.diff(controls[:, 4]) * 1000
    elapsed = np.diff(controls[:, 1]) * 1000
    flag = np.abs(controls[:, 32:38]) >= limits
    indexes = np.flatnonzero(flag.any(axis=1))
    result = dict(
        n=len(controls),
        duration=end - start,
        sim_ms=percentiles(sim),
        elapsed_ms=percentiles(elapsed),
        stalled=int(sum(sim == 0)),
        limit_samples=len(indexes),
        per_axis=flag.sum(axis=0).tolist(),
        ctrl_peak=np.abs(controls[:, 32:38]).max(axis=0).tolist(),
        force_peak=np.abs(controls[:, 38:44]).max(axis=0).tolist(),
    )
    if len(indexes):
        first = indexes[0]
        result["first"] = float(controls[first, 1] - start)
        i = max(0, first - 15)
        result["before"] = [
            dict(
                time=float(c[1] - start),
                wall_ms=elapsed[j - 1],
                sim_ms=sim[j - 1],
                command=c[8:14].tolist(),
                velocity_command=c[14:20].tolist(),
                q=c[20:26].tolist(),
                dq=c[26:32].tolist(),
                ctrl=c[32:38].tolist(),
                force=c[38:44].tolist(),
            )
            for j, c in enumerate(controls[i : first + 3], i)
            if j
        ]
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ws", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    model = NativeModel(args.ws / SCENE)
    limits = model.model.actuator_ctrlrange[12:, 1]
    data = {}
    for f in sorted(Path("outputs").glob("E003-??/runs/*/manifest.json")):
        m = json.loads(f.read_text())
        if m.get("experiment_id") not in ("E003-R2", "E003-S1") or m["block"] != "confirm":
            continue
        if m["model"] != model.digest:
            raise ValueError("Model")
        a = evidence(f.parent, limits)
        data[f.parent.name] = a
        if a and a["limit_samples"]:
            print(f.parent.name[-8:], a["per_axis"], a["first"], a["sim_ms"]["max"])
    if args.output.exists():
        raise FileExistsError(args.output)
    write_json(args.output, data)


if __name__ == "__main__":
    main()
