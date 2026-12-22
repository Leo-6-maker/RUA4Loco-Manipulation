"""Fixed R4 layouts against all retained F0 samples. No scene editing or stepping."""

import csv
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, lines, read, require, rows, source, write
from review_sys0 import hand
from wbc_sweep import boxes

SITE_SPEC = Path("configs/experiments/SYS0_R4_D.json")


def intervals(mask, clock):
    ids = np.flatnonzero(mask)
    if not len(ids):
        return []
    breaks = (np.diff(ids) > 1) | (np.diff(clock[ids]) > 0.020000001)
    return [(int(z[0]), int(z[-1])) for z in np.split(ids, np.flatnonzero(breaks) + 1)]


def layouts(parameters):
    half = np.array(parameters["table_half"])
    for site, item in enumerate(parameters["sites"], 1):
        # Field 4 is the requested tool pitch in grasp_station, never a desk yaw.
        station = np.array(item[:3])
        center = station + [half[0] - parameters["front"], 0, -0.020 - half[2]]
        yield site, station, item[3], [("desk", center, half), ("cube", station, np.full(3, 0.020))]


def projection(p, r, size, kind, c, half):
    if kind == 6:
        return boxes(p, r, size, c, half)
    if kind == 2:
        return np.linalg.norm(np.maximum(np.abs(p - c) - half, 0), axis=1) - size[0]
    require(kind in (3, 5), "shape")
    z = np.abs(r[:, :, 2])
    radius = size[0] * np.sqrt(np.maximum(0, 1 - z * z)) if kind == 5 else size[0]
    ext = z * size[1] + radius
    return np.max(abs(p - c) - ext - half, axis=1)


def closest(p, rot, size, kind, c, half, shrink=0.0):
    """Feasible point pairs give upper bounds. Only interior points prove curve overlap."""

    def clamp(x, lim):
        return np.maximum(np.minimum(x, lim), -lim)

    def ball(x):
        radius = size[0] - shrink
        return x * (radius / np.maximum(radius, np.linalg.norm(x, axis=1)))[:, None]

    def to_shape(q):
        x = np.einsum("nji,nj->ni", rot, q - p)
        if kind == 2:
            near = ball(x)
        elif kind == 6:
            near = clamp(x, size - shrink)
        else:
            spine = np.zeros_like(x)
            spine[:, 2] = clamp(x[:, 2], size[1] - shrink)
            residual = x - spine
            if kind == 5:
                residual[:, 2] = 0
            near = spine + ball(residual)
        return p + np.einsum("nij,nj->ni", rot, near)

    x = c + clamp(p - c, half - shrink)
    for _ in range(48):
        a = to_shape(x)
        b = c + clamp(a - c, half - shrink)
        if np.max(np.linalg.norm(b - x, axis=1)) < 1e-11:
            break
        x = b
    return np.linalg.norm(a - b, axis=1), a


def evidence(p, r, size, kind, c, half, bound):
    if kind in (2, 6):
        return bound < -1e-9, None
    overlap = np.zeros(len(p), dtype=bool)
    ids = np.flatnonzero(bound < -1e-9)
    if not len(ids):
        return overlap, None
    dist, points = closest(p[ids], r[ids], size, kind, c, half, shrink=1e-5)
    diff = points - p[ids]
    height = np.einsum("ij,ij->i", diff, r[ids, :, 2])
    radial = diff - r[ids, :, 2] * height[:, None]
    axis = np.maximum(0, abs(height) - size[1])
    if kind == 5:
        inside = np.minimum(size[1] - abs(height), size[0] - np.linalg.norm(radial, axis=1))
    else:
        inside = size[0] - np.hypot(np.linalg.norm(radial, axis=1), axis)
    margin = np.minimum(inside, (half - abs(points - c)).min(axis=1))
    ok = (margin > 1e-8) & (dist <= 1e-7)
    overlap[ids] = ok
    if not np.any(ok):
        return overlap, None
    best = int(np.argmax(np.where(ok, margin, -np.inf)))
    return overlap, dict(
        row=int(ids[best]), xyz=points[best].tolist(), interior_m=float(margin[best])
    )


