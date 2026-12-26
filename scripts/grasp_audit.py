"""R4 joined timing, planner and raw-physics audit. No launch or publisher."""

import numpy as np
from check_e005 import need, read, sha
from grasp_screen import ROOT, envelope, fresh
from handoff_archive import DISPLAY, pack
from handoff_data import Trace, csvout, deg
from handoff_layers import accuracy, quaternion, stream
from handoff_t0 import trace
from home_score import inspect
from home_summary import rows
from reach_audit import endpoints, fk, pairs, preflight
from reach_backend import WS, installed
from reach_nodes import margins
from run_grasp import R2, SLOT, controls

from rua.evaluation.record import run_dir, write_json
from rua.studio.native import SCENE, NativeModel


def error(key, a, b):
    d = (a[:3] - b[:3]) * 1000
    return {
        key + "_mm": np.linalg.norm(d),
        key + "_deg": deg(a[3:], b[3:]),
        **{key + "_" + c: v for c, v in zip("xyz", d, strict=True)},
    }


def join(x, p, out):
    sel = stream(x, "selected", 256)
    st = stream(x, "steps", 184)
    info = accuracy(x, sel, st)[0]
    trace(x, out)
    file = x.key + "_matched.csv"
    need(sha(out / file) == sha(p / file) and info["out_of_window"] == 0, "chain")
    used = {}
    for row in rows(out / file):
        used.setdefault(int(row["bridge"]), int(row["i"]))
    calc = fk(x.m)
    series = []
    for i, (a, y, row) in enumerate(zip(x.b, sel, rows(p / "policy.csv"), strict=True), 1):
        need(a[4] == float(row["controller"]) == y[3] and float(row["source"]) == y[5], "clocks")
        step = st[int(row["step"]) - 1]
        n = calc(y[32:44])
        m = np.r_[step[163:166], quaternion(step[166:175])]
        r = x.target
        ahead = calc(a[32:44])
        ok = bool(int(row["covered"])) and y[6] <= a[4] <= a[7] <= y[7] and 0 <= a[4] - y[5] <= 0.25
        need(abs((m[2] - r[2]) * 1000 - float(row["measured_z"])) < 1e-5, "measured")
        k = used.get(i)
        j = None if k is None else np.searchsorted(st[:, 1], x.c[k, 1])
        applied = (
            j is not None
            and j < len(st)
            and (k + 1 == len(x.c) or st[j, 1] < x.c[k + 1, 1])
            and np.allclose(st[j, 69:75], x.c[k, 32:38], atol=1e-7, rtol=0)
        )
        series.append(
            dict(
                run=x.key[-8:],
                seq=i,
                ms=row["ms"],
                obs=a[4],
                source=y[5],
                age_ms=1000 * (a[4] - y[5]),
                skew_ms=row["skew_ms"],
                coverage=ok,
                step=int(row["step"]),
                sim=step[2],
                rx=row["rx"],
                active=row["active"],
                select_wall=row["select_wall"],
                bridge_wall=a[1],
                use_wall=None if k is None else x.c[k, 1],
                integrated_sim=st[j, 78] if applied else None,
                ahead_z=1000 * (ahead[2] - r[2]),
                **error("MD", m, r),
                **error("MR", m, r),
                **error("NR", n, r),
                **error("MN", m, n),
            )
        )
    csvout(out / (x.key + "_aligned.csv"), series)
    return series, info, len(used)


def window(x, key, t0, t1):
    mask = (x.wall >= t0) & (x.wall < t1)
    arm = x.h[mask, 35:41]
    pos = x.p[mask]
    dist = np.linalg.norm(pos - x.target[:3], axis=1) * 1000
    rot = deg(x.tcp[mask, 3:], x.target[3:])
    imu = x.imu[mask, 2]
    return dict(
        run=x.key[-8:],
        window=key,
        s=t1 - t0,
        n=len(arm),
        min_z=min(imu),
        max_z=max(imu),
        span_mm=np.ptp(imu) * 1000,
        support=np.mean(x.h[mask, 10] == 15),
        drift=1000 * max(np.linalg.norm(pos - pos[0], axis=1)),
        body=1000 * max(np.linalg.norm(x.body[mask, :3] - x.body[mask, :3][0], axis=1)),
        pitch_roll_yaw_deg=max(deg(x.body[mask, 3:], x.body[mask, 3:][0])),
        j3_min=min(arm[:, 2]),
        j3_max=max(arm[:, 2]),
        j4_min=min(arm[:, 3]),
        j4_max=max(arm[:, 3]),
        margin=min(margins(np.r_[np.zeros(6), q], np.zeros(12))["arm_margin"] for q in arm),
        rms=np.sqrt(np.mean(dist**2)),
        peak=max(dist),
        angle_mean=np.mean(rot),
        angle_max=max(rot),
    )


