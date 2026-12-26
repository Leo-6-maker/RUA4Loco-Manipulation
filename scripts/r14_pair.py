"""Read-only R14.2 cross-check of the closed native pair and the observation gap."""

import csv
import tempfile
from pathlib import Path

import numpy as np
from r7_common import lines, read, require, rows, sha
from r7_history import independent
from r10_campaign import index
from r14_score import runpath
from review_sys0 import hand

ROOT = Path("outputs/SYS0-R14.2")
SOURCE = ROOT / "c03"


def compare(folder):
    run = runpath(folder)
    ev = lines(run / "ros.jsonl")
    phases = {v: t for t, k, v in ev if k == "phase"}
    start = phases["R1_drift"]
    times = [t for t, k, v in ev if k in {"arm", "ee", "odom", "obs", "policy", "ac", "bc"}]
    before, after = max(t for t in times if t < start), min(t for t in times if t > start)
    pre = max(t for t, k, _ in ev if k == "precheck")
    preview = [t for t, k, _ in ev if k == "sys0_preview"]
    require(before <= pre < start < after, "unexpected event order")
    return dict(
        slot=folder.name,
        run=run.name,
        begin=before,
        end=after,
        callback_gap_ms=1000 * (after - before),
        final_precheck_to_preview_ms=1000 * (preview[0] - pre) if preview else "NA",
    )


def physical(folder):
    run = runpath(folder)
    h = hand(run)
    ev = lines(run / "ros.jsonl")
    original = read(folder / "review/independent.json")
    commands = [v for t, k, v in ev if k == "hand_sent"]
    end = next(t for t, k, v in ev if k == "phase" and v == "E_cancel")
    for i, (r, verdict) in enumerate(zip(commands, original, strict=True)):
        start = r["issued"]
        stop = min(start + 2.2, end, commands[i + 1]["issued"] if i + 1 < len(commands) else end)
        lo = int(h[:, 0].searchsorted(start)) - 1
        hi = int(h[:, 0].searchsorted(stop))
        with tempfile.TemporaryDirectory() as scratch:
            fresh = independent(Path(scratch) / "recheck", h, lo, hi, r["travel"])
        with np.load(folder / f"review/physical-{i + 1}/out.npz", allow_pickle=False) as old:
            require(
                set(fresh) == set(old.files)
                and all(np.array_equal(fresh[k], old[k]) for k in fresh),
                "score drift",
            )
        j = int(fresh["sampled_ms"].argmax())
        t = fresh["sim"]
        span = fresh["sampled_ms"][j]
        require(span == verdict["physical_ms"] and fresh["gap_mm"][j] == verdict["fk_mm"], "effect")
        yield dict(
            run=run.name,
            **verdict,
            from_sim_s=t[j] - span / 1000,
            to_sim_s=t[j],
            left_travel_mm=fresh["per_side_mm"][j, 0],
            right_travel_mm=fresh["per_side_mm"][j, 1],
            max_observation_gap_ms=np.diff(t).max() * 1000,
            cutoff_wall=stop,
        )


def projection(folder):
    run = runpath(folder)
    events = lines(run / "caller.jsonl")
    decision = next(x for x in events if x["kind"] in ("DENY", "SUBMIT_INTENT"))
    t = decision["mono_ns"] * 1e-9
    end = next(t for t, k, v in lines(run / "ros.jsonl") if k == "phase" and v == "E_cancel")
    with (SOURCE / "results" / folder.name / "samples.csv").open() as f:
        for r in csv.DictReader(f):
            delta = float(r["wall_s"]) - t
            if delta >= -0.15 and float(r["wall_s"]) < end:
                yield dict(
                    slot=folder.name,
                    run=run.name,
                    decision=decision["kind"],
                    since_decision_wall_s=delta,
                    **r,
                )


def main(dest):
    meta = read(SOURCE / "registration.json")
    require(sha(Path("outputs/SYS0-R14/seal.json")) == meta["previous_group"], "prior identity")
    for name in meta["slots"]:
        p = SOURCE / name
        require(
            index(p) == read(SOURCE / (name + ".seal")) and read(p / "verdict.json")["qualified"],
            name,
        )
    gaps = [compare(SOURCE / k) for k in meta["slots"]]
    print(gaps)
    effects = list(physical(SOURCE / "Q-A"))
    require(len(effects) == 3, "action count")
    trace = [row for k in ("Q-D", "Q-A") for row in projection(SOURCE / k)]
    rows(dest / "effects.csv", effects)
    rows(dest / "finger_pair.csv", trace)
    rows(dest / "latency.csv", gaps)
    print("Three independent physical projections reproduced exactly", len(trace), "paired samples")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as destination:
        main(Path(destination))
        for key, digest in index(Path(destination)).items():
            require(sha(ROOT / "final" / key) == digest, "derived data changed")
        print("Sealed pair tables match")
