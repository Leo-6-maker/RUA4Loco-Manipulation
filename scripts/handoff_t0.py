"""Audit the original handoff without new commands or state writes."""

import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from check_e005 import need, read, sha
from handoff_data import BASE, CFG, OLD, ROOT, Trace, csvout, deg

from rua.evaluation.handoff import window
from rua.evaluation.r1_request import request
from rua.evaluation.r2 import table
from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, NativeModel

WS = Path("../wbc_mujoco_minimal")
sys.path.insert(0, str(WS / "install/lib/python3.12/site-packages"))


def bounds(p, r):
    return float(np.linalg.norm(p[1] - p[0]) * 1000), float(
        abs(np.diff(np.linalg.norm(p - r, axis=1))[0]) * 1000
    )


def path(x):
    from go2_x5_planning import ee_trajectory as ee

    config = read(x.folder / "manifest.json")
    p = Path(ee.__file__).resolve()
    need(sha(p) == config["inputs"][str(p.relative_to(WS.resolve()))], "planner")
    need(not any(k == "send" for _, k, _ in x.events), "unexpected send")
    pre = next(v for _, k, v in x.events if k == "precheck")
    m = np.array(pre["actual"][:7])
    r = x.target
    np.testing.assert_allclose(r, pre["reference_window"][1][0][:7], atol=1e-7)
    rows = []
    for variant in ("C2", "R_offset", "R_keep"):
        doc = request("C2")
        if variant != "C2":
            for point in doc["ee"]["waypoints"]:
                point["position"] = (r[:3] + point["position"]).tolist()
                point["quaternion_xyzw"] = r[3:].tolist()
            doc["ee"]["frame"] = "world"
        epoch = pre["controller"]
        obj = ee.TaskTrajectory.from_dict(doc).bind(ee.Pose.from_state(m), None, epoch)
        if variant == "R_keep":
            obj.ee.start_pose = ee.Pose.from_state(r)
        points = []
        for j in range(26):
            ts, poses, _ = obj.window(epoch + 0.1 * j, 2.0, 0.05)
            if j == 0:
                first_dt = ts[1] - ts[0]
            points.append(np.array([pose.as_state() for pose in poses]))
        flat = np.concatenate(points)
        if variant == "C2":
            preview = next(v for _, k, v in x.events if k == "sys0_preview")
            for key, a in zip(
                ["first", "second", "end"], [flat[0], flat[1], flat[-1]], strict=True
            ):
                np.testing.assert_allclose(preview[key], a, atol=1e-9)
        seq = np.concatenate([np.diff(v[:, :3], axis=0) for v in points])
        row = dict(
            run=x.key,
            variant=variant,
            published=False,
            n=len(flat),
            raw_start=(m if variant == "C2" else r).tolist(),
            first=flat[0].tolist(),
            end=flat[-1].tolist(),
            first_dt=first_dt,
            step_mm=1000 * np.linalg.norm(seq[0]),
            step_deg=deg(flat[0, 3:], flat[1, 3:]),
            max_step_mm=1000 * np.linalg.norm(seq, axis=1).max(),
            max_step_deg=max(deg(v[1:, 3:], v[:-1, 3:]).max() for v in points if len(v) > 1),
        )
        for tag, origin in [("M", m), ("R", r)]:
            ds = np.linalg.norm(flat[:, :3] - origin[:3], axis=1) * 1000
            ang = deg(flat[:, 3:], origin[3:])
            for name, value in zip(
                ("first_mm", "max_mm", "first_deg", "max_deg"),
                (ds[0], ds.max(), ang[0], ang.max()),
                strict=True,
            ):
                row[tag + "_" + name] = value
        rows.append(row)
    return rows


