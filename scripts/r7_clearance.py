"""Verify existing cylinder witnesses and only the unresolved, recorded boundary samples."""

import csv
from collections import defaultdict

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, finish, read, require, rows, source, stage_dir
from r7_sites import SITE_SPEC, closest, layouts
from review_sys0 import hand


def cylinder_bound(p, r, size, c, half):
    # A unit vector between feasible points defines a separating-axis lower bound.
    upper, pt = closest(p[None], r[None], size, 5, c, half)
    direction = pt[0] - c - np.clip(pt[0] - c, -half, half)
    if np.linalg.norm(direction) < 1e-12:
        return 0.0, upper[0]
    n = direction / np.linalg.norm(direction)
    z = abs(n @ r[:, 2])
    support = size[1] * z + size[0] * np.sqrt(max(0, 1 - z * z))
    lower = abs(n @ (p - c)) - support - abs(n) @ half
    require(lower <= upper[0] + 1e-8, "support")
    return max(0, lower), upper[0]


def narrow(model, files):
    from json import loads

    params = read(SITE_SPEC)
    objects = {(s, k): (c, b) for s, _, _, objs in layouts(params) for k, c, b in objs}
    with (files / "sweeps.csv").open() as f:
        unknown = {
            (r["slot"], int(r["site"]), r["object"])
            for r in csv.DictReader(f)
            if r["status"] == "UNKNOWN_CLEARANCE"
        }
    d = mj.MjData(model)
    groups = defaultdict(list)
    with (files / "intervals.csv").open() as f:
        for r in csv.DictReader(f):
            key = r["slot"], int(r["site"]), r["object"]
            if key not in unknown:
                continue
            c, b = objects[key[1:]]
            require(loads(r["geom_ids"]) == [7] and model.geom_type[7] == 5, "cylinder candidates")
            trace = hand(R6 / "runs" / r["run"])
            for i in range(int(r["first_row"]), int(r["last_row"]) + 1):
                d.qpos[:] = trace[i, 16:43]
                mj.mj_fwdPosition(model, d)
                lo, hi = cylinder_bound(
                    d.geom_xpos[7], d.geom_xmat[7].reshape(3, 3), model.geom_size[7], c, b
                )
                groups[key].append((lo, hi))
    require(set(groups) == unknown, "unresolved rows")
    for (slot, site, obj), bounds in groups.items():
        low, high = np.min(bounds, axis=0)
        yield dict(
            slot=slot,
            site=site,
            object=obj,
            geom=7,
            unresolved_rows=len(bounds),
            min_subset_low_mm=1000 * low,
            min_subset_high_mm=1000 * high,
            sampled_clearance_met=bool(low >= params["clearance_m"]),
            motion_authority=False,
        )


def retained(model):
    d = mj.MjData(model)
    c, half = list(layouts(read(SITE_SPEC)))[1][3][0][1:]
    screen = read(next((R6 / "screen").glob("*/workspace.json")))
    for witness in read(next((R6 / "report").glob("*/station2.json"))):
        run = witness["run"]
        h = hand(R6 / "runs" / run)
        t = witness["sim"]
        k = witness["geom"]
        require(k == 7 and model.geom_type[k] == 5, "site 2 cylinder")
        point = np.array(witness["xyz"])
        slack = []
        for i in np.flatnonzero(h[:, 1] == t):
            d.qpos[:] = h[i, 16:43]
            mj.mj_fwdPosition(model, d)
            unit = d.geom_xmat[k].reshape(3, 3)[:, 2]
            offset = point - d.geom_xpos[k]
            axial = unit @ offset
            margin = min(
                model.geom_size[k, 1] - abs(axial),
                model.geom_size[k, 0] - np.linalg.norm(offset - axial * unit),
                (half - abs(point - c)).min(),
            )
            slack.append(margin)
        require(
            any(abs(m - witness["interior_m"]) < 1e-9 and m > 0 for m in slack), "shared interior"
        )
        result = next(a for a in screen if a["run"] == run)
        desk = min(
            (r for r in result["rows"] if r["site"] == 1 and r["object"] == "desk"),
            key=lambda r: r["separation_mm"],
        )
        yield dict(
            run=run,
            site1_geom=desk["geom"],
            site1_sim_s=desk["sim_s"],
            site1_SAT_mm=desk["separation_mm"],
            site2_geom=k,
            site2_sim_s=t,
            site2_shared_interior_mm=witness["interior_m"] * 1000,
            source="R6_W0_projection",
        )


if __name__ == "__main__":
    out = stage_dir("W2bounds")
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    result = list(narrow(model, source("W2geometry")))
    rows(out / "narrow.csv", result)
    rows(out / "retained.csv", retained(model))
    count = sum(row["sampled_clearance_met"] for row in result)
    finish(
        "W2bounds",
        out,
        "PROJECTIONS_ONLY",
        f"仅核对保守界未决项 {count}/{len(result)} 和四个既有点证据。无运动准入。",
    )
