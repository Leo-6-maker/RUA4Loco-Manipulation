"""Compare the frozen support proxy with table contact at release boundaries.

Only closed archives are read. A table contact bit does not certify load.
The perfect-position calculation only diagnoses the observation model at the
same logged instants. It is not a hypothetical action or roll-out.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from .audit_io import ROOT, check, digest, read, read_csv, table, verify_design


def height_estimate(xyz):
    return xyz[1] >= 0.450 and 0.250 <= xyz[2] <= 0.545


def bottom(z, quat):
    """Vertical gap in mm to the parallel B tabletop for an interior projection.

    The target has half-extents 18,18,22 mm as stored in scene_two_station.
    Its support function along world vertical uses the third rotation row.
    """
    w, x, y, zq = quat
    check(math.isclose(math.hypot(w, x, y, zq), 1, abs_tol=1e-8), "orientation norm")
    ux = 2 * (x * zq - w * y)
    uy = 2 * (y * zq + w * x)
    uz = 1 - 2 * (x * x + y * y)
    return 1000 * z - 500 - 18 * (abs(ux) + abs(uy)) - 22 * abs(uz)


def review(root, evidence):
    from .measure import states
    from .mechanisms import FEEDBACK, image_clock

    index = {x["path"]: x["sha256"] for x in read_csv(evidence / "raw_index.csv")}
    attempts = read_csv(evidence / "attempts.csv")
    candidates = read_csv(evidence / "placement_view.csv")
    selector = read_csv(evidence / "selector.csv")
    opened = read_csv(evidence / "commands.csv")
    episodes = []
    frames = []
    proxy = []
    for item in verify_design(ROOT, root)[:22]:
        n = item["order"]
        run = item["run_id"]
        folder = root / run
        for name in ("feed.bin", "states.bin", "record.json"):
            check(digest(folder / name) == index[run + "/" + name], "raw mismatch")
        feed = list(FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()))
        record = read(folder / "record.json")
        _, inputs = image_clock(folder, record, item["vision_seed"])
        x = states(folder)[item["origin_step"] :]

        def contact(k, x=x):
            return bool(int(x[k, 61]) & 4)

        # All published placement decisions, not just successful releases.
        for point in candidates:
            if int(point["order"]) != n:
                continue
            tick = int(point["tick"])
            src = int(point["source_tick"])
            vis = inputs[tick]
            check(
                contact(5 * src) == bool(int(feed[src][37]) & 4)
                and contact(5 * tick) == bool(int(point["recorded_support"]) & 4)
                and vis[37] == int(point["estimated_support"])
                and height_estimate(vis[30:33]) == bool(int(vis[37]) & 4),
                "unpaired support sample",
            )
            check(0.39 <= vis[30] <= 0.75 and 0.68 <= vis[31] <= 1.26, "off-table projection")
            proxy.append(
                dict(
                    order=n,
                    block_id=item["block_id"],
                    arm=item["arm"],
                    tick=tick,
                    source_tick=src,
                    decision=point["decision"],
                    selector=point["selector"],
                    image_xyz_m=vis[30:33],
                    image_wxyz=vis[48:52],
                    image_speed_mm_s=math.hypot(*vis[33:36]) * 1000,
                    estimated_bottom_mm=bottom(vis[32], vis[48:52]),
                    source_bottom_mm=bottom(feed[src][32], feed[src][48:52]),
                    aligned_source_bottom_mm=bottom(x[5 * src - 1, 51], x[5 * src - 1, 52:56]),
                    height_B=bool(int(vis[37]) & 4),
                    source_B=contact(5 * src),
                    decision_B=contact(5 * tick),
                    without_noise_B=height_estimate(feed[src][30:33]),
                )
            )
        for a in attempts:
            if int(a["order"]) != n:
                continue
            close = int(a["close_ms"]) // 10
            end = int(a["open_ms"]) // 10
            detached = int(a["detach_ms"]) // 2
            (rel,) = [
                q
                for q in opened
                if int(q["order"]) == n and q["phase"] == "RELEASE" and int(q["rx_tick"]) == end
            ]
            (row,) = [
                p
                for p in candidates
                if int(p["order"]) == n
                and close < int(p["tick"]) < end
                and p["decision"].startswith("release")
            ]
            t = int(row["tick"])
            source = int(row["source_tick"])
            check(source <= t < int(rel["propose"]) <= int(rel["check"]) <= end, "bad opening")
            available = [
                v
                for v in selector
                if int(v["order"]) == n and v["point"] == "D2" and close < int(v["tick"]) <= t
            ]
            if item["policy"] == "H2":
                final = available[-1]
                check(
                    int(final["tick"]) == t
                    and final["baseline"] == "RELEASE"
                    and final["action"] == "H1",
                    "release not linked",
                )
            else:
                check(not available, "wrong policy")
                final = {}
            wait = sum(q["action"] == "WAIT" for q in available)
            first_wait = next((int(q["tick"]) for q in available if q["action"] == "WAIT"), None)
            stable = final.get("reason") == "d2_confirmed_stable_inherit_h1_release"
            v = inputs[t]
            check(
                feed[t][37] == int(row["recorded_support"])
                and v[37] == int(row["estimated_support"])
                and bool(int(v[37]) & 4) == height_estimate(v[30:33])
                and contact(5 * t) == bool(int(feed[t][37]) & 4)
                and contact(5 * source) == bool(int(feed[source][37]) & 4)
                and contact(5 * end) == bool(int(a["b_at_open"])),
                "support misaligned",
            )
            fields = dict(
                order=n, block_id=item["block_id"], arm=item["arm"], attempt=int(a["attempt"])
            )
            samples = []
            contiguous = None
            if stable:
                value = next(s for s in record["choices"] if int(s["view"]["row"][0]) == t)
                wire = value["wire"]
                history = {p["tick"]: p for p in wire["d2_history"] if p["tick"] < t}
                check(int(final["stable"]) >= 6 and wire["vision_last_update_tick"] == t, "not six")
                for j in range(t - 5, t + 1):
                    if j == t:
                        src = source
                        pos = v[30:33]
                        speed = math.dist(v[33:36], (0, 0, 0))
                        support = int(v[37])
                    else:
                        point = history[j]
                        check(
                            point["vision_usable"] and point["vision_last_update_tick"] == j,
                            "held or missing",
                        )
                        src = point["vision_source_tick"]
                        pos = point["obj_xyz_m"]
                        speed = math.dist(point["obj_vel_ms"], (0, 0, 0))
                        support = point["obj_support_est"]
                    check(
                        src == j - 3 == record["vision"][j]["source_tick"]
                        and support == 4
                        and 0.37 <= pos[0] <= 0.77
                        and 0.66 <= pos[1] <= 1.28
                        and 0.49 <= pos[2] <= 0.545
                        and speed < 0.025,
                        "unstable or repeated image",
                    )
                    k = src * 5
                    check(contact(k) == bool(int(feed[src][37]) & 4), "source state mismatch")
                    aligned = x[k - 1]
                    samples.append(
                        dict(
                            **fields,
                            tick=j,
                            source_tick=src,
                            estimated_z_mm=pos[2] * 1000,
                            measured_z_mm=feed[src][32] * 1000,
                            estimated_speed_mm_s=speed * 1000,
                            measured_speed_mm_s=math.dist(feed[src][33:36], (0, 0, 0)) * 1000,
                            contact_aligned_bottom_mm=bottom(aligned[51], aligned[52:56]),
                            b_est=True,
                            b_without_noise=height_estimate(feed[src][30:33]),
                            b_at_source=contact(k),
                            pads_at_source=int(x[k, 59]),
                            force_at_source_N=float(x[k, 60]),
                        )
                    )
                frames.extend(samples)
                contiguous = sum(contact(i) for i in range(5 * (source - 5), 5 * source + 1))
            for pos in (v, feed[source], feed[t]):
                check(0.39 < pos[30] < 0.75 and 0.68 < pos[31] < 1.26, "outside B footprint")
            truth = x[5 * source - 1]
            free = next(
                (
                    k
                    for k in range(detached, int(a["cutoff_ms"]) // 2)
                    if contact(k) or int(x[k, 59])
                ),
                None,
            )
            check(free is not None, "detached to archive end")
            start = next((k for k in range(end * 5, int(a["cutoff_ms"]) // 2) if contact(k)), None)
            episodes.append(
                dict(
                    **fields,
                    decision=row["decision"],
                    tick=t,
                    source_tick=source,
                    estimated_z_mm=v[32] * 1000,
                    true_source_z_mm=feed[source][32] * 1000,
                    true_decision_z_mm=feed[t][32] * 1000,
                    check_tick=int(rel["check"]),
                    open_tick=end,
                    detach_ms=detached * 2,
                    wait_actions=wait,
                    first_wait_tick=first_wait,
                    first_wait_B=contact(5 * first_wait) if first_wait is not None else None,
                    contact_steps_wait_to_choice=sum(
                        contact(j) for j in range(5 * first_wait, 5 * t + 1)
                    )
                    if first_wait is not None
                    else None,
                    h2_class=final.get("contact"),
                    h2_streak=final.get("stable"),
                    h2_confirmed=stable if final else None,
                    n_last6_supported=sum(m["b_at_source"] for m in samples) if samples else None,
                    n_inclusive_2ms_supported=contiguous,
                    estimated_bottom_mm=bottom(v[32], v[48:52]),
                    source_bottom_mm=bottom(feed[source][32], feed[source][48:52]),
                    aligned_source_bottom_mm=bottom(truth[51], truth[52:56]),
                    estimate_B=bool(int(v[37]) & 4),
                    source_height_test_B=height_estimate(feed[source][30:33]),
                    decision_height_test_B=height_estimate(feed[t][30:33]),
                    source_B=contact(5 * source),
                    decision_B=contact(5 * t),
                    check_B=contact(5 * int(rel["check"])),
                    open_B=contact(5 * end),
                    detach_B=contact(detached),
                    b_after_open_ms=2 * (start - 5 * end) if start is not None else None,
                    no_pad_no_support_after_detach_ms=2 * (free - detached),
                )
            )
    return episodes, frames, proxy


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("raw", "evidence", "out"):
        ap.add_argument("--" + arg, type=Path, required=True)
    a = ap.parse_args()
    events, sources, series = review(a.raw, a.evidence)
    a.out.mkdir(exist_ok=False)
    table(a.out / "release_support.csv", events)
    table(a.out / "stable_sources.csv", sources)
    table(a.out / "support_proxy.csv", series)
    print(f"observed releases {len(events)}, nominally stable sources {len(sources)}")