def trace(x, out):
    b = x.b
    rx = table(x.folder, "rx")
    sw = table(x.folder, "update")

    def unique(data):
        result = {row[4]: row for row in data}
        need(len(result) == len(data), "ambiguous policy source")
        return result

    received, swaps = unique(rx), unique(sw)
    s = x.a
    arm = unique(s[s[:, 3] == 8])
    use = {r[6]: r for r in s if r[3] == 9 and r[4]}
    pub = defaultdict(list)
    for a in b:
        need(
            received[a[6]][1] <= swaps[a[6]][1] <= a[1] and a[74] == a[75] and a[83] == 1,
            "source order or nonstationary target",
        )
        pub[tuple(a[56:62])].append(a)
    applied = []
    for j, c in enumerate(x.c):
        if not (x.first <= c[1] < s[s[:, 3] == 5][-1, 1]):
            continue
        u = use[c[5]]
        got = arm[u[5]]
        choices = [v for v in pub[tuple(got[8:14])] if v[1] <= got[1]]
        if len(choices) != 1:
            continue
        a = choices[0]
        need(a[1] <= got[1] <= u[1] <= c[1] and c[86] == u[86], "order")
        applied.append(
            dict(
                run=x.key,
                i=j,
                cycle=int(c[86]),
                wall=c[1],
                rx=int(got[4]),
                bridge=int(a[0]),
                policy=int(swaps[a[6]][0]),
                source=a[6],
                sim=x.v[j],
                latency_ms=1000 * (u[1] - a[1]),
                skew_ms=1000 * (x.wall[j] - c[1]),
                q_copy=np.max(abs(a[56:62] - c[8:14])),
                dq_copy=np.max(abs(a[62:68] - c[14:20])),
            )
        )
    csvout(out / (x.key + "_matched.csv"), applied)
    rec = []
    for stage, left, right in [
        ("all", x.first, s[s[:, 3] == 5][-1, 1]),
        ("old", x.times["B_hold"], x.times["E_cancel"]),
    ]:
        rows = [z for z in applied if left <= z["wall"] < right]
        i = np.array([v["i"] for v in rows])
        c = x.c[i]
        expected = sum((x.c[:, 1] >= left) & (x.c[:, 1] < right))
        ids = np.array([v["bridge"] for v in rows])
        rec.append(
            dict(
                run=x.key,
                phase=stage,
                possible=int(expected),
                matched=len(rows),
                cycles=len(set(i)),
                policy_window="UNKNOWN in v1 bridge",
                pub=len(b),
                rx=len(arm),
                swaps=len(sw),
                eval_policies=len(set(b[:, 6])),
                unique=len(set(ids)),
                reuse=len(ids) - len(set(ids)),
                back=int(sum(np.diff(ids) < 0)),
                skipped=int(sum(np.maximum(0, np.diff(ids) - 1))),
                gap_ms=1000 * np.diff(c[:, 1]).max(),
                **{
                    k: max(v[k] for v in rows)
                    for k in ("latency_ms", "skew_ms", "q_copy", "dq_copy")
                },
                sat=int(
                    np.sum(np.any(abs(c[:, 32:38]) >= x.m.actuator_ctrlrange[12:18, 1], axis=1))
                ),
                contacts=int((c[:, 7] > 0).sum()),
                pad=int((x.h[i, 11] != 0).sum()),
            )
        )
    return rec


