"""Ceiling on interpretation of a release or an upward command.

Observational audit of the actual bound 51-knot targets and unreported
wrist--cube geometry. All windows stop at the next operation or end of stream.
Source archives, frozen controllers and the main physical grades stay untouched.
"""

import argparse
from collections import defaultdict
from pathlib import Path

import numpy as np

from .clearance import after
from .contact import inspect, intervals, setup
from .pickup import gap, sources
from .records import REPORT, check, csvfile, rows
from .trace import splines


def picks(report):
    for x in rows(report / "retrospective/split.csv"):
        yield x["name"], int(x["segment"]), int(x["cid"]), int(x["n_down"]), float(x["wrist_mm"])
    for stage in ("D", "V"):
        for x in rows(report / stage / "placements.csv"):
            yield (
                stage + "-" + x["order"].zfill(2),
                int(x["placement"]),
                int(x["up_cid"]),
                int(x["confirmed_before_last"]),
                float(x["wrist_mm"]),
            )


def times(raw, first):
    offsets = np.flatnonzero(raw)
    return int(2 * offsets[0] - first) if len(offsets) else None


def derive(g, h, label, p, group):
    name = label["name"]
    events = rows(p / "events.csv")
    (origin,) = [int(x["step"]) for x in rows(p / "markers.csv") if x["event"] == "origin"]
    s, bind = splines(p)
    ticks = np.fromfile(p / "ticks.bin", dtype="<f8").reshape(-1, 24)
    targets = np.loadtxt(p / "targets.csv", delimiter=",", skiprows=1)
    windows = []
    sequence = []
    for i, cid, n, small in group:
        j, first, last = bind[cid]
        end = after(events, j, len(s))
        op = max(
            int(e["step"])
            for e in events
            if int(e["step"]) < j and e["event"] == "grip" and float(e["grip"]) >= 0.035
        )
        check(
            not any(e["event"] not in ("busy",) and op < int(e["step"]) < j for e in events),
            "write in opening interval",
        )
        alarm = any(
            e["event"] == "safety_stop:table_collision" and int(e["step"]) == end for e in events
        )
        raw = ticks[(ticks[:, 0] >= j) & (ticks[:, 0] < end)]
        idx = np.arange(op, end)
        t = (idx - j) * 2
        m = j - op
        check(
            last > first and (raw[:, 6] == 51).all() and (raw[:, 7:12] == raw[0, 7:12]).all(),
            "other applied trajectory",
        )
        h0 = np.flatnonzero(targets[:, 0] == raw[0, 7])
        check(len(h0) == 1, "target clock")
        ref = targets[h0[0] : h0[0] + 51]
        check(
            ref[-1, 0] == raw[0, 8] and 1000 * ref[0, 3] == first and 1000 * ref[-1, 3] == last,
            "anchor/end",
        )
        # Solver34 piecewise interpolation, evaluated on the recorded physical time grid.
        # These are prescribed reference knots, not a desired physical sensor value.
        target = np.interp(s[j:end, 1], ref[:, 0], 1000 * ref[:, 3])
        target[np.abs(s[j:end, 1] - ref[0, 0]) < 1e-8] = first
        cross = target >= 1000 * s[j:end, 17]
        z = gap(g, s[idx], "b")
        w = int(np.argmin(z[m:])) + m
        check(abs(z[w] - small) < 1e-7, "other wrist interval")
        aligned, dist, _ = inspect(g, s, idx, h)
        check(not aligned["pad_aligned"] and not aligned["support_aligned"], "pad/table mismatch")
        neg = dist < 0
        pad = s[idx, 59] != 0
        b = s[idx, 61].astype(int) & 4 != 0
        spans = intervals(neg)
        ident = dict(cohort=label["cohort"], name=name, segment=i, cid=cid)
        last_overlap = next((x for x in reversed(spans) if x[0] <= w), None)
        entry = None if not last_overlap else int(t[last_overlap[0]])
        exit_time = (
            None if not last_overlap or last_overlap[1] == len(t) else int(t[last_overlap[1]])
        )
        w_end = s[j:end, 17] * 1000
        delt = last - 1000 * s[j, 17]
        windows.append(
            dict(
                **ident,
                n_bound=n,
                table_alarm=alarm,
                open_ms=2 * (op - origin),
                up_ms=2 * (j - origin),
                stop_exclusive_ms=2 * (end - origin),
                initial_wrist_mm=z[m],
                wrist_min_mm=z[w],
                wrist_min_after_ms=int(t[w]),
                last_valid_mm=z[-1],
                reference_start_mm=first,
                reference_end_mm=last,
                actual_initial_mm=w_end[0],
                actual_at_wrist_min_mm=w_end[w - m],
                margin_mm=delt,
                initial_lag_mm=w_end[0] - first,
                target_at_wrist_min_mm=target[w - m],
                target_deficit_at_min_mm=w_end[w - m] - target[w - m],
                target_delta_to_min_mm=target[w - m] - first,
                first_reference_ge_actual_ms=times(cross, 0),
                first_reference_ge_start_ms=times(target >= w_end[0], 0),
                reference_below_ms=int((~cross).sum()) * 2,
                until_min_ms=int(t[w]),
                falls_to_min_mm=z[m] - z[w],
                between_negative_ms=int(neg[:m].sum()) * 2,
                after_negative_ms=int(neg[m:].sum()) * 2,
                overlap_unpadded_ms=int((neg & ~pad).sum()) * 2,
                overlap_unpadded_after_ms=int((neg[m:] & ~pad[m:]).sum()) * 2,
                pad_after_ms=int(pad[m:].sum()) * 2,
                after_min_gap_mm=dist[m:].min(),
                at_up_gap_mm=dist[m],
                at_min_gap_mm=dist[w],
                overlap_onset_ms=entry,
                separated_ms=exit_time,
                overlap_at_end=bool(neg[-1]),
                after_separation_to_min_ms=None if exit_time is None else int(t[w]) - exit_time,
                table_supported_at_min=bool(b[w]),
                n=int(len(idx)),
                analytic_checks=aligned["analytic_checks"],
            )
        )
        if delt <= 0 or alarm or name in ("J1-21", "J1-19", "D-04", "V-05", "V-07"):
            sample = {0, m, w, len(t) - 1, *range(0, len(t), 10)}
            for a, f in spans:
                sample.update({max(0, a - 1), a, f - 1, min(f, len(t) - 1)})
            for j1 in sorted(sample):
                k = idx[j1]
                sequence.append(
                    dict(
                        **ident,
                        relative_ms=int(t[j1]),
                        ms=int((k - origin) * 2),
                        wrist_mm=z[j1],
                        gap_cube_mm=dist[j1],
                        tcp_z_mm=1000 * s[k, 17],
                        pad=bool(pad[j1]),
                        b_support=bool(b[j1]),
                        cube_y_mm=s[k - 1, 50] * 1000,
                        reference_z_mm=target[j1 - m] if j1 >= m else None,
                    )
                )
    return windows, sequence


def run(report, dest):
    g, h = setup()
    all_desc = defaultdict(list)
    for name, *values in picks(report):
        all_desc[name].append(values)
    windows = []
    series = []
    for label, p, _, _ in sources():
        if label["name"] in all_desc:
            try:
                w, v = derive(g, h, label, p, all_desc.pop(label["name"]))
            except Exception as exc:
                raise ValueError(label["name"]) from exc
            series += v
            windows += w
    check(not all_desc and len(windows) == 52 + 39 + 50 + 25, "missing first retreat")
    dest.mkdir(parents=True, exist_ok=False)
    csvfile(dest / "departures.csv", windows)
    csvfile(dest / "aligned.csv", series)
    print(len(windows), len(series))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--reports", type=Path, default=REPORT)
    args = p.parse_args()
    run(args.reports, args.dest)