def sweep_target(m, ids, pos, rot, h, c, half, *, meta, phase, safety):
    gaps = []
    hits = []
    witness = []
    for j, k in enumerate(ids):
        kind = int(m.geom_type[k])
        size = m.geom_size[k]
        p, r = pos[:, j], rot[:, j]
        bound = projection(p, r, size, kind, c, half)
        mask, point = evidence(p, r, size, kind, c, half, bound)
        if point:
            witness.append(dict(**meta, geom=int(k), sim_s=h[point["row"], 1], **point))
        gaps.append(bound)
        hits.append(mask)
    values = np.stack(gaps, axis=1)
    any_overlap = np.stack(hits, axis=1)
    minimum = values.min(axis=1)
    hit = any_overlap.any(axis=1)
    i, j = np.unravel_index(np.argmin(values), values.shape)
    k = ids[j]
    # A witness or strict OBB overlap proves zero unsigned distance.
    # Otherwise quote the global lower bound and a feasible pair, not penetration depth.
    upper = (
        0.0
        if hit.any()
        else float(
            closest(
                pos[i : i + 1, j], rot[i : i + 1, j], m.geom_size[k], int(m.geom_type[k]), c, half
            )[0][0]
        )
    )
    lower = max(0.0, float(minimum[i]))
    require(lower <= upper + 1e-8, "distance bracket")
    status = (
        "OVERLAP" if hit.any() else ("UNKNOWN_CLEARANCE" if lower < safety else "SAMPLED_CLEAR")
    )
    summary = dict(
        **meta,
        status=status,
        lower_mm=lower * 1000,
        upper_mm=upper * 1000,
        projection_mm=minimum[i] * 1000,
        geom=int(k),
        link=m.body(m.geom_bodyid[k]).name,
        row=int(i),
        sim_s=float(h[i, 1]),
        phase=phase(i),
        overlap_rows=int(sum(hit)),
        near_or_unknown_rows=int(sum((minimum < safety) & ~hit)),
    )
    segments = []
    for reason, mask in [("OVERLAP", hit), ("INSUFFICIENT_BOUND", (minimum < safety) & ~hit)]:
        for ix, end in intervals(mask, h[:, 1]):
            active = any_overlap if reason == "OVERLAP" else values < safety
            geoms = np.asarray(ids)[active[ix : end + 1].any(axis=0)]
            segments.append(
                dict(
                    **meta,
                    reason=reason,
                    first_row=ix,
                    last_row=end,
                    start_sim_s=h[ix, 1],
                    end_sim_s=h[end, 1],
                    first_phase=phase(ix),
                    last_phase=phase(end),
                    geom_ids=list(map(int, geoms)),
                    samples=end - ix + 1,
                )
            )
    return summary, segments, witness


def poses(model, ids, h, reg):
    d = mj.MjData(model)
    pos = np.empty((len(h), len(ids), 3))
    rot = np.empty((*pos.shape, 3))
    mpos = np.empty((len(h), 3))
    mrot = np.empty((len(h), 3, 3))
    tcp = np.empty((len(h), 3))
    for i, state in enumerate(h[:, 16:43]):
        d.qpos[:] = state
        mj.mj_fwdPosition(model, d)
        pos[i] = d.geom_xpos[ids]
        rot[i] = d.geom_xmat[ids].reshape(-1, 3, 3)
        mpos[i] = d.body("x5_base_link").xpos
        mrot[i] = d.body("x5_base_link").xmat.reshape(3, 3)
        tcp[i] = d.site("x5_ee").xpos
    b = int(h[:, 0].searchsorted(reg["wall"]))
    require(
        h[b, 0] == reg["wall"]
        and np.max(abs(mpos[b] - reg["final"]["mount"][:3])) < 1e-8
        and np.max(abs(tcp[b] - reg["final"]["tcp"][:3])) < 1e-8,
        "A0 registration",
    )
    return pos, rot, mpos, mrot, tcp, b


