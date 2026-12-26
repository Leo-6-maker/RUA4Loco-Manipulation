"""Replay-only contract checks. Uses the actual deployed cursor with recorded poll times."""

import json
import os
import struct
import sys
import types
from pathlib import Path

import numpy as np


def check(o, q):
    sys.path.insert(0, str(o / "observer"))
    sys.path.append(str(Path.cwd() / "research/r24"))
    import frames25
    from shadow import original

    fresh = original()
    (d,) = (q / "A0/runs").iterdir()
    history = {x["event"]: x for x in map(json.loads, open(d / "early.jsonl"))}
    arm = history["ARMABLE"]
    start = arm["hand"]
    stop = history["LATCH"]["ns"]
    stamps = (
        [arm["ns"]]
        + [
            r["hi"]
            for r in map(json.loads, open(d / "brackets.jsonl"))
            if r["event"] == "POLL" and arm["ns"] < r["hi"] < stop
        ]
        + [stop]
    )
    data = bytearray((d / "hand.map").read_bytes()[: 224 * 8 * (start + 40)])
    h = np.frombuffer(data, dtype="<f8").reshape(-1, 224)
    timeline = h[start:, 0].copy()
    scenarios = {}
    for mode in [
        "all",
        "frozen",
        "overdue",
        "gap",
        "rewind",
        "support",
        "pending",
        "order",
        "bad_identity",
        "nonfinite",
    ]:
        raw = bytearray(data)
        x = np.frombuffer(raw, dtype="<f8").reshape(-1, 224)
        if mode == "support":
            x[start + 4, 10] = 7
        if mode == "order":
            x[start + 2, 0] = x[start + 1, 0]
        if mode == "bad_identity":
            x[start + 2, 14] = 28
        if mode == "nonfinite":
            x[start + 2, 31] = np.nan
        c = frames25.Cursor(raw, 224 * 8, fresh, lambda s: None)
        try:
            for ns in stamps:
                frames25.time = types.SimpleNamespace(
                    monotonic=lambda ns=ns: ns / 1e9, monotonic_ns=lambda ns=ns: ns
                )
                n = int(start + np.searchsorted(timeline, ns / 1e9, side="right") - 1)
                if mode == "frozen":
                    n = start
                if mode == "overdue" and ns not in (stamps[0], stop):
                    continue
                if mode == "gap" and ns not in (stamps[0], stamps[-2], stop):
                    continue
                if mode == "rewind" and ns == stop:
                    n = start
                struct.pack_into("<QQQ", raw, 0, n, 0, int(mode == "pending" and ns == stop))
                c.sample()
        except RuntimeError:
            assert c.fault
            try:
                c.sample()
            except RuntimeError:
                pass
            else:
                raise AssertionError("failure not sticky")
        scenarios[mode] = dict(trip=c.fault, rows=c.rows)
        if mode == "all":
            assert not c.fault and c.last == 1548
        else:
            assert c.fault
    (o / "cursor_validation.json").write_text(json.dumps(dict(ok=True, scenarios=scenarios)))
    print({k: v["trip"] for k, v in scenarios.items()})


if __name__ == "__main__":
    check(Path(os.environ["O"]), Path(os.environ["Q"]))
