"""Prepare a self-contained local inspection page and a per-attempt CSV."""

import csv
import json
import sys
from pathlib import Path

import numpy as np
from score import lines, read


def export(o):
    data = {}
    table = []
    for row in lines(o / "islands.jsonl"):
        case = row["case"]
        d = o / case
        cfg = read(d / "scenario.json")
        rec = dict(
            name=case,
            kind=cfg["kind"],
            phase=cfg["phase"],
            shift=cfg["shift"],
            attempt_s=(row["end"] - row["start"]) * 1e-9,
            complete=row["completed"],
            retry=case.endswith(("_v2", "_retry")),
        )
        if not row["completed"]:
            reason = (
                "hold client"
                if "hold" in case
                else next(
                    (r for r in (d / "island.log").read_text().splitlines() if "TERMINATED:" in r),
                    "technical",
                )
            )
            table.append(dict(**rec, reason=reason))
            continue
        if not (d / "metrics24.json").exists():
            continue
        result = read(d / "metrics24.json")
        table.append(
            rec
            | {k: (json.dumps(x) if isinstance(x, (dict, list)) else x) for k, x in result.items()}
        )
        pre = 350 * len(cfg.get("prep", []))
        dur = cfg["duration"]
        start = (2300 + cfg["shift"]) * 5 // 2
        path = np.load(d / "paths.npz")
        p = path["p"]
        delta = p[pre * 5 :] - p[pre * 5]
        abs_err = path["err"][pre * 5 :]
        if "case" in result:
            key = case.split("_")[1]
            des = [(0, [0, 0, 5]), (350, [0, 0, 10])]
            if result.get("cancel") is not None:
                des.append((result["cancel"], result["goal"]))
        else:
            key = case.split("_")[1] if "_" in case else "pilot"
            des = [
                (
                    i * (360 if "async" in cfg else 350),
                    np.sum(cfg["moves"][: i + 1], axis=0).tolist(),
                )
                for i in range(len(cfg["moves"]))
            ] or [(0, [0, 0, 0])]
        goals = np.zeros_like(delta)
        for t, v in des:
            goals[5 * t :] = v
        m = np.linalg.norm(goals - delta, axis=1)
        track = np.column_stack((delta, m, abs_err, goals))[::10]
        xyz = np.load(d / "bones.npz")["xyz"]
        # R23 replay stores positions at every tenth MuJoCo step.
        ix = (start + pre * 5 + np.arange(0, len(delta), 50)) // 10
        bodies = np.rint(xyz[ix] * 1000).astype(int)
        events = [
            [x["t"] - pre, x["event"], x.get("packet", "")]
            for x in lines(d / "client.jsonl")
            if x["t"] >= pre
            and x["event"]
            in ["command", "deny_next", "cut", "consume", "veto", "retired", "released", "deny"]
        ]
        data[case] = dict(
            name=case,
            kind=key,
            method=result["method"],
            goal=result["goal"],
            peak=result["window"],
            ok=result["success"],
            rms=result["rms"],
            delay=result.get("delay"),
            ms=result.get("exposure_ms"),
            duration=(dur - pre) / 100,
            writes=result["installations"] - len(cfg.get("prep", [])),
            track=track.round(4).tolist(),
            events=events,
            bones=bodies.tolist(),
        )
    fields = list(dict.fromkeys(k for r in table for k in r))
    with (o / "Ledger.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fields)
        writer.writeheader()
        writer.writerows(table)
    html = Path(__file__).with_name("review.html").read_text()
    (o / "Review.html").write_text(
        html.replace(
            "/*DATA*/{}", json.dumps(data, separators=(",", ":"), allow_nan=False)
        ).replace("/*NATIVE*/{}", json.dumps(read(o / "native_summary.json")))
    )
    print(len(table), len(data))


if __name__ == "__main__":
    export(Path(sys.argv[1]))
