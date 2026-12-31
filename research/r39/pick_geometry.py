"""Geometry before the first physical pad-cube contact. Archived poses only.

Extend the R37 grip diagnostic to records without a close command. The pre-contact
interval begins at the first accepted DESCEND_GRASP and ends before the first
observed finger-cube contact, the lift command or a stop, whichever comes first.
A negative geometric separation does not identify a contact force.
"""

from pathlib import Path

import numpy as np

from reports.r37.supplement.overlap import separation
from research.r36_j1_results.measure import states
from research.r36_j1_results.review.geometry import rot, seg
from research.r37 import contact, pickup
from research.r37.records import check, csvfile, rows

from .cohort import population
from .design import REPORT


def analyze(g, half, tag, f, c, r, reg):
    events = rows(f / "events.csv")
    s = states(f)
    ori = c["origin_step"]
    start = next(t for t, n in r["policy"]["trace"] if n == "DESCEND_GRASP")
    close = next(
        (int(x["step"]) for x in events if x["event"] == "grip" and float(x["grip"]) < 0.020), None
    )
    upper = next(
        (
            int(x["step"])
            for x in events
            if close and int(x["step"]) > close and x["event"] == "submit"
        ),
        len(s),
    )
    arms = [
        x
        for x in events
        if x["event"] == "submit" and int(x["tick"]) >= start and int(x["step"]) < (close or len(s))
    ]
    check(len(arms) == int(reg["accepted"]), "descents")
    lo = int(arms[0]["step"])
    end = next((i for i in range(lo, upper) if s[i, 59]), upper)
    k = np.arange(lo, end)
    check(len(k) > 5 and not np.any(s[k, 59]) and np.all(s[k, 61] == 1), "unexpected first contact")
    T = s[k, 15:18]
    R = s[k, 18:27].reshape(-1, 3, 3)
    mn, mx = g.tables["a"]
    center = np.broadcast_to((mn + mx) / 2, T.shape)
    orient = np.broadcast_to(np.eye(3), R.shape)

    def pad(j):
        v, axis, h = g.pads[j]
        mid = T + np.einsum("ijk,ik->ij", R, v + axis * s[k - 2, 45 + j, None])
        return separation(mid, R, h, center, orient, (mx - mn) / 2)

    p = np.minimum(pad(0), pad(1))
    wrist = pickup.gap(g, s[k])
    detail, wrist_cube, _ = contact.inspect(g, s, k, half)
    check(not detail["pad_aligned"] and not detail["support_aligned"], "geometry clock")
    wi = int(np.argmin(wrist))
    pi = int(np.argmin(p))
    independent = pickup.inspect_frame(g, s, lo + wi)
    check(abs(independent["link6_mm"] - wrist[wi]) < 1e-6, "wrist gap")

    def ms(j):
        return 2 * (j - ori)

    def hit(mask):
        return ms(lo + int(np.argmax(mask))) if np.any(mask) else None

    def speed(j):
        return float(100000 * (s[j, 17] - s[j - 5, 17]))

    entry = int(arms[-1]["step"])
    record = dict(
        tag,
        stop=reg["stop"],
        fifth=reg["fifth_ms"],
        count=len(k),
        start_ms=ms(lo),
        end_exclusive_ms=ms(end),
        terminal="first_pad" if end < upper else "alarm" if upper == len(s) else "lift_command",
        close_ms=ms(close) if close else None,
        last_move_ms=ms(entry),
        wrist_gap_at_last_binding_mm=float(wrist[entry - lo]),
        min_wrist_mm=float(wrist[wi]),
        min_wrist_at_ms=ms(lo + wi),
        tcp_vz_at_min_wrist_mm_s=speed(lo + wi),
        min_pad_table_sat_mm=float(p[pi]),
        min_pad_table_at_ms=ms(lo + pi),
        pad_table_first_ms=hit(p < 0),
        pad_table_steps=int((p < 0).sum()),
        pad_at_min_wrist_mm=float(p[wi]),
        wrist_at_min_pad_mm=float(wrist[pi]),
        wrist_cube_min_mm=float(wrist_cube.min()),
        wrist_cube_first_ms=hit(wrist_cube < 0),
        wrist_cube_steps=int((wrist_cube < 0).sum()),
        end_tcp_vz_mm_s=speed(end - 1),
        end_gap_mm=float(wrist[-1]),
        endpoint=reg["old_endpoint"],
        first_lift=reg["first_lift_ms"],
    )
    # Enumerate every exit before the original pad/stop horizon, not just alarm cases.
    # Compare geometry available as raw proprioception at the previously defined
    # fifth proposal to the aligned 2 ms geometry, without an outcome-based split.
    if reg["fifth_ms"] != "NA":
        mark = int(reg["fifth_ms"]) // 10
        j = ori + 5 * mark
        y = np.fromfile(f / "feed.bin", dtype="<f8").reshape(-1, 53)[mark]
        check(y[0] == mark and 0 <= y[1] - y[2] <= 0.025 and not y[7] and not y[29], "proposal")
        u = y[8:11]
        U = rot(np.array([y[14], *y[11:14]]))
        check(
            np.allclose(U, s[j, 18:27].reshape(3, 3), atol=1.0e-8, rtol=0)
            and np.array_equal(u, s[j, 15:18]),
            "feedback pose",
        )
        a, b, radius = g.capsules[6]
        axis = seg(u + U @ (a - g.site), u + U @ (b - g.site), g.tables["a"])[0]
        wp = 1000 * (axis - radius)
        check(abs(wp - wrist[j - lo]) < 1.0e-6, "feedback/table")
        pd = []
        for side, (v, axis, h) in enumerate(g.pads):
            ctr = u + U @ (v + axis * y[24 + side])
            bottom = ctr - U @ (np.sign(U[2]) * h)
            check(np.all(bottom[:2] <= mx[:2]) and np.all(bottom[:2] >= mn[:2]), "off table")
            pd.append(1000 * (bottom[2] - mx[2]))
        proposal = next(z for z in r["proposals"] if z["tick"] == mark)
        record.update(
            fifth_cid=int(proposal["packet"][1]),
            fifth_status=proposal["state"],
            fifth_wrist_mm=wp,
            fifth_pad_height_mm=min(pd),
            fifth_pad_minus_wrist_mm=min(pd) - wp,
            fifth_aligned_pad_mm=float(p[j - lo]),
            fifth_wrist_cube_mm=float(wrist_cube[j - lo]),
            fifth_tcp_vz_mm_s=speed(j),
        )
    edges = []
    segments = []
    for start, stop in contact.intervals(wrist_cube < 0):
        if stop == len(k):
            continue
        index = len(edges) + 1
        before = lo + stop
        pose = pickup.inspect_frame(g, s, before)
        pad_height = min(pose["pad1_z_mm"], pose["pad2_z_mm"])
        check(
            pose["pad1_over_A"] and pose["pad2_over_A"] and abs(pad_height - p[stop]) < 1.0e-5,
            "pad bottom",
        )

        def at(i, stop=stop):
            return float(wrist[stop + i]) if 0 <= stop + i < len(k) else None

        velocity = np.array([speed(j) for j in k[stop:]])
        edges.append(
            dict(
                tag,
                index=index,
                entry_ms=ms(lo + start),
                separated_ms=ms(before),
                duration_ms=2 * (stop - start),
                observed_suffix_ms=2 * (len(k) - stop),
                gap_mm=at(0),
                pad_gap_mm=float(p[stop]),
                relative_pad_gap_mm=float(p[stop] - wrist[stop]),
                initial_tcp_vz_mm_s=speed(before),
                x_at_exit_mm=float(s[before, 15] * 1000),
                z_at_exit_mm=float(s[before, 17] * 1000),
                at20=at(10),
                at40=at(20),
                at60=at(30),
                at70=at(35),
                fastest_remaining_vz_mm_s=float(velocity.min()),
                first_pad_table_after_ms=hit((p < 0) & (k >= before)),
                first_pad_cube_ms=ms(end) if end < upper else None,
                close_ms=ms(close) if close else None,
                alarm_ms=ms(upper) if upper == len(s) else None,
                first_lift_ms=reg["first_lift_ms"],
            )
        )
        # Only compact first-edge examples for the prior nine marked trajectories.
        if index != 1 or reg["fifth_ms"] == "NA":
            continue
        for idx in range(max(0, stop - 25), min(len(k), stop + 51)):
            j = lo + idx
            segments.append(
                dict(
                    group=tag["group"],
                    order=tag["order"],
                    run_id=tag["run_id"],
                    index=index,
                    rel_ms=2 * (idx - stop),
                    task_ms=ms(j),
                    wrist_cube_mm=float(wrist_cube[idx]),
                    wrist_table_mm=float(wrist[idx]),
                    pad_table_sat_mm=float(p[idx]),
                    tcp_z_mm=float(1000 * s[j, 17]),
                    tcp_vz_mm_s=speed(j),
                    cube_z_mm=float(1000 * s[j - 1, 51]),
                    cube_support=int(s[j, 61]),
                    pad=int(s[j, 59]),
                )
            )
    record["geometric_exits"] = len(edges)
    return record, edges, segments


def main(dest):
    g, h = contact.setup()
    track = rows(REPORT / "history/pickup.csv")
    stats, exits, curves = [], [], []
    for (tag, f, c, r, _), prior in zip(population(), track, strict=True):
        check(tag["run_id"] == prior["run_id"] and tag["seal"] == prior["seal"], "cohort")
        if prior["entered"] != "1":
            continue
        try:
            a, b, q = analyze(g, h, tag, f, c, r, prior)
            stats.append(a)
            exits.extend(b)
            curves.extend(q)
        except Exception as e:
            raise RuntimeError((tag["group"], tag["order"])) from e
    check(len(stats) == 97, "missing initial descent")
    out = Path(dest)
    out.mkdir(exist_ok=False)
    csvfile(out / "all.csv", stats)
    csvfile(out / "edges.csv", exits)
    csvfile(out / "series.csv", curves)


if __name__ == "__main__":
    import sys

    main(sys.argv[1])
