"""Physical visibility at the historical 16-double readback boundary.

Cross-check measured kinematic milestones only. This does not certify the
missing effort channel and cannot grant a movement.
"""

import csv
from math import isfinite
from pathlib import Path

from r7_common import R6, finish, lines, read, require, rows, source, stage_dir
from review_sys0 import hand


def scan_header(initial, feedback, seq, travel):
    if len(initial) != 16:
        raise ValueError("header width")
    prior = initial
    sign = 1 if travel == 0.04 else -1
    at = None
    first = stable = None
    largest_gap = max_rate = max_map = 0.0
    repeats = 0
    acknowledged = False
    for row, x in feedback:
        if len(x) != 16 or not all(map(isfinite, x)):
            raise ValueError("header width or values")
        t = x[1]
        dt = t - prior[1]
        require(x[0] > prior[0] and dt >= 0, "time")
        require(x[10] == 15 and x[11] == 0 and x[14] == 27, "support")
        if x[2] == seq and x[3] == 1 and x[4] == seq and not acknowledged:
            acknowledged = True
        require(acknowledged and x[2] == x[4] == seq and abs(x[5] - travel) < 1e-9, "receipt")
        largest_gap = max(largest_gap, dt)
        if dt > 0.020000001:
            at = None
        change = max(abs(x[i] - prior[i]) for i in (8, 9))
        prior = x
        if dt <= 1e-9:
            repeats += 1
            require(change == 0, "repeated time with displacement")
            continue
        speed = change / dt
        max_rate = max(max_rate, speed)
        max_map = max(max_map, abs(x[7] - 0.001048 - x[8] - x[9]))
        require(max_map <= 0.0002 and speed < 0.1 and abs(x[8] - x[9]) < 0.001, "header mismatch")
        measured = (
            min(sign * (x[j] - initial[j]) for j in (8, 9)) > 0.030
            and max(abs(x[j] - travel) for j in (8, 9)) <= 0.002
            and abs(x[7] - 0.001048 - 2 * travel) <= 0.002
            and (x[7] > 0.078 if sign == 1 else x[7] < 0.009)
            and abs(x[6] - travel) <= 1e-9
        )
        if not measured:
            at = None
            continue
        if first is None:
            first = row
        if at is None:
            at = t
        if stable is None and t - at >= 0.200 - 1e-9:
            stable = row
    return dict(
        header_S=first,
        header_T=stable,
        max_finite_difference_m_s=max_rate,
        max_header_residual_mm=max_map * 1000,
        repeated_timestamps=repeats,
        max_gap_ms=largest_gap * 1000,
        direct_speed="UNOBSERVED",
        actuator_force="UNOBSERVED",
        complete_safety_gate="UNKNOWN",
        can_dispatch=False,
    )


def read_rows(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def signal_projection(folder):
    # Reduce to the exact readback schema before invoking the checker.
    require(
        'struct.unpack_from("<16d"' in Path("scripts/native/sys0_probe.py").read_text(),
        "service width",
    )
    require(
        'struct.unpack("<16d"' in Path("scripts/wbc_prefix.py").read_text(), "observation width"
    )
    for item in read_rows(folder / "projection.csv"):
        episode = item["episode"]
        first = int(item["first_row"])
        last = int(item["last_row"])
        seq = int(item["seq"])
        root = R6 / "runs" / episode
        h = hand(root)[first : last + 1, :16].copy()
        raw = lines(root / "ros.jsonl")
        goal = next(v["travel"] for _, k, v in raw if k == "hand_sent" and v["seq"] == seq)
        header = scan_header(h[0], enumerate(h[1:], first + 1), seq, goal)
        shadows = {
            e["judge"]: e
            for e in read_rows(folder / "shadows.csv")
            if e["episode"] == episode and int(e["seq"]) == seq
        }

        def row(who, shadows=shadows):
            r = shadows[who]["row"]
            return int(r) if r != "NA" else None

        yield dict(
            slot=item["slot"],
            episode=episode,
            seq=seq,
            **header,
            same_S=header["header_S"] == row("S"),
            same_T=header["header_T"] == row("T"),
            S_time_basis="capture",
            evidence="HISTORICAL_HEADER_ONLY",
        )


def actual_observations():
    for file in sorted((R6 / "slots").glob("R0-*/api/observation.json")):
        doc = read(file)
        r = doc["result"]
        sd = file.parents[1]
        role = read(sd / "intent.json")["role"]
        refs = r["evidence_refs"]
        yield dict(
            slot=sd.name,
            pair=role["pair"],
            condition=role["condition"],
            arm=role["arm"],
            started=doc["started"],
            first_sequence=refs[0]["sequence"],
            first_age_ms=(doc["started"] - refs[0]["received"]) * 1e3,
            reads=r["rereads"],
            source_at_end=refs[-1]["received"],
            age_at_end_ms=(r["decided"] - refs[-1]["received"]) * 1e3,
            latency_ms=(r["decided"] - doc["started"]) * 1e3,
            reason=r["reason"],
            observed=r["effect"],
            request_type=doc["request"]["skill"],
            live=doc["live"],
            native_skill_dispatch=False,
            source="R6_OBSERVATION_ONLY",
        )


if __name__ == "__main__":
    out = stage_dir("Visibility")
    table = list(signal_projection(source("H01")))
    rows(out / "header.csv", table)
    rows(out / "observation_cost.csv", actual_observations())
    n = sum(r["same_S"] and r["same_T"] for r in table)
    finish(
        "Visibility",
        out,
        "HEADER_ONLY",
        f"仅前 16 个字段，运动学时刻及缺失情况 {n}/9 一致。未见原始力或瞬时速度，禁止在线授权。",
    )