def station_projection(out):
    regs = read(source("A0") / "registration.json")
    with (source("A0") / "endpoint_vectors.csv").open() as file:
        pairs = list(csv.DictReader(file))
    params = read(SITE_SPEC)
    m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    ids = np.flatnonzero((m.geom_bodyid > 0) & ((m.geom_contype > 0) | (m.geom_conaffinity > 0)))
    require(len(ids) == 30 and m.nq == 27, "frozen model")
    results = []
    detail = []
    witnesses = []
    spans = []
    limits = []
    first = {}
    for slot, reg in regs.items():
        if not slot.startswith("F0-"):
            continue
        folder = R6 / "runs" / reg["run"]
        h = hand(folder)
        require(
            np.isfinite(h).all() and np.all(h[:, 14] == 27) and np.all(np.diff(h[:, 1]) >= 0),
            "physical samples",
        )
        pos, rot, mpos, mrot, tcp, b = poses(m, ids, h, reg)
        phases = [(t, v) for t, k, v in lines(folder / "ros.jsonl") if k == "phase"]

        def phase(i, h=h, phases=phases):
            return next((v for t, v in reversed(phases) if t <= h[i, 0]), "startup")

        j = h[:, 35:41]
        margin = np.minimum(m.jnt_range[13:19, 1] - j, j - m.jnt_range[13:19, 0])
        common = dict(slot=slot, run=reg["run"])
        for label, mask in (
            ("MARGIN", margin.min(axis=1) < params["joint_margin_rad"]),
            ("LIMIT", margin.min(axis=1) < 0),
            ("GAP", np.diff(h[:, 1], prepend=h[0, 1]) > 0.020000001),
        ):
            for i, e in intervals(mask, h[:, 1]):
                limits.append(
                    dict(
                        **common,
                        kind=label,
                        start_row=i,
                        end_row=e,
                        sim_s=h[i, 1],
                        last_sim_s=h[e, 1],
                        minimum_rad=margin[i : e + 1].min(),
                        phase=phase(i),
                    )
                )
        related = [p for p in pairs if slot in (p["first"], p["second"])]
        require(len(related) == 9, "peer gate")
        v_first = (
            "ANCHOR"
            if slot == "F0-01"
            else next(p["gate"] for p in related if p["first"] == "F0-01")
        )
        for site, station, pitch, objects in layouts(params):
            all_rel = np.einsum("nji,nj->ni", mrot, station - mpos)
            local = all_rel[b]
            transform = mrot[b].T
            residual = np.linalg.norm(mrot[b] @ local + mpos[b] - station)
            require(residual < 1e-9, "transform")
            anchor = first.setdefault(site, local)
            current = {}
            for name, c, half in objects:
                row, spans_here, points = sweep_target(
                    m,
                    ids,
                    pos,
                    rot,
                    h,
                    c,
                    half,
                    meta=dict(**common, site=site, object=name),
                    phase=phase,
                    safety=params["clearance_m"],
                )
                detail.append(row)
                current[name] = row
                spans.extend(spans_here)
                witnesses.extend(points)
            local_tcp = transform @ (tcp[b] - mpos[b])
            delta = local - local_tcp
            require(
                abs(np.linalg.norm(delta) - np.linalg.norm(station - tcp[b])) < 1e-9, "distance"
            )
            desk, cube = current["desk"], current["cube"]
            statuses = [desk["status"], cube["status"]]
            results.append(
                dict(
                    **common,
                    site=site,
                    world_gate_vs_first=v_first,
                    world_fails_of_9=sum(r["gate"] == "FAIL" for r in related),
                    world_group="FAIL",
                    world_target_m=station.tolist(),
                    tool_pitch_rad=pitch,
                    station_world_rotation="I",
                    registered_row=b,
                    wall_s=h[b, 0],
                    sim_s=h[b, 1],
                    t_BS_mm=(local * 1000).tolist(),
                    R_BS=transform.tolist(),
                    desk_B_mm=(transform @ (objects[0][1] - mpos[b]) * 1000).tolist(),
                    delta_first_mm=1000 * np.linalg.norm(local - anchor),
                    tcp_to_station_B_mm=(delta * 1000).tolist(),
                    tcp_distance_mm=1000 * np.linalg.norm(delta),
                    transform_error_mm=1000 * residual,
                    variation_from_B_mm=1000 * np.linalg.norm(all_rel - local, axis=1).max(),
                    samples=len(h),
                    first_s=h[0, 1],
                    last_s=h[-1, 1],
                    gap_ms=1000 * np.diff(h[:, 1]).max(),
                    min_arm_margin_rad=margin.min(),
                    min_B_margin_rad=margin[h[:, 0] >= reg["start"]].min(),
                    desk=desk["status"],
                    desk_min_low_mm=desk["lower_mm"],
                    desk_min_high_mm=desk["upper_mm"],
                    cube=cube["status"],
                    cube_min_low_mm=cube["lower_mm"],
                    cube_min_high_mm=cube["upper_mm"],
                    observations="OVERLAP"
                    if "OVERLAP" in statuses
                    else "INSUFFICIENT"
                    if "UNKNOWN_CLEARANCE" in statuses
                    else "SAMPLED_CLEAR",
                    reachability="UNKNOWN",
                    station_loaded=False,
                    continuous=False,
                    permitted=False,
                )
            )
        print(slot, len(h), [r["observations"] for r in results[-5:]], flush=True)
    require(len(results) == 50, "F0 x layouts")
    rows(out / "station_relative.csv", results)
    rows(out / "sweeps.csv", detail)
    rows(out / "intervals.csv", spans)
    rows(out / "margin_intervals.csv", limits)
    write(out / "interior_points.json", witnesses)
    return dict(
        starts=10,
        configurations=50,
        geoms=len(ids),
        rows=sum(r["samples"] for r in results if r["site"] == 1),
        envelope_per_site={
            str(s): {
                status: sum(r["site"] == s and r["observations"] == status for r in results)
                for status in ("OVERLAP", "INSUFFICIENT", "SAMPLED_CLEAR")
            }
            for s in range(1, 6)
        },
        physical_workstations=0,
        missions=0,
        admitted=0,
    )


if __name__ == "__main__":
    from r7_common import finish, stage_dir

    folder = stage_dir("W2geometry")
    info = station_projection(folder)
    write(folder / "summary.json", info)
    finish(
        "W2geometry",
        folder,
        "PROJECTIONS_ONLY",
        f"F0 十次共 {info['rows']} 帧。固定工位未加载，零准入。",
    )
