"""Read-only SYS0-R2 reconstruction, with no simulator process or transport."""

from collections import defaultdict
from itertools import combinations
from pathlib import Path

import home_summary
import mujoco as mj
import numpy as np
from check_e005 import need, read, sha
from handoff_archive import DISPLAY, pack
from handoff_data import Trace, csvout, deg
from handoff_layers import accuracy, pd, quaternion, stream
from handoff_t0 import path, trace
from home_history import edges
from home_score import inspect
from home_summary import rows
from reach_backend import R2, ROOT, SPEC, WS, bind, guarded_probe, installed, synthetic
from sys0_mount import rotation

from rua.evaluation.r1 import restarts
from rua.evaluation.reach import same_time
from rua.evaluation.record import revision, run_dir, write_json
from rua.skills.feedback_reach import preview
from rua.studio.native import SCENE, NativeModel


def fk(model):
    d = mj.MjData(model)

    def calc(v):
        d.qpos[19:25] = v[6:12]
        mj.mj_forward(model, d)
        seat = d.body("x5_base_link")
        tip = d.site("x5_ee")
        rot = rotation(*v[3:6]) @ seat.xmat.reshape(3, 3).T
        return np.r_[v[:3] + rot @ (tip.xpos - seat.xpos), quaternion(rot @ tip.xmat.reshape(3, 3))]

    return calc


def compare(x, sel, calc):
    b = x.b

    def series(i, h):
        if h:
            return [(b[i, 7], None, b[i, 32:44])]
        return [(sel[i, 3], sel[i, 16], sel[i, 32:44]), (sel[i, 4], sel[i, 14], sel[i, 44:56])]

    for j in np.flatnonzero(np.diff(sel[:, 5]) != 0) + 1:
        for h in (0, 150):
            u, v = series(j - 1, h), series(j, h)
            a, t = u[0][0], v[0][0]
            old, advanced, new = same_time(u, v, a, t)
            if not max(sel[j - 1 : j + 1, 6]) <= t <= min(sel[j - 1 : j + 1, 7]):
                advanced = None
            z0 = calc(old)[2]
            z1 = calc(new)[2]
            adv = calc(advanced)[2] if advanced is not None else None
            row = dict(
                seq=j + 1,
                offset=h,
                t=t,
                old=sel[j - 1, 5],
                new=sel[j, 5],
                dt_ms=(t - a) * 1000,
                rolling_mm=(z1 - z0) * 1000,
                advance_mm=None if adv is None else (adv - z0) * 1000,
                revision_mm=None if adv is None else (z1 - adv) * 1000,
                coverage="UNKNOWN" if adv is None else "same segment",
            )
            if adv is not None:
                for prefix, val in (
                    ("advance", calc(advanced) - calc(old)),
                    ("revision", calc(new) - calc(advanced)),
                ):
                    for axis, z in zip("xy", val[:2], strict=True):
                        row[prefix + "_" + axis] = z * 1000
            else:
                row.update(advance_x=None, advance_y=None, revision_x=None, revision_y=None)
            yield row


