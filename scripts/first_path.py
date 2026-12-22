"""Read-only postflight sweeps. No publishers, dynamics or object coupling."""

import grasp_station as g
import mujoco as mj
import numpy as np
from first_build import SPEC, need, read, write_json
from first_pre import R4, register, sample
from first_score import load
from handoff_data import csvout
from native.first_math import HI, LO, Servo, angular, correction, profile, smooth
from run_first import identity, verify_run


def check_clock(t):
    need(len(t) > 1 and np.min(np.diff(t)) > 0 and max(np.diff(t)) <= 0.02000001, "motion clock")


def score_q2(p):
    o, h, s, t, c, events, ph = load(p)
    first, position, rot = next(v for _, k, v in events if k == "goal")
    a = o[(o[:, 0] >= ph["track"]) & (o[:, 0] < ph["stop"])]
    times = a[:, 1] - first
    check_clock(times)
    ref = np.array(position) + np.array([[0, 0, profile(dt)] for dt in times])
    errors = np.linalg.norm(a[:, 8:11] - ref, axis=1)
    angles = [np.linalg.norm(angular(v[11:20].reshape(3, 3) @ np.array(rot).T)) for v in a]
    progress = a[-1, 10] - position[2]
    need(times[0] <= 0.02 and times[-1] >= 3.5 and progress >= 0.004, "duration/progress")
    need(
        max(angles) <= 0.034906585 and max(errors) <= 0.02 and np.mean(errors**2) <= 0.01**2,
        "tracking",
    )
    idx = np.searchsorted(s[:, 1], a[:, 0])
    need(
        len(np.unique(a[:, 5])) >= 2
        and len(np.unique(idx)) == len(idx)
        and np.all(s[idx, 69:75] == a[:, 89:95]),
        "integration",
    )
    need(len({v[0] for _, k, v in events if k == "feedback"} & set(a[:, 5])) >= 2, "decisions")
    return dict(progress=progress, rms=np.sqrt(np.mean(errors**2)), peak=max(errors))


def gate(paths, stage):
    # Re-evaluate the frozen geometric constraints even after cold qualification.
    for p in paths:
        name = read(p / "manifest.json")["stage"]
        if name.startswith("Q1"):
            o, h, s, t, c, e, ph = load(p)
            end = next(z for z, key, _ in e if key == "B_end")
            q = h[np.searchsorted(o[:, 0], end) - 1, 16:43].copy()
            m = g.scene(np.array(g.CONF["sites"][0][:3]))
            samples, v = preview(m, q, name)
            need(v["max_rate"] <= 1 and v["max_acc"] <= 3 and v["max_cond"] <= 150, "profile")
            need(
                v["min_self"] > 0
                and v["min_margin"] >= 0
                and v["max_err"] <= 0.0001
                and v["max_angle"] <= 0.001,
                "no certified joint path",
            )
        if name == "Q2":
            score_q2(p)
        if name == "Q3-hand":
            o, h, s, t, c, e, ph = load(p)
            need(
                [v for _, k, v in e if k == "hand_reached"] == [1, 2, 3]
                and np.sum(h[:, 3] == 1) == 3
                and not np.any(h[:, 3] < 0),
                "finger qualification",
            )
    need(stage in ("Q2", "Q3-hand", "Q3-cancel"), "stage")


def distance(m, d, ids, b):
    r = m.geom_rbound
    delta = d.geom_xpos[ids] - d.geom_xpos[b]
    possible = ids[np.sum(delta**2, axis=1) < (r[ids] + r[b] + 0.05) ** 2]
    return min(
        ((mj.mj_geomDistance(m, d, int(i), b, 0.05, None), int(i)) for i in possible),
        default=(0.05, -1),
    )


def sweep(m, steps):
    d = mj.MjData(m)
    ids = np.flatnonzero((m.geom_bodyid > 0) & (m.geom_contype > 0))
    desk, block = [m.geom(k).id for k in ("desk", "block")]
    out = []
    for s in steps:
        d.qpos[:] = s[4:31]
        mj.mj_fwdPosition(m, d)
        gap, body = distance(m, d, ids, desk)
        cube, other = distance(m, d, ids, block)
        out.append((s[2], gap, body, cube, other))
    return np.array(out)


def nearest(m, v, col):
    i = np.argmin(v[:, col])
    k = int(v[i, col + 1])
    name = m.body(m.geom_bodyid[k]).name if k >= 0 else ">=50mm"
    return i, name


def planned(m, q, site, stage, station):
    d = mj.MjData(m)
    d.qpos[:] = q
    mj.mj_forward(m, d)
    query = g.geometry(m)
    data = []
    samples = []
    goal = np.array(site[:3]) + [SPEC["B"]["face_dx_m"], 0, 0]
    for phase, pt, ori, travel, _height in g.waypoints(
        d, goal, g.rotation(0, site[3], 0), closed=0.003
    ):
        # Empty close, extrapolated neither as contact nor object motion.
        d.qpos[25:27] = travel
        err, angle, cond = g.solve(m, d, pt, ori)
        joints = d.qpos[19:25].copy()
        row, state, pad = sample(m, d.qpos)
        samples.append(state)
        margin = min(min(joints - LO), min(HI - joints))
        errors = query(d, 0)
        data.append(
            dict(
                stage=stage,
                station=station,
                phase=phase,
                err_mm=err * 1000,
                angle=angle,
                condition=cond,
                margin=margin,
                x=row[8],
                y=row[9],
                z=row[10],
                pad_x=pad[0],
                pad_y=pad[1],
                pad_z=pad[2],
                **errors,
                **{f"j{k + 1}": j for k, j in enumerate(joints)},
            )
        )
    return data, samples


