"""Chronological read-only transfer check. R3 policy labels are used only after the stream."""

import csv
from pathlib import Path

import numpy as np
from check_e005 import ROOT, lines, need, read, sha

from rua.evaluation.r2 import table
from rua.evaluation.record import revision, run_dir, write_json
from rua.harness.motion import StopEvidence
from rua.studio.native import SCENE, NativeModel

ARCHIVE = Path("../rua-loco-mani/outputs/E003-R3")


def process(d, model, out, limits):
    ev = lines(d / "ros.jsonl")
    raw = table(d, "sim2")
    sim = np.fromfile(d / "sim.bin", dtype="<f8").reshape(-1, 32)
    need(len(sim) == sum(raw[:, 3] == 10) and (np.diff(sim[:, 0]) > 0).all(), d)
    need(read(d / "manifest.json")["model"] == model.digest, "model")
    stream = [(t, "request", None) for t, k, v in ev if k == "key" and v == "2"]
    need(len(stream) == 1, "requests")
    stream.extend((t, "ack", None) for t, k, v in ev if k == "mode" and v == "HOLD")
    stream.extend((row[1], "cycle", None) for row in raw if row[3] == 10)
    stream.extend((row[1], "use", None) for row in raw if row[3] == 9 and row[4] == 1)
    stream.extend((row[0], "physics", i) for i, row in enumerate(sim))
    stream.extend((t, "end", None) for t, k, v in ev if k == "phase" and v in ("end", "abort"))
    monitor = None
    transitions = []
    prior = False
    last_counts = None
    last_cycle = None
    ack_counts = None
    old = None
    for t, k, v in sorted(stream, key=lambda item: item[0]):
        if monitor is None:
            if k == "request":
                monitor = StopEvidence(t, 2.0, 1.5, limits["max_hold_tcp_drift_m"])
                monitor.prior_use = prior
                monitor.last_cycle = last_cycle
            elif k == "use":
                prior = True
            elif k == "cycle":
                last_cycle = t
            elif k == "physics":
                last_counts = sim[v, 4:6]
            continue
        if k == "ack":
            ack_counts = last_counts
        if k == "physics":
            counts = sim[v, 4:6]
            if ack_counts is not None and np.any(counts != ack_counts):
                monitor.feed(t, "use", None)
            last_counts = counts
            k, v = "tcp", model.read(sim[v, 7:])["tcp"][:3]
        verdict = monitor.feed(t, k, v)
        if old != verdict:
            transitions.append(dict(wall=t, **verdict))
            old = verdict
    write_json(out / (d.name + ".json"), transitions)
    m = monitor.motion.last
    return dict(
        id=d.name[-8:],
        **monitor.verdict(),
        ack_ms=(monitor.ack - monitor.requested) * 1000 if monitor.ack is not None else None,
        drift_mm=m.peak * 1000 if m else None,
        changes=len(transitions),
    )


def main():
    out = run_dir(ROOT, "native")
    print(out, flush=True)
    limits = read(Path("configs/experiments/E003.json"))
    model = NativeModel(Path("../wbc_mujoco_minimal") / SCENE)
    report = {
        r["id"]: r
        for r in csv.DictReader(Path("reports/E003_R3.csv").read_text().splitlines())
        if r["manifest"]
    }
    rows = []
    for d in sorted((ARCHIVE / "runs").iterdir()):
        pinned = report[d.name[-8:]]
        need(sha(d / "hashes.json") == pinned["hashes"], d)
        for k, h in read(d / "hashes.json").items():
            need(sha(d / k) == h, k)
        result = process(d, model, out, limits)
        rows.append(result)
        print(result, flush=True)
        if pinned["ack_ms"]:
            need(abs(float(pinned["ack_ms"]) - result["ack_ms"]) < 1e-6, "ack")
            need(abs(float(pinned["W0_peak_mm"]) - result["drift_mm"]) < 1e-6, "peak")
            need(result["old_stopped"] == "PASS" and result["world_position"] == "FAIL", "HOLD")
        else:
            need(result["ack"] == "FAIL" and result["old_stopped"] == "UNKNOWN", d)
    need(len(rows) == len(report) == 11, "slots")
    write_json(
        out / "summary.json",
        dict(
            **revision(), runs=rows, model=model.digest, script=sha(Path(__file__)), limits=limits
        ),
    )


if __name__ == "__main__":
    main()
