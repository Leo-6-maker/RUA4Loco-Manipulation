"""Static collision geometry at measured poses, with negative clock controls.

No engine, integration, predicted motion, change to the online grade or label.
The arm-object pair is NOT exported by plant34. Its shape separation is an
offline geometric diagnostic; actual normal impulse and contact ID are unknown.
"""

import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from research.r36_j1_results.measure import intervals, states
from research.r36_j1_results.review.geometry import Geometry, rot, seg, vec

from .pickup import gap, sources
from .records import REPORT, check, csvfile, rows, save, sha
from .retreat import SCENE, SCENE_DIGEST


def rotations(raw):
    check(np.max(abs(np.linalg.norm(raw, axis=1) - 1)) < 1e-8, "cube rotation")
    w, x, y, z = (raw / np.linalg.norm(raw, axis=1)[:, None]).T
    m = np.stack(
        (
            1 - 2 * y * y - 2 * z * z,
            2 * x * y - 2 * w * z,
            2 * x * z + 2 * w * y,
            2 * x * y + 2 * w * z,
            1 - 2 * x * x - 2 * z * z,
            2 * y * z - 2 * w * x,
            2 * x * z - 2 * w * y,
            2 * y * z + 2 * w * x,
            1 - 2 * x * x - 2 * y * y,
        ),
        axis=1,
    )
    return m.reshape(-1, 3, 3)


def product(a, x):
    return np.einsum("nij,nj->ni", a, x)


def overlap(o, r, h, extent):
    """15 separating axes of a moving box in the coordinates of a fixed one."""
    a = np.eye(3)
    ab = np.abs(r)
    inside = np.all(abs(o) <= extent + ab @ h, axis=1)
    inside &= np.all(abs(product(r.transpose(0, 2, 1), o)) <= h + extent @ ab, axis=1)
    for i in range(3):
        for j in range(3):
            d = np.cross(a[i], r[:, :, j])
            bound = abs(d) @ extent + abs(product(r.transpose(0, 2, 1), d)) @ h
            inside &= abs((o * d).sum(1)) <= bound + 1e-14
    return inside


def panel(g, s, k, offset, half):
    p = s[k, 15:18]
    r = s[k, 18:27].reshape(-1, 3, 3)
    centre = s[k + offset, 49:52]
    inv = rotations(s[k + offset, 52:56]).transpose(0, 2, 1)
    # Geometries at k represent the pre-integration positions of k-1.
    # Fingers are logged *after* that row advances, so shift once more.
    origin = product(inv, p - centre)
    body = inv @ r
    code = np.zeros(len(k), dtype=int)
    for j, (v, axis, h) in enumerate(g.pads):
        u = origin + product(body, v + axis * s[k + offset - 1, 45 + j, None])
        code += overlap(u, body, h, half) * (1 << j)
    support = np.zeros(len(k), dtype=int)
    for name, mask in [("a", 1), ("b", 4)]:
        a, b = g.tables[name]
        t = product(inv, (a + b) / 2 - centre)
        support += overlap(t, inv, (b - a) / 2, half) * mask
    return (
        dict(
            pad=int(np.count_nonzero(code != s[k, 59])),
            support=int(np.count_nonzero(support != (s[k, 61].astype(int) & 5))),
            pad_hits=int(np.count_nonzero(code)),
            table_hits=int(np.count_nonzero(support)),
        ),
        origin,
        body,
    )


def capsule(g, o, m, half):
    a, b, r = g.capsules[6]
    lo = o + m @ (a - g.site)
    v = m @ (b - a)
    end = lo + v
    residual = end - np.clip(end, -half, half)
    closest = (v * residual).sum(1) <= 0
    dist = np.linalg.norm(residual, axis=1) - r
    other = ~closest
    if other.any():
        start, d = lo[other], v[other]
        left, right = np.zeros_like(start[:, :1]), np.ones_like(start[:, :1])
        for _ in range(34):
            mid = (left + right) / 2
            c = start + mid * d
            rising = ((c - np.clip(c, -half, half)) * d).sum(1, keepdims=True) > 0
            left, right = np.where(rising, left, mid), np.where(rising, mid, right)
        dist[other] = np.linalg.norm(c - np.clip(c, -half, half), axis=1) - r
    return dist * 1000, closest