def audit(out):
    model = NativeModel(WS / SCENE)
    ee = installed()
    arc = run_dir(DISPLAY, "archive")
    print(arc, flush=True)
    events, index, group, summary, windows, paths, points = [], {}, [], [], [], [], []
    for base, p in [(R2, p) for p, _ in controls()] + [(ROOT, SLOT)]:
        x = Trace(base, read(p / "record.json"))
        short = x.key[-8:]
        print(short, flush=True)
        inspect(x, "A")
        metric = read(x.folder / "metrics.json")
        hold = metric["v1"]["B_hold"]
        need(
            hold["qualified"]
            and hold["wall_s"] >= 4
            and not metric["v1"]["interventions"]
            and metric["startup"] == list("01352")
            and metric["exits"] == [0, 0]
            and metric["chain"]["class"] == "PASS"
            and not metric["chain"]["late_apply"],
            "qualification",
        )
        if base == R2:
            group.append(endpoints(x, metric))
        rows0, info, used = join(x, p, out)
        when, pre = preflight(x, ee, out)
        pre["precheck_deg"] = pre.pop("angle")
        m = np.array(next(v["actual"] for t, k, v in x.events if k == "precheck"))
        for sign in (1, -1):
            for cont in (False, True):
                paths.append(
                    dict(
                        run=short,
                        scope="C" if sign == 1 else "reverse hypothetical",
                        continuous=cont,
                        **envelope(ee, m, x.target, sign, continuous=cont),
                    )
                )
        for key, a, b in [
            ("before", x.start - 0.5, x.start),
            ("entry", x.start, x.start + 0.5),
            ("B", x.times["B_hold"], x.end),
            ("steady", x.end - 1, x.end),
        ]:
            w = window(x, key, a, b)
            if key == "B":
                need(
                    w["span_mm"] <= 30
                    and 0.15 < w["min_z"] <= w["max_z"] < 0.5
                    and w["drift"] <= 30
                    and w["support"] == 1,
                    "B",
                )
            windows.append(w)

        marks = read(p / "events.json")
        end = np.searchsorted(x.b[:, 1], x.end - 0.5)
        peak = int(np.argmax(np.diff([v["ahead_z"] for v in rows0 if float(v["ms"]) <= 250]))) + 1
        marks.update(
            {
                "前视上移峰值（预测）": x.b[peak, 1],
                "首点越界（离线预检）": when,
                "稳定快照": x.b[end, 1],
            }
        )
        for k, ix in [("early", peak), ("stable", end)]:
            item = rows0[ix]
            need(item["coverage"], "coverage")
            points.append(dict(label=k, **item))
        z = read(p / "result.json")
        factor = 1 if base == R2 else 2
        summary.append(
            dict(
                factor=factor,
                **z,
                **pre,
                applied_bridges=used,
                verified_integrations=sum(v["integrated_sim"] is not None for v in rows0),
                covered=sum(v["coverage"] for v in rows0),
                selected=len(rows0),
                updates=info["updates"],
                median_age=np.median([v["age_ms"] for v in rows0]),
                policy_p95_us=info["policy_us"][1],
                policy_p99_us=info["policy_us"][2],
                status="PASS H0 / BLOCKED C",
            )
        )
        index[x.key] = pack(
            x,
            arc,
            model,
            events,
            extra=marks,
            label=f"R4 · {factor}× · " + ("原版 A" if factor == 1 else "空载预试"),
        )
    for key, data in [
        ("runs", summary),
        ("windows", windows),
        ("points", points),
        ("paths", paths),
        ("pairs", list(pairs(group))),
    ]:
        csvout(out / (key + ".csv"), data)
    write_json(arc / "index.json", index)
    csvout(arc / "replay.csv", events)
    write_json(out / "archive.json", dict(id=arc.name, index=sha(arc / "index.json")))
    print(sha(arc / "index.json"), [v["count"] for v in index.values()])


if __name__ == "__main__":
    audit(fresh("audit"))
