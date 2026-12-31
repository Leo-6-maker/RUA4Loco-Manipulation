"""S1 follow-up: when were the poses in the 2 ms audit actually available?

No policy is executed. Reconstruct only historical packets and receipt times.
"""

import argparse
import struct
from pathlib import Path

import numpy as np

from research.r36_j1_results.review.geometry import Geometry, rot, seg
from research.r36b.vision import VisionStream
from research.r37.records import check, csvfile, rows

from .sources import BASE, SCENE, observed, output, stamp


def gather(out):
    geo = Geometry(SCENE)
    left, right, rad = geo.capsules[6]
    meta = {r["name"]: r for r in rows(BASE / "grip/first_close.csv")}
    matches = {(r["name"], int(r["dt_ms"])): r for r in rows(BASE / "grip/window.csv")}
    packets = []
    for tag, p, c, r, _ in observed(("D", "V", "J1")):
        name = tag["name"]
        a = meta.pop(name)
        events = rows(p / "events.csv")
        grip = next(x for x in events if x["event"] == "grip" and float(x["grip"]) < 0.02)
        zero = int(grip["tick"])
        check(
            10 * zero == int(a["close_ms"]) and 5 * zero + stamp(p) == int(grip["step"]),
            "relative tick",
        )
        is_stop = name == "V-17"
        alarm = int(events[-1]["mono_ns"]) if is_stop else None
        origin = None
        selected = {int(x["tick"]): x for x in rows(p / "decisions.csv")}
        proposals = {x["tick"]: x for x in r["proposals"]}
        stream = VisionStream(c["vision_seed"])
        prev = None
        for wire, original in zip(
            struct.iter_unpack("<52dQ", (p / "feed.bin").read_bytes()), r["vision"], strict=True
        ):
            t = int(wire[0])
            if t > zero + 4:
                break
            if origin is None:
                origin = int(wire[3])
            f = stream.push(wire[:-1], wire[-1], original["visible_ns"])
            check(f.audit() == original, "altered header")
            if t < zero - 31:
                continue
            check(f.row and not f.protected and 0 <= f.proprio_age_ms < 1e-5, "missing proprio")
            dt = 10 * (t - zero)
            x = f.row
            tcp = np.asarray(x[8:11])
            R = rot(np.array([x[14], *x[11:14]]))
            gap = 1000 * (
                seg(tcp + R @ (left - geo.site), tcp + R @ (right - geo.site), geo.tables["a"])[0]
                - rad
            )
            z = 1000 * x[10]
            if prev is None:
                prev = (t, gap, z)
                continue
            u, b, h = prev
            check(u + 1 == t, "feed gap")
            prev = (t, gap, z)
            values = dict(
                wrist_mm=gap, tcp_mm=z, wrist_rate_mm_s=100 * (gap - b), tcp_rate_mm_s=100 * (z - h)
            )
            witness = matches[name, dt]
            check(
                all(abs(float(witness[k]) - v) < 1e-6 for k, v in values.items()), "physical frame"
            )
            check((t in selected) == (t in proposals), "choice key")
            wall = None
            if t in selected:
                wall = int(selected[t]["decision_ns"])
                check(
                    int(selected[t]["arrival_ns"]) == f.arrival_ns
                    and f.visible_ns <= wall
                    and proposals[t]["source_tick"] == f.source_tick,
                    "choice chronology",
                )
            check(f.packet_ns <= f.arrival_ns <= f.visible_ns, "packet chronology")
            if is_stop:
                check((wall or f.visible_ns) < alarm, "alarm suffix")
            packets.append(
                dict(
                    name=name,
                    group=tag["group"],
                    dt_ms=dt,
                    tick=t,
                    source=f.source_tick,
                    selected=int(wall is not None),
                    previous_selected=int(u in selected),
                    active=int(x[6]),
                    busy=int(x[7]),
                    phase=selected[t]["phase"] if t in selected else None,
                    action=proposals[t]["state"] if t in selected else None,
                    packet_ns=f.packet_ns - origin,
                    visible_ns=f.visible_ns - origin,
                    decision_ns=wall - origin if wall is not None else None,
                    native_alarm_ns=alarm - origin if is_stop else None,
                    **{k: round(v, 8) for k, v in values.items()},
                )
            )
    check(not meta and len(packets) == 71 * 35, "full population")
    csvfile(out / "published.csv", packets)
    print("matched packets", len(packets))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("destination", type=Path)
    gather(output(ap.parse_args().destination))