def preview(m, q, stage):
    origin = sample(m, q)[0]
    rot = origin[11:20].reshape(3, 3)
    servo = Servo()
    limits = []
    refs = []
    query = g.geometry(m)
    d = mj.MjData(m)
    # The static geometric solution and the command generator on a stationary
    # observation are distinct checks. Neither predicts the leg response.
    for step in range(1, 701):
        t = step * 0.005
        goal = origin[8:11] + [0, 0, profile(t)]
        target, _ = servo.step(origin, goal, rot, 0.005, smooth(t / 1.5))
        refs.append(target)
        if step % 10:
            continue
        row = origin.copy()
        scratch = q.copy()
        for _ in range(10):
            delta, err, angle, cond = correction(row, goal, rot)
            if err < 1e-7 and angle < 1e-6:
                break
            scratch[19:25] += delta
            row = sample(m, scratch)[0]
        d.qpos[:] = scratch
        mj.mj_forward(m, d)
        points = query(d, 0)
        limits.append(
            dict(
                stage=stage,
                t=t,
                target_z=goal[2],
                error=err,
                angle=angle,
                condition=cond,
                self_min=points["self_min"],
                margin=min(min(row[77:83] - LO), min(HI - row[77:83])),
                **{f"target{k + 1}": x for k, x in enumerate(target)},
            )
        )
    vel = np.diff(np.vstack([np.zeros(6), refs]), axis=0) / 0.005
    acc = np.diff(np.vstack([np.zeros(6), vel]), axis=0) / 0.005
    return limits, dict(
        stage=stage,
        max_rate=abs(vel).max(),
        max_acc=abs(acc).max(),
        max_cond=max(v["condition"] for v in limits),
        min_self=min(v["self_min"] for v in limits),
        min_margin=min(v["margin"] for v in limits),
        final_margin=limits[-1]["margin"],
        max_err=max(v["error"] for v in limits),
        max_angle=max(v["angle"] for v in limits),
    )


def collect():
    out = register("sweep")
    g.BIN = R4 / "predict-build" / g.BIN.parent.name / "node"
    entries = []
    spans = []
    plans = []
    samples = []
    refs = []
    check = []
    frozen = identity()
    for stage in ("Q1a", "Q1b", "Q1c"):
        p = verify_run(stage, frozen)
        o, h, s, _, _, events, ph = load(p)
        stop = next(t for t, k, v in events if k == "B_end")
        q = h[np.searchsorted(o[:, 0], stop) - 1, 16:43].copy()
        for station, site in enumerate(g.CONF["sites"], 1):
            m = g.scene(np.array(site[:3]))
            # Independent read-only collision check. On the installed 3.2.7
            # default query, swapping box order even changes penetration sign.
            # Never change the bench, simulator, trajectory or prior evidence.
            m.opt.enableflags |= mj.mjtEnableBit.mjENBL_NATIVECCD
            vv = sweep(m, s)
            np.save(out / f"{stage}_{station}.npy", vv)
            i, name = nearest(m, vv, 1)
            j, other = nearest(m, vv, 3)
            entries.append(
                dict(
                    stage=stage,
                    run=p.name,
                    station=station,
                    samples=len(vv),
                    desk_mm=vv[i, 1] * 1000,
                    t=vv[i, 0],
                    part=name,
                    block_mm=vv[j, 3] * 1000,
                    block_t=vv[j, 0],
                    block_part=other,
                    below_3=int(sum(vv[:, 1] < 0.003)),
                    **{f"q{k}": x for k, x in enumerate(s[i, 4:31])},
                )
            )
            if station == 1:
                a, b = preview(m, q, stage)
                refs.extend(a)
                check.append(b)
            path, states = planned(m, q, site, stage, station)
            spans.append(path)
            plans.extend(path)
            samples.extend(states)
            print(stage, station, round(vv[i, 1] * 1000, 3), name, flush=True)
    csvout(out / "sweep.csv", entries)
    csvout(out / "preview.csv", refs)
    csvout(out / "q2.csv", check)
    summary = []
    for row, urdf in zip(plans, g.urdf(out, samples), strict=True):
        row["urdf"] = urdf[31]
        row["fk_mm"] = 1000 * np.linalg.norm(urdf[25:28] - [row[k] for k in "xyz"])
        row["fail"] = " ".join(
            name
            for name, bad in dict(
                joint=row["margin"] < 0.02,
                desk=row["table"] < 0.003,
                self=row["self_min"] <= 0 or row["urdf"] < 0,
                IK=row["err_mm"] > 0.1
                or row["angle"] > 0.001
                or row["condition"] > 150
                or row["fk_mm"] > 0.1,
                approach=row["phase"] in ("open", "pre", "approach")
                and (min(row["left"], row["right"]) < -0.0001 or row["block"] < 0.003),
            ).items()
            if bad
        )
    csvout(out / "dry.csv", plans)
    for path in spans:
        hit = next((v for v in path if v["fail"]), None)
        summary.append(
            dict(
                stage=path[0]["stage"],
                station=path[0]["station"],
                n=len(path),
                first=hit["phase"] if hit else "",
                reason=hit["fail"] if hit else "",
                desk_mm=min(v["table"] for v in path) * 1000,
                min_joint=min(v["margin"] for v in path),
                min_self=min(v["self_min"] for v in path),
                max_cond=max(v["condition"] for v in path),
                max_error=max(v["err_mm"] for v in path),
                max_fk=max(v["fk_mm"] for v in path),
            )
        )
    csvout(out / "geometry.csv", summary)
    write_json(
        out / "scope.json",
        dict(
            measured="unloaded q only",
            hypothetical="table, block, dry path, static IK and command profile",
            stations=g.CONF["sites"],
            backup=None,
        ),
    )


if __name__ == "__main__":
    collect()
