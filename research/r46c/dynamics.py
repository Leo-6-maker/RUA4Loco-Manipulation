"""500 Hz paired clocks. Pre-step channels only. No controller or simulator imports."""

import argparse
import csv
import math
from pathlib import Path

from .anchors import anchors
from .archives import cases, load, pause_if_busy, require, save, verify
from .edge import read_edge
from .onset import STATE, read_at


def local(obj, tcp):
    rel = [obj[49 + j] - tcp[15 + j] for j in range(3)]
    return tuple(sum(rel[j] * tcp[18 + j * 3 + i] for j in range(3)) for i in range(3))


def window(states, k):
    rows = [read_at(states, STATE, k + i) for i in range(247)]
    anchor = rows[0]

    def first(pred):
        return next((i * 2 for i, r in enumerate(rows[:246]) if pred(r)), None)

    base = [1000 * math.dist(r[8:10], anchor[8:10]) for r in rows[:246]]
    world = [tuple(r[j + 49] - r[j + 15] for j in range(3)) for r in rows[:246]]

    def peak(v):
        return round(1000 * max(math.dist(v[0], x) for x in v), 4)

    loc = [local(r, r) for r in rows[:246]]
    aligned = [local(rows[i], rows[i + 1]) for i in range(246)]
    return dict(
        pad=int(anchor[59]),
        force_N=round(anchor[60], 4),
        y_mm=round(1000 * anchor[50], 3),
        height_mm=round(1000 * anchor[51], 3),
        feet=int(anchor[4]),
        first_feet_ms=first(lambda r: r[4] != anchor[4]),
        first_1mm_ms=next((2 * i for i, x in enumerate(base) if x >= 1), None),
        first_not_dual_ms=first(lambda r: r[59] != 3),
        no_pad_ms=first(lambda r: r[59] == 0),
        support_a_ms=first(lambda r: int(r[61]) & 1),
        base100_mm=round(base[50], 4),
        base490_mm=round(base[-1], 4),
        delta_y490_mm=round(1000 * (rows[245][50] - anchor[50]), 4),
        world_peak_mm=peak(world),
        local_peak_mm=peak(loc),
        local100_mm=peak(loc[:51]),
        local_plus1_peak_mm=peak(aligned),
        pad_wrench_on=int(rows[210][59]),
        support_wrench_on=int(rows[210][61]),
    )


def offsets(flags, bit):
    return [i for i, f in enumerate(flags) if int(f) & bit]


def exposure(states, k):
    flags = [read_at(states, STATE, k + i)[7] for i in range(246)]
    slip = offsets(flags, 4)
    wrench = offsets(flags, 1)
    require(slip == list(range(1, 210)) and wrench == list(range(210, 245)), "SL flags")
    return dict(slip_steps=len(slip), wrench_steps=len(wrench))


def timeline(states, k, origin, events):
    """Relative to first receipt. Centre crossing is not the same as carrying."""
    end = origin + 21000
    states.seek(k * STATE.size)
    data = states.read((end - k) * STATE.size)
    require(len(data) == (end - k) * STATE.size, "time coverage")
    events_after = [
        int(e["step"])
        for e in events
        if e["event"] == "grip" and float(e["grip"]) < 0.020 and k < int(e["step"]) < end
    ]
    t = dict(
        first_off_ms=None,
        a_edge_ms=None,
        b_edge_ms=None,
        a_return_ms=None,
        reclamp_ms=None,
        a_regrip_ms=None,
        a_relift_ms=None,
        floor_ms=None,
    )
    if events_after:
        t["reclamp_ms"] = 2 * (events_after[0] - k)
    for j, r in enumerate(STATE.iter_unpack(data)):
        require(r[0] == k + j and abs(r[1] - (k + j) / 500) < 1e-8, "task clock")

        def mark(field, test, at=2 * j):
            if test and t[field] is None:
                t[field] = at

        mark("first_off_ms", not r[59])
        mark("a_edge_ms", r[50] > 0.220)
        mark("b_edge_ms", r[50] >= 0.680)
        mark("a_return_ms", int(r[61]) & 1)
        mark("floor_ms", int(r[61]) & 2)
        if events_after and k + j >= events_after[0] and r[50] < 0.22 and r[59] == 3:
            mark("a_regrip_ms", True)
            mark("a_relift_ms", not r[61] and r[51] >= 0.58)
    return t


def inspect(d, cell):
    with (d / "events.csv").open() as f:
        events = list(csv.DictReader(f))
    record = load(d / "record.json")
    with (d / "states.bin").open("rb") as s, (d / "ticks.bin").open("rb") as t:
        a = anchors(cell, record, events, s, t)
        for tag in ("walk", "sl"):
            k = a.get(tag + "_k")
            if k is not None:
                a.update({tag + "_" + key: value for key, value in window(s, k).items()})
        if "walk_k" in a:
            a.update(timeline(s, a["walk_k"], cell["origin_step"], events))
        if "sl_k" in a:
            a.update(exposure(s, a["sl_k"]))
            a.update({"edge_" + name: value for name, value in read_edge(s, a["sl_k"]).items()})
        else:
            s.seek(cell["origin_step"] * STATE.size)
            require(not any(int(r[7]) & 4 for r in STATE.iter_unpack(s.read())), "unbound exposure")
            a.update(slip_steps=0, wrench_steps=0)
    notes = []
    for tag in ("walk", "sl"):
        if tag + "_k" not in a:
            notes.append(tag + "_missing")
        for key in ("same_step", "cut_before", "same_infer", "zero"):
            if a.get(tag + "_" + key):
                notes.append(tag + "_" + key)
    if a.get("lag_ms"):
        notes.append("different_anchor")
    if a.get("p_state") != "sent":
        notes.append("not_sent")
    a["status"] = "+".join(notes) or "aligned"
    return a


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("selection", choices=("eight", "v", "others"))
    a = p.parse_args()
    rows = []
    for key, d, r, idx in cases(a.root, "all" if a.selection == "others" else a.selection):
        if a.selection == "others" and key["cohort"] == "r44G2" and key["arm"] == "V":
            continue
        if key["outcome"] == "NA":
            rows.append(dict(**key, status="preplant_unknown"))
            continue
        pause_if_busy()
        cell, seal = verify(d, key["cohort"], r, idx)
        result = inspect(d, cell)
        rows.append(dict(**key, seal=seal, **result))
        print(key["cohort"], key["order"], result["status"], result.get("lag_ms"), flush=True)
    save(a.output, rows)


if __name__ == "__main__":
    main()