def inspect(g, s, k, half):
    out = {}
    for clock in (-2, 0, -1):
        r, o, body = panel(g, s, k, clock, half)
        for key, x in r.items():
            out[key + {0: "_late", -1: "_aligned", -2: "_early"}[clock]] = x
    dist, closest = capsule(g, o, body, half)
    # Cross-check minima, edges and sign changes analytically using a separate
    # quaternion implementation and the exact piecewise-quadratic minimizer.
    pairs = intervals(dist < 0)
    critical = {0, len(k) - 1, int(np.argmin(dist)), *range(0, len(k), 113)}
    for start, end in pairs:
        critical.update({max(0, start - 1), start, end - 1, min(end, len(k) - 1)})
    a, b, rad = g.capsules[6]
    errors = []
    for i in critical:
        j = k[i]
        R = rot(s[j - 1, 52:56])

        def endpoint(u, j=j, R=R):
            return R.T @ (s[j, 15:18] + s[j, 18:27].reshape(3, 3) @ (u - g.site) - s[j - 1, 49:52])

        d, _ = seg(endpoint(a), endpoint(b), (-half, half))
        errors.append(abs(1000 * (d - rad) - dist[i]))
    check(max(errors) < 1e-7, "separation methods disagree")
    out.update(
        n=len(k),
        analytic_checks=len(errors),
        max_difference_mm=max(errors),
        pad_reference=int((s[k, 59] != 0).sum()),
        support_reference=int(((s[k, 61].astype(int) & 5) != 0).sum()),
    )
    return out, dist, closest


