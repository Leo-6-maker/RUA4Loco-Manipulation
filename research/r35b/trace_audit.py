"""An independent audit of raw R35-B samples. Does not import the runtime or judge.

Only the portable tables are versioned. Input archives are local and read-only.
Run python3 -I -B research/r35b/trace_audit.py ROOT TABLES NEW_OUTPUT_DIR
"""

import csv
import hashlib
import json
import math
import struct
import sys
from itertools import pairwise
from pathlib import Path

STATE = struct.Struct("<64d")
FEED = struct.Struct("<52dQ")


def readcsv(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def save(path, rows):
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def audit(p):
    markers = readcsv(p / "markers.csv")
    (k,) = [int(x["step"]) for x in markers if x["event"] == "origin"]
    states = list(STATE.iter_unpack((p / "states.bin").read_bytes()))
    data = states[k : k + 21000]
    valid = markers[-1]["step"] == "END" and markers[-1]["event"] == "simulation_end"
    stopped = any("SAFETY_STOP" in a["event"] for a in markers)
    violation = any(
        r[5]
        or r[6]
        or (r[4] != 15 and not (int(r[7]) & 8))
        or not 0.16 < r[10] < 0.5
        or r[62] > 28
        or r[63] > 100
        for r in states[k:]
    )
    if not all(r[0] == i and all(map(math.isfinite, r)) for i, r in enumerate(states)):
        raise ValueError("bad sequence")
    path = math.fsum(math.hypot(a[8] - b[8], a[9] - b[9]) for a, b in pairwise(data))
    contacts = [int(r[0]) for r in data if r[59] == 3]
    raised = any(r[51] >= 0.58 for r in data)
    unsupported = [r for r in data if r[59] == 3 and r[61] == 0 and r[51] >= 0.58]
    carry = math.fsum(
        math.dist(a[8:10], b[8:10]) for a, b in pairwise(unsupported) if b[0] == a[0] + 1
    )
    landed = [int(r[0]) for r in data if int(r[61]) & 4 and r[59] == 0]
    tail = []
    for r in data[20900:21000]:
        tail.append(
            dict(
                run_id=p.name,
                step=int(r[0]),
                support=int(r[61]),
                pads=int(r[59]),
                xy_mm=1000 * math.hypot(r[49] - 0.425, r[50] - 0.9),
                speed_mm_s=1000 * math.hypot(r[56], r[57], r[58]),
                tcp_gap_mm=1000 * math.dist(r[15:18], r[49:52]),
            )
        )
    at42 = None
    if len(tail) == 100:
        passed = bool(
            contacts
            and raised
            and all(
                t["support"] & 4 and not t["pads"] and t["xy_mm"] <= 15 and t["speed_mm_s"] < 15
                for t in tail
            )
        )
        at42 = False if stopped or violation else passed if valid else None
    # Compare the actual oracle channels to the pre-integration state at the same tick.
    feed = list(FEED.iter_unpack((p / "feed.bin").read_bytes()))
    compared = 0
    gap = 0.0
    for message in feed:
        if message[29]:
            continue
        x = states[k + int(message[0]) * 5]
        sensed = message[8:11] + message[15:18] + message[18:24] + message[30:38] + message[48:52]
        expected = x[15:18] + x[8:11] + x[27:33] + x[49:52] + x[56:59] + (x[59], x[61]) + x[52:56]
        gap = max(gap, max(abs(a - b) for a, b in zip(sensed, expected, strict=True)))
        compared += 1
    hold = [r for r in states[k:] if r[2] == 3]
    info = dict(
        run_id=p.name,
        origin_step=k,
        physical_samples=len(data),
        at42=at42,
        task_path_m=path,
        first_dual_contact=contacts[0] if contacts else None,
        first_carried=int(unsupported[0][0]) if unsupported else None,
        carried_frames=len(unsupported),
        base_path_while_held_high_m=carry,
        first_B_no_pads=landed[0] if landed else None,
        min_last_100_tcp_gap_mm=min((r["tcp_gap_mm"] for r in tail), default=None)
        if len(tail) == 100
        else None,
        hold_object_dz_mm=1000 * (hold[-1][51] - hold[0][51]) if hold else None,
        hold_last_pads=int(hold[-1][59]) if hold else None,
        hold_last_support=int(hold[-1][61]) if hold else None,
        checked_oracle_frames=compared,
        max_absolute_channel_delta=gap,
        physical_sha256=hashlib.sha256(
            b"".join(STATE.pack(*r)[:504] for r in states[k:])
        ).hexdigest(),
    )
    return info, tail


def main(root, summary, out):
    out.mkdir()
    data = []
    windows = []
    for row in readcsv(summary / "episodes.csv"):
        p = root / row["run_id"]
        seals = (p / "hashes.json").read_bytes()
        if hashlib.sha256(seals).hexdigest() != row["evidence_sha256"]:
            raise ValueError("seal")
        for name, digest in json.loads(seals).items():
            if (
                Path(name).name != name
                or hashlib.sha256((p / name).read_bytes()).hexdigest() != digest
            ):
                raise ValueError("archive")
        info, tail = audit(p)
        if (
            info["origin_step"] != int(row["origin_step"])
            or info["at42"] != {"1": True, "0": False, "": None}[row["at42"]]
            or abs(info["task_path_m"] - float(row["task_path_m"])) > 1e-10
        ):
            raise ValueError("unconfirmed metrics " + p.name)
        data.append(info)
        windows.extend(tail)
    save(out / "raw_audit.csv", data)
    if windows:
        save(out / "windows.csv", windows)
    print(
        f"{len(data)} episodes, {len(windows)} window records. Physical outcomes and path lengths match."
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