def preflight(x, ee, out):
    t, pre = next((t, v) for t, k, v in x.events if k == "precheck")
    now = pre["controller"]
    m = np.array(pre["actual"])
    r = x.target
    # A single stationary solver target is a hold. Require independent live MRT coverage.
    i = int(np.flatnonzero((x.b[:, 1] <= t) & (x.b[:, 4] <= now))[-1])
    s = stream(x, "selected", 256)[i]
    need(
        x.b[i, 1] <= t
        and s[6] <= now <= s[7]
        and 0 <= now - s[5] <= 0.25
        and 0 <= t - x.b[i, 1] <= 0.1
        and pre["age"]["ee"] <= 0.1
        and len(pre["reference_window"][0]) == 1,
        "stale",
    )
    np.testing.assert_allclose(pre["reference_window"][1][0], r, atol=1e-7)
    old = path(x)
    goal = m.copy()
    goal[2] += 0.010
    pub = next(v for tm, k, v in reversed(x.events) if tm <= t and k == "publisher")
    last = np.searchsorted(x.wall, t, side="right") - 1
    need(
        pub["name"] == "rua_sim_observer" and x.h[last, 10] == 15 and t - x.wall[last] <= 0.1,
        "guard",
    )
    stop = guarded_probe(
        pre, s, pub["name"], int.from_bytes(bytes(pub["gid"]), "big"), bool(x.h[last, 11]), goal, ee
    )
    need(stop == "reference gap", "gate changed")
    p = preview(m, r, goal, now, 0.005, 1)
    stamps, q = bind(ee, p, m)

    def mm(a, b):
        return 1000 * np.linalg.norm(np.subtract(a, b)[..., :3], axis=-1)

    checks = mm(q, m)
    first = int(np.flatnonzero(checks > 10)[0])
    need(
        mm(p.candidate[0], r) < 1e-9 and mm(q[0], m) < 1e-7 and max(checks) > 10,
        "counterexample lost",
    )
    write_json(
        out / (x.key + "_proposal.json"),
        dict(
            source="OFFLINE",
            t=now,
            measured=m.tolist(),
            desired=p.desired,
            reference=r.tolist(),
            candidate=p.candidate,
            bound=q,
            stamps=stamps,
            historical_selected_source=float(s[5]),
            historical_target=x.b[i, 76:83].tolist(),
            published=False,
            solver_target=None,
            selected=None,
            applied=None,
        ),
    )
    return t, dict(
        ctrl=now,
        skill_stop=stop,
        gap_mm=mm(m, r),
        angle=deg(m[3:], r[3:]),
        first_candidate_bad=0,
        actual_bound_first_mm=checks[0],
        first_bound_bad=first,
        bad_dt=stamps[first] - now,
        bad_mm=checks[first],
        bound_peak=max(checks),
        candidate_from_R=max(mm(p.candidate, r)),
        desired_from_M=max(mm(p.desired, m)),
        C2_max=old[0]["M_max_mm"],
        C_offset_max=old[1]["M_max_mm"],
        C_cont_max=old[2]["M_max_mm"],
        active_age_ms=(now - s[5]) * 1000,
        nominal_now="UNKNOWN" if s[3] != now else "observed",
        C="BLOCKED",
        reach="BLOCKED",
        sent=0,
    )


def endpoints(x, logs):
    f = logs["v1"]["B_hold"]["final"]

    ii = np.flatnonzero(
        (x.wall < x.end)
        & (x.wall >= x.times["B_hold"])
        & (np.linalg.norm(x.p - f["tcp"][:3], axis=1) < 1e-9)
    )
    j = int(ii[-1])
    i, _ = edges(x)
    d = mj.MjData(x.m)

    def state(k):
        d.qpos[:] = x.h[k, 16:43]
        mj.mj_forward(x.m, d)
        mount = d.body("x5_base_link")
        rot = mount.xmat.copy().reshape(3, 3)
        return (x.p[k], mount.xpos.copy(), rot.T @ (x.p[k] - mount.xpos), rot)

    k = np.searchsorted(x.v, x.v[i] + 4)
    return logs, state(i - 1), state(j), state(k), x.v[j] - x.v[i]


def pairs(data):
    for a, b in combinations(data, 2):
        p = restarts([a[0], b[0]])[0]

        def mm(v):
            return np.linalg.norm(v) * 1000

        u, v = a[2], b[2]
        move = v[1] - u[1]
        turn = (v[3] - u[3]) @ u[2]
        arm = v[3] @ (v[2] - u[2])
        need(mm(move + turn + arm - v[0] + u[0]) < 1e-7, "closure")
        yield dict(
            a=p["a"][-8:],
            b=p["b"][-8:],
            status=p["status"],
            **p["xyz_mm"],
            rad=p["arm_rad"],
            home=mm(b[1][0] - a[1][0]),
            local=mm(arm),
            rotation=mm(turn),
            phase_ms=(b[4] - a[4]) * 1000,
            same_4s=mm(b[3][0] - a[3][0]),
            dx=1000 * move[0],
            dy=1000 * move[1],
            dz=1000 * move[2],
        )