def separation(g, s, ori, h, start, end, name, station, i, rx, stop):
    """start inclusive, end exclusive. Classification uses only measured rows."""
    k = np.arange(ori + start // 2, ori + end // 2)
    check(start % 2 == end % 2 == 0 and 0 <= start < end and k[-1] < len(s), "bad contact interval")
    t = (k - ori) * 2
    code, dist, edge = inspect(g, s, k, h)
    wrist = gap(g, s[k], station.lower())
    touch = dist < 0
    before = np.zeros_like(touch) if rx is None else t < rx
    after = np.zeros_like(touch) if rx is None else t >= rx
    support = (s[k, 61].astype(int) & (1 if station == "A" else 4)) > 0
    unpadded = s[k, 59] == 0
    ident = dict(
        name=name,
        station=station,
        segment=i,
        start_ms=start,
        end_excl_ms=end,
        operation_ms=rx,
        safety_here=stop,
    )
    code.update(ident)
    a = int(dist.argmin())
    code.update(
        min_gap_mm=float(dist[a]),
        min_at_ms=int(t[a]),
        min_is_tip=bool(edge[a]),
        overlap_ms=int(2 * touch.sum()),
        supported_unpadded_ms=int(2 * (touch & support & unpadded).sum()),
        overlap_before_ms=int(2 * (before & touch).sum()),
        overlap_after_ms=int(2 * (after & touch).sum()),
        unpadded_after_ms=int(2 * (after & touch & unpadded).sum()),
        wrist_table_mm=float(wrist.min()),
        wrist_table_at_ms=int(t[wrist.argmin()]),
        n_spans=len(intervals(touch)),
    )
    episodes = []
    for lo, hi in intervals(touch):
        piece = dict(
            ident,
            entry_ms=int(t[lo]),
            end_ms=start + 2 * int(hi),
            left_truncated=lo == 0,
            right_truncated=hi == len(t),
            duration_ms=int(hi - lo) * 2,
            min_gap_mm=float(dist[lo:hi].min()),
            unpadded_ms=int(unpadded[lo:hi].sum()) * 2,
            supported_ms=int(support[lo:hi].sum()) * 2,
            tip_ms=int(edge[lo:hi].sum()) * 2,
        )
        if hi < len(t):
            piece.update(
                exit_wrist_mm=float(wrist[hi]),
                exit_tcp_mm=float(s[k[hi], 17]) * 1000,
                exit_before_op_ms=None if rx is None else int(rx - t[hi]),
            )
            for m in (-20, 20, 48):
                j = hi + m // 2
                piece["clearance_delta_" + str(m) + "ms_mm"] = (
                    float(wrist[j] - wrist[hi]) if 0 <= j < len(t) else None
                )
        episodes.append(piece)
    return code, episodes


def pick_ranges(report):
    # Prefixes end at the first lift bind, even if no lift was achieved.
    for x in rows(report / "pickup/first_pick.csv"):
        if x["entered"] != "1":
            continue
        k = x["name"]
        yield (
            k,
            dict(
                name=k,
                station="A",
                i=1,
                start=int(x["t_probe_ms"]),
                end=int(x["last_ms"]) + 2,
                rx=None if x["close_rx_ms"] == "NA" else int(x["close_rx_ms"]),
                stop=x["stop"] == "1",
            ),
        )
    for stage in ("D", "V"):
        cuts = {
            (r["order"], r["open_ms"]): min(42000, int(r["cutoff_ms"]))
            for r in rows(report / stage / "attempts.csv")
            if r["open_ms"] != "NA"
        }
        for p in rows(report / stage / "placements.csv"):
            k = stage + "-" + p["order"].zfill(2)
            yield (
                k,
                dict(
                    name=k,
                    station="B",
                    i=int(p["placement"]),
                    start=int(p["first_bind_ms"]),
                    end=cuts[p["order"], p["open_ms"]],
                    rx=int(p["open_ms"]),
                    stop=False,
                ),
            )


def setup():
    check(sha(SCENE) == SCENE_DIGEST, "different XML")
    g = Geometry(SCENE)
    h = vec(g.bodies["target_cube"].find("geom[@name='cube_geom']"), "size")
    check(np.allclose(h, [0.018, 0.018, 0.022]), "cube dimensions")
    tree = ET.parse(SCENE)
    check(
        not any("target_cube" in x.attrib.values() for x in tree.findall(".//exclude")),
        "wrist-cube exclusion",
    )
    return g, h


def run(report, output):
    g, h = setup()
    by_name = {}
    for key, region in pick_ranges(report):
        by_name.setdefault(key, []).append(region)
    panels, spans = [], []
    for tag, p, _, _ in sources():
        name = tag["name"]
        if name not in by_name:
            continue
        (ori,) = [int(m["step"]) for m in rows(p / "markers.csv") if m["event"] == "origin"]
        s = states(p)
        for args in by_name.pop(name):
            o, pairs = separation(g, s, ori, h, **args)
            panels.append(dict(cohort=tag["cohort"], **o))
            spans.extend(pairs)
    check(not by_name, "missing pack")
    results = {}
    for x in panels:
        d = results.setdefault(x["cohort"] + "-" + x["station"], {})
        for k in (
            "n",
            "analytic_checks",
            "pad_early",
            "pad_late",
            "pad_aligned",
            "support_early",
            "support_late",
            "support_aligned",
            "pad_reference",
            "support_reference",
        ):
            d[k] = d.get(k, 0) + x[k]
        d["segments"] = d.get("segments", 0) + 1
        d["negative"] = d.get("negative", 0) + int(x["min_gap_mm"] < 0)
        d["negative_after"] = d.get("negative_after", 0) + int(x["overlap_after_ms"] > 0)
        d["max_difference_mm"] = max(d.get("max_difference_mm", 0.0), x["max_difference_mm"])
    output.mkdir(parents=True, exist_ok=False)
    csvfile(output / "windows.csv", panels)
    csvfile(output / "episodes.csv", spans)
    save(output / "checks.json", results)
    print(
        len(panels),
        len(spans),
        [(n, d["negative"], d["pad_aligned"], d["support_aligned"]) for n, d in results.items()],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--reports", type=Path, default=REPORT)
    args = parser.parse_args()
    run(args.reports, args.out)
