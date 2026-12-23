"""One E003 world reference candidate. Serialization and validation only."""

import json
import math
from pathlib import Path

from rua.evaluation.r1_request import request, validates
from rua.harness.continuous import Request, Transaction, angle, barrier

CFG = json.loads(
    (Path(__file__).resolve().parents[1] / "configs/experiments/E003.json").read_text()
)


def world(endpoint, measured, kind="C2"):
    if kind not in ("C2", "E2", "M0") or any(
        len(p) != 7 or not all(map(math.isfinite, p)) for p in (endpoint, measured)
    ):
        raise ValueError("expected exactly one finite world EE pose on both sides")
    angle(endpoint[3:], measured[3:])
    doc = request(kind)
    doc["ee"]["frame"] = "world"
    for pt in doc["ee"]["waypoints"]:
        pt["position"] = [x + y for x, y in zip(endpoint[:3], pt["position"], strict=True)]
        pt["quaternion_xyzw"] = list(measured[3:])
    return doc


def encode(doc):
    return json.dumps(doc, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def bound(planner, doc, measured, epoch):
    path = planner.TaskTrajectory.from_json(encode(doc).decode()).bind(
        planner.Pose.from_state(measured), None, epoch
    )
    windows = []
    for i in range(26):
        ts, ee, base = path.window(epoch + i * 0.1, 2, 0.05)
        if base is not None:
            raise ValueError("retained base")
        windows.append([ts, [v.as_state() for v in ee]])
    return windows


def inspect(endpoint, measured, doc, windows):
    t0 = windows[0][0][0]
    first = windows[0][1][0]
    poses = [p for t, win in windows for p in win]
    offsets = [math.dist(p[:3], measured[:3]) for p in poses]
    gap = math.dist(endpoint[:3], measured[:3])
    errors = barrier(gap, offsets, CFG["move_m"])
    if not all(validates(w, doc, t0, first) for w in windows) or len(windows) != 26:
        errors.append("SHAPE")
    jump = math.dist(first[:3], windows[0][1][1][:3])
    if jump > CFG["max_track_peak_m"]:
        errors.append("FIRST_JUMP")
    if doc["ee"]["waypoints"][0]["position"] != list(endpoint[:3]):
        errors.append("ANCHOR")
    return dict(
        endpoint_gap_m=gap,
        first_m=offsets[0],
        second_m=offsets[1],
        first_jump_m=jump,
        max_increment_m=max(
            math.dist(a[:3], b[:3]) for _, w in windows for a, b in zip(w, w[1:], strict=False)
        ),
        renewal_m=max(math.dist(p[:3], measured[:3]) for p in windows[1][1]),
        max_m=max(offsets),
        orientation_gap_rad=angle(endpoint[3:], measured[3:]),
        max_window_rad=max(angle(p[3:], measured[3:]) for p in poses),
        points=len(poses),
        reject=errors,
    )


def reserve(run, generation, seq, owner, state, observed_ns, now_ns, doc):
    # Existing age, permit lifetime and request duration caps are conjunctive.
    expires = min(observed_ns + 100_000_000, now_ns + 50_000_000, observed_ns + 500_000_000)
    if observed_ns > now_ns:
        raise ValueError("future observation")
    return Transaction(Request(run, generation, seq, owner, state, now_ns, expires, encode(doc)))