def audit(out, archive):
    model = NativeModel(WS / SCENE)
    ee = installed()
    home_summary.ROOT = R2
    group = list(home_summary.cohort())
    need(len(group) == 8, "incomplete cohort")
    collected = defaultdict(list)
    f = defaultdict(list)
    index = {}
    cache = {}
    for _, folder, doc, meta in group:
        x = Trace(R2, doc)
        inspect(x, meta["arm"])
        short = x.key[-8:]
        print(short, flush=True)
        info = dict(slot=meta["slot"], run=short, variant=meta["arm"], stage=meta["stage"])
        log = read(x.folder / "metrics.json")
        spec = read(x.folder / "manifest.json")
        load = read(x.folder / "loaded.json")
        for file, h in spec["inputs"].items():
            if file not in cache:
                cache[file] = sha(WS / file)
            need(cache[file] == h, file)
        for part, key in (
            ("fixed", "binary"),
            ("go2_x5_ocs2_node", "WBC"),
            ("mobile_manipulator_mpc_node", "MPC"),
        ):
            need(
                load[part]["sha"]
                == rows(Path("reports/SYS0_R2/identity.csv"))[meta["slot"] - 1][key],
                part,
            )
        need(
            log["startup"] == list("01352")
            and log["v1"]["startup"]
            and not log["v1"]["interventions"]
            and log["exits"] == [0, 0]
            and log["chain"]["class"] == "PASS"
            and not log["chain"]["late_apply"]
            and not spec["git_dirty"],
            "A/stop",
        )
        metrics = log["v1"]["B_hold"]
        mask = (x.wall >= x.times["B_hold"]) & (x.wall < x.end)
        heights = x.imu[mask, 2]
        drift = 1000 * np.linalg.norm(x.p[mask] - x.p[mask][0], axis=1).max()
        need(
            metrics["qualified"]
            and metrics["wall_s"] >= 4
            and np.all(x.h[mask, 10] == 15)
            and np.ptp(heights) <= 0.03
            and 0.15 < min(heights) <= max(heights) < 0.5
            and drift <= 30,
            "B",
        )
        if meta["stage"] == "confirm":
            f[meta["arm"]].append(endpoints(x, log))
        sel = stream(x, "selected", 256)
        steps = stream(x, "steps", 184)
        checks = accuracy(x, sel, steps)[0]
        need(
            np.max(abs(0.4 * x.b[:, 26:32] - x.b[:, 62:68])) < 1e-6
            and np.max(abs(x.b[:, 38:44] - x.b[:, 56:62])) < 1e-6
            and np.all(x.b[:, 7] <= sel[:, 7]),
            "actuation",
        )
        if meta["arm"] == "A":
            pd(x)
        else:
            first, last = edges(x)
            need(np.all(x.c[first:last, 8:14] == x.c[first - 1, 8:14]), "B HOME fallback")
        trace(x, out)
        applied = rows(out / (x.key + "_matched.csv"))
        need(
            sha(out / (x.key + "_matched.csv")) == sha(folder / (x.key + "_matched.csv")),
            "application",
        )
        when, pre = preflight(x, ee, out)
        calc = fk(x.m)
        cells = rows(folder / "policy.csv")
        need(
            len(cells) == len(sel)
            and all(
                float(z["controller"]) == v[3] and float(z["source"]) == v[5]
                for z, v in zip(cells, sel, strict=True)
            ),
            "policy alignment",
        )
        need(
            max(float(z["controller_fk"]) for z in cells) < 0.001
            and max(float(z["imu_transform"]) for z in cells) < 0.001,
            "frame",
        )
        np.savez_compressed(
            out / (short + "_aligned.npz"),
            t=x.b[:, 4],
            wall=x.b[:, 1],
            switch=x.start,
            actual=np.array(
                [float(z["measured_z"]) if z["covered"] == "1" else np.nan for z in cells]
            ),
            target=x.target,
            nominal=np.array([float(z["nom_z"]) for z in cells]),
            ahead=np.array([calc(v)[2] - x.target[2] for v in x.b[:, 32:44]]) * 1000,
            error=np.array([float(z["actual"]) if z["covered"] == "1" else np.nan for z in cells]),
            ms=np.array([float(z["ms"]) for z in cells]),
            held=x.times["B_hold"] - x.start,
        )
        t0, j = edges(x)
        n = sum(float(a["ms"]) <= 250 for a in cells)
        peak = int(np.argmax(np.diff([calc(v)[2] for v in x.b[:n, 32:44]]))) + 1
        need(
            int(rows(Path("reports/SYS0_R2/forecast.csv"))[meta["slot"] - 1]["seq_after"])
            == peak + 1,
            "peak",
        )
        change = list(compare(x, sel, calc))
        csvout(out / (short + "_revisions.csv"), change)
        for row in change:
            if row["seq"] == peak + 1:
                collected["peak"].append(dict(**info, **row))
        current = [q for q in change if q["offset"] == 0 and q["advance_mm"] is not None]
        marks = read(folder / "events.json")
        marks.update({"前视上移峰值（预测）": x.b[peak, 1], "首点越界（离线预检）": when})
        i0 = int(applied[0]["bridge"]) - 1
        end = np.searchsorted(x.b[:, 1], x.end - 0.5)
        marks["稳定快照"] = x.b[end, 1]
        for label, i in [("first", i0), ("revision", peak), ("stable", end)]:
            a = x.b[i]
            y = sel[i]
            row = cells[i]
            need(float(row["source"]) == y[5] and float(row["controller"]) == a[4], "clock")
            nom = calc(y[32:44])
            match = next((v for v in applied if int(v["bridge"]) == i + 1), None)
            c = x.c[int(match["i"])] if match else None
            measured = steps[int(row["step"]) - 1]
            d = mj.MjData(x.m)
            d.qpos[:] = measured[4:31]
            mj.mj_forward(x.m, d)
            centre = (d.site("left_inner").xpos + d.site("right_inner").xpos) * 0.5

            def xyz(prefix, v):
                return {prefix + k: v[axis] * 1000 for axis, k in enumerate("xyz")}

            rec = dict(
                **info,
                point=label,
                seq=i + 1,
                time=a[4],
                source=y[5],
                **xyz("nom_", nom[:3] - x.target[:3]),
                **xyz("M_", measured[163:166] - x.target[:3]),
                **xyz("ahead_", calc(a[32:44])[:3] - x.target[:3]),
                **{
                    k: row[k]
                    for k in (
                        "mount_x",
                        "mount_y",
                        "mount_z",
                        "joint_x",
                        "joint_y",
                        "joint_z",
                        "skew_ms",
                        "covered",
                        "controller_fk",
                        "imu_transform",
                    )
                },
                fingers_mm=np.linalg.norm(centre - measured[163:166]) * 1000,
                bridge_J4=a[59],
                velocity=a[65],
                used=match is not None,
                ctrl=None if c is None else c[35],
                ff=None if c is None else c[71],
                feedback=max(abs(a[20:32] - y[20:32])),
            )
            collected["points"].append(rec)
            if short == "d05d4d47" and label != "first":
                write_json(
                    out / (label + ".json"),
                    dict(
                        run=x.key,
                        selected=y.tolist(),
                        bridge=a.tolist(),
                        fk=nom.tolist(),
                        fk_eval=calc(y[44:56]).tolist(),
                        fk_obs=calc(a[44:56]).tolist(),
                        zero_fk=calc(y[56:68]).tolist(),
                        target=x.target.tolist(),
                        mode="WBC",
                        warm="UNKNOWN",
                        initial_solution="UNKNOWN",
                        solver_stop="UNKNOWN",
                    ),
                )
        tail = (x.wall >= x.end - 1) & (x.wall < x.end)
        rms = 1000 * np.sqrt(np.mean(np.sum((x.p[tail] - x.target[:3]) ** 2, axis=1)))
        need(abs(rms - meta["rms"]) < 1e-6, "RMS")
        collected["runs"].append(
            dict(
                **info,
                **pre,
                A=True,
                B=metrics["wall_s"],
                drift=drift,
                rms=rms,
                drop=meta["drop"],
                n=len(sel),
                applied=len(applied),
                feedback=checks["feedback_delta"],
                switches=len(change) // 2,
                covered=len(current),
                ack=meta["ack"],
                exit=0,
                protection=0,
            )
        )
        code = "预检" if meta["stage"] == "preflight" else f"P{meta['pair']}"
        index[x.key] = pack(
            x,
            archive,
            model,
            collected["replay"],
            extra=marks,
            label=f"R2 {code} · {meta['arm']} · 历史空载",
        )
    for arm, values in f.items():
        collected["restart"].extend(dict(variant=arm, **z) for z in pairs(values))
    write_json(archive / "index.json", index)
    print(archive, sha(archive / "index.json"))
    for k, v in collected.items():
        csvout(out / (k + ".csv"), v)
    write_json(out / "inputs.json", cache)


if __name__ == "__main__":
    out = run_dir(ROOT, "audit")
    print(out, flush=True)
    write_json(out / "registration.json", dict(**revision(), settings=SPEC))
    csvout(out / "synthetic.csv", synthetic(out))
    audit(out, run_dir(DISPLAY, "archive"))