def audit(x, out, groups):
    b = x.b
    need(x.first > x.start and b[0, 1] > x.start, "handoff")
    p = x.p
    bs = x.times["B_hold"]
    target = x.target[:3]
    t = x.wall
    home = np.searchsorted(t, x.start) - 1
    sw = table(x.folder, "update")
    marks = {
        "last_home": t[home],
        "mode_WBC": x.start,
        "first_swap_used": sw[sw[:, 4] == b[0, 6]][0, 1],
        "first_bridge": b[0, 1],
        "first_apply": x.first,
        "B_hold": bs,
        "last_s": x.end - 1,
        "B_end": x.end,
        "request_HOLD": next(t for t, k, v in x.events if k == "key" and v == "2"),
    }
    for tm, k, _v in x.events:
        if k == "hand_sent":
            marks.setdefault("hand_first", tm)
    obs = np.array([(tm, v[0]) for tm, k, v in x.events if k == "obs"])
    for tag, u in list(marks.items()):
        if tag in ("mode_WBC", "first_bridge"):
            marks.update({tag + "_" + str(ms): u + ms / 1000 for ms in CFG["snapshots_ms"][1:]})
    for name, u in sorted(marks.items(), key=lambda z: z[1]):
        i = x.near(u)
        j = np.argmin(abs(obs[:, 0] - u))
        groups["events"].append(
            dict(
                run=x.key,
                event=name,
                wall=u,
                from_switch=u - x.start,
                sim=x.v[i],
                sim_skew_ms=1000 * (t[i] - u),
                obs=obs[j, 1] if abs(obs[j, 0] - u) < 0.006 else None,
                obs_receive_skew_ms=1000 * (obs[j, 0] - u),
                idx=int(i),
                x=p[i, 0],
                y=p[i, 1],
                z=p[i, 2],
                abs_mm=np.linalg.norm(p[i] - target) * 1000,
                foot_bits=int(x.h[i, 10]),
                hand=int(x.h[i, 4]),
            )
        )
    for tag, u, v in [
        ("switch", x.start, x.start + 0.5),
        ("bridge", b[0, 1], b[0, 1] + 0.5),
        ("B", bs, x.end),
        ("last_s", x.end - 1, x.end),
    ]:
        idx = (t >= u) & (t < v)
        stat = window(p, target, t, u, v)
        if tag == "B":
            original = read(x.folder / "metrics.json")["v1"]["B_hold"]
            need(abs(stat["drift"] - original["tcp_drift_mm"]) < 1e-6, "B drift")
        groups["windows"].append(
            dict(
                run=x.key,
                window=tag,
                **stat,
                angle_deg=deg(x.tcp[idx, 3:], x.target[3:]).max(),
                support=int((x.h[idx, 10] == 15).sum()),
                max_gap=1000 * np.diff(t[idx]).max(),
                gap_mm=x.h[idx, 7].mean() * 1000,
            )
        )
        c = x.c[idx]
        for j in range(6):
            groups["joints"].append(
                dict(
                    run=x.key,
                    window=tag,
                    j=j + 1,
                    **{
                        k: np.max(abs(c[:, col + j]))
                        for k, col in dict(
                            q_ref=8,
                            dq_ref=14,
                            q=20,
                            dq=26,
                            ctrl=32,
                            force=38,
                            bias=44,
                            tau_ff=68,
                            constraint=62,
                        ).items()
                    },
                    err=max(abs(c[:, 8 + j] - c[:, 20 + j])),
                    dq_err=max(abs(c[:, 14 + j] - c[:, 26 + j])),
                )
            )
    j = [x.near(b[0, 1] + dt) for dt in (0, 0.5)]
    actual, bound = bounds(p[j], target)
    groups["displacement"].append(
        dict(
            run=x.key,
            actual=actual,
            lower_bound=bound,
            i0=int(j[0]),
            i1=int(j[1]),
            dt=t[j[1]] - t[j[0]],
            B_from_bridge=bs - b[0, 1],
            MRT_delay=b[0, 1] - x.start,
            apply_delay=x.first - x.start,
            arms=abs(x.c[home, 8:14] - x.c[home, 20:26]).max(),
            r=x.target.tolist(),
            prehand=bool(not x.h[: j[1] + 1, 4].any()),
        )
    )
    groups["transport"].extend(trace(x, out))
    groups["paths"].extend(path(x))
    np.savez_compressed(
        out / (x.key + ".npz"),
        wall=t,
        sim=x.v,
        p=p,
        r=target,
        sw=x.start,
        b=bs,
        end=x.end,
        bridge=b[0, 1],
        support=x.h[:, 10],
    )


def historical():
    model = NativeModel(WS / SCENE)
    for row in csv.DictReader(Path("reports/E003_R3.csv").open()):
        if row["variant"] != "fixed" or not row["hashes"]:
            continue
        (d,) = Path("../rua-loco-mani/outputs/E003-R3/runs").glob("*" + row["id"])
        need(sha(d / "hashes.json") == row["hashes"], "R3")
        for name, h in read(d / "hashes.json").items():
            need(sha(d / name) == h, name)
        a = table(d, "bridge")
        s = np.fromfile(d / "sim.bin", dtype="<f8").reshape(-1, 32)
        y = [model.read(s[abs(s[:, 0] - a[0, 1] - dt).argmin(), 7:])["tcp"][:3] for dt in (0, 0.5)]
        need(np.all(a[:, 76:83] == a[0, 76:83]), "legacy target")
        actual, bound = bounds(np.array(y), a[0, 76:79])
        yield dict(run=d.name, actual=actual, lower_bound=bound)


if __name__ == "__main__":
    out = run_dir(ROOT, "offline")
    print(out, flush=True)
    write_json(out / "registration.json", revision())
    groups = defaultdict(list)
    for doc in OLD:
        audit(Trace(BASE, doc), out, groups)
    for label, data in groups.items():
        csvout(out / (label + ".csv"), data)
    csvout(out / "legacy.csv", list(historical()))
