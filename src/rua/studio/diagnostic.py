"""Replay diagnostics from native samples and monotonic key records only."""

import json
from math import dist

from rua.evaluation.r1 import CFG, angles, support
from rua.evaluation.r3 import timeline
from rua.studio.native_stream import reference


def diagnostics(folder, metrics, events, frames):
    stream = [json.loads(s) for s in (folder / "ros.jsonl").read_text().splitlines()]
    try:
        track = timeline(folder, stream)
        reason = ""
    except (OSError, ValueError):
        track = []
        reason = "探针缺失或溢出"
    rows = []
    anomaly = None
    if metrics.get("chain", {}).get("class") == "input_not_consumed":
        anomaly = next(
            (
                e["t"]
                for e in track
                if e["label"] == "cleared 0" and e["t"] > metrics["chain"]["callback"]
            ),
            metrics["chain"]["callback"],
        )
    if anomaly is None and "abort" in events and "B_hold" in events:
        start = events["B_hold"]
        before = next((v[1][:3] for t, k, v in reversed(stream) if k == "ee" and t < start), None)
        if before and not any(k in events for k in ("R1_drift", "R1_motion", "E2_wait")):
            anomaly = next(
                (
                    t
                    for t, k, v in stream
                    if k == "ee"
                    and start <= t < events["abort"]
                    and dist(before, v[1][:3]) > CFG["max_hold_tcp_drift_m"]
                ),
                events["abort"],
            )
    if anomaly is None and any(k == "error" for _, k, _ in stream):
        anomaly = next(t for t, k, _ in stream if k == "error")
    if anomaly is None and metrics.get("status") == "FAIL":
        anomaly = next(
            (m.get("solver") for m in metrics.get("motion", []) if m.get("tracking") is False), None
        )
        if anomaly:
            events["failed window start"] = anomaly
    if anomaly:
        events["first issue"] = anomaly
    i = 0
    window = None
    for f in frames:
        while i < len(stream) and stream[i][0] <= f["wall"]:
            _, k, v = stream[i]
            if k == "policy_window":
                window = v
            i += 1
        stamp = f["controller_time"]
        valid = bool(f["desired"] and support(window, stamp) == "in_window")
        r = reference(window, stamp) if valid else None
        rows.append(
            [
                f["wall"],
                1000 * f["tcp"][2],
                1000 * dist(f["tcp"][:3], r[:3]) if r else None,
                float(angles(f["tcp"][3:], r[3:7])) if r else None,
                1000 * (f["tcp"][2] - r[2]) if r else None,
            ]
        )
    return dict(track=track, issue=anomaly, reason=reason, series=rows)
