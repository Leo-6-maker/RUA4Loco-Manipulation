"""Score world trajectories, fixed initial target, each fresh reset and each installed target separately."""

import csv
import os
import sys
from pathlib import Path

import numpy as np
from forecast import scene
from paired import encode, load, norm, obj
from physical import eq, replay
from settle import facts

o = Path(os.environ["O"])


def markers(d):
    return [
        (v["event"], int(v["step"]), int(v["cycle"]))
        for v in csv.DictReader((d / "markers.csv").read_text().splitlines())
    ]


def error(y):
    r = norm(y)
    assert len(y) > 0 and np.isfinite(r).all()
    return dict(
        min=r.min(),
        max=r.max(),
        rms=np.sqrt(np.mean(r * r)),
        last=r[-1],
        under=int((r <= 10).sum()),
        n=len(y),
        vector=y[-1],
    )


def follow(a, k, g, dz, vector=None):
    # Replica t=0 is application. For ROS use physical request step, then batch sensitivity to solver latency. Exact 50 ms waypoint interpolation.
    h = np.arange(1751)
    p = a[k + h, 91:94] * 1000
    u = np.linspace(0, 1, 51)
    ref = np.tile(g, (len(h), 1))
    v = np.array([0.0, 0.0, dz]) if vector is None else vector
    ref += np.outer(np.interp(h, u * 1250, u**3 * (10 - 15 * u + 6 * u * u)), v)
    err = error(p - ref)
    return dict(
        step=k,
        dz=dz,
        start=p[0],
        delta=p[-1] - p[0],
        tail=np.mean(p[-501:] - p[0], axis=0),
        absolute=err,
        relative=error((p - p[0]) - (ref - g)),
        track=bool(err["rms"] <= 10 and err["max"] <= 20),
    )


def audit(d, m, save=False):
    a, b = load(d)
    marks = markers(d)
    assert (
        marks[-1] == ("simulation_end", len(a), len(b))
        and np.isfinite(a).all()
        and np.isfinite(b).all()
    )
    eq(a[:, 0], np.arange(len(a)))
    eq(b[:, 0], b[:, 1] * 5 // 2)
    init = [k for n, k, _ in marks if n == "reset_OCS2"]
    holds = [k for n, k, _ in marks if n == "HOLD"]
    live = a[a[:, 2] >= 2]
    assert np.all(live[:, 4:6] == [15, 0]) and np.all((live[:, 105] > 0.15) & (live[:, 105] < 0.50))
    e = b[b[:, 0] >= init[0]]
    r = a[e[:, 0].astype(int)]
    pd = (e[:, 5:11] - r[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (e[:, 11:17] - r[:, 85:91]) * [
        3,
        15,
        15,
        2,
        2,
        2,
    ]
    eq(pd, r[:, 71:77])
    eq(pd, r[:, 118:124])
    tip = a[:, 91:94] * 1e3
    mode = d.parent.name
    name = d.name
    if mode in ("loop", "line"):
        events = obj(d / "events.json")
        assert events[-3][1] == "complete" and obj(d / "requests.json") == []
        policies = obj(d / "policies.json")
        cmds = np.array(obj(d / "commands.json"))
        valid = e[:, 17] > 0
        eq(cmds[e[valid, 17].astype(int) - 1, 4:], e[valid, 5:17])
        assert np.all(cmds[e[valid, 17].astype(int) - 1, 2] == 2)
        samples = np.array(obj(d / "samples.json"))
        assert np.all(np.diff(samples[:, 2] + 1500 * samples[:, 1]) == 1)
        applied = np.flatnonzero(valid)
        assert len(applied) > 0 and max(e[valid, 3]) * 1e-6 < 100
        ack = dose = 0
    else:
        conf = obj(d / "scenario.json")
        policies = None
        targets = np.loadtxt(d / "targets.csv", skiprows=1, delimiter=",", ndmin=2)
        installs = [
            np.fromstring(v, sep=",") for v in (d / "installed.csv").read_text().splitlines()
        ]
        raw = np.fromfile(d / "plans.bin", dtype="<f8").reshape(-1, 73)
        cmd = e[r[:, 2] == 2]
        u = cmd
        ix = np.arange(len(cmd))
        if conf["paced"]:
            arrival = np.loadtxt(d / "arrival.csv", skiprows=1, delimiter=",", ndmin=2)
            ix = np.searchsorted(raw[:, 0], arrival[:, 1])
            eq(raw[ix, 0], arrival[:, 1])
            offsets = np.cumsum(arrival[:, 0] == 0) - 1
            starts = np.array([v for n, k, v in marks if n == "reset_OCS2"])
            u = b[starts[offsets] + arrival[:, 4].astype(int)]
            ack = int(np.count_nonzero(arrival[:, 6]))
            dose = len(arrival)
        else:
            ack = dose = len(raw)
        eq(u[:, 5:11], raw[ix, 31:37].astype("f"))
        eq(u[:, 11:17], (0.4 * raw[ix, 67:73]).astype("f"))
        assert np.all(cmd[:, 26] > cmd[:, 23]) and len(raw) >= len(ix)
    result = dict(group=mode, name=name, frames=len(a), epochs=[], moves=[], mapped=dose, ack=ack)
    for i, (start, h, stop) in enumerate(zip(init, holds, init[1:] + [len(a)], strict=True)):
        k = start + 500
        act = b[(b[:, 0] >= start) & (b[:, 0] < h)]
        brake = b[(b[:, 0] >= h) & (b[:, 0] < stop)]
        assert (
            np.all(brake[:, 5:11] == brake[0, 5:11])
            and not np.any(brake[:, 11:17])
            and not np.ptp(brake[:, 2])
        )
        np.testing.assert_allclose(brake[0, 5:11], a[h, 79:85], atol=1e-7)
        p = tip[k : k + 2000]
        height = a[k : k + 2000, 105] * 1000
        assert len(p) == 2000 and np.ptp(height) < 30 and norm(p - p[0]).max() < 30
        tail = a[h + 5 : stop : 5]
        fresh = facts(
            tail[:, 1],
            tail[:, 91:94] * 1000,
            np.c_[tail[:, 79:85], norm(tail[:, 85:91]), norm(tail[:, 33:36]), norm(tail[:, 36:39])],
        )
        if stop < len(a):
            assert fresh["measured"]
        rec = dict(
            entry=start,
            hold=h,
            b=k,
            drift=norm(p - p[0]).max(),
            height=np.ptp(height),
            Cplus=fresh,
            sweep=norm(tip[h:stop] - tip[h]).max(),
            rest=tip[stop - 1] - tip[h],
        )
        if policies is None:
            reset = act[0, 27:34]
            assert np.any(np.all(targets[:, 1:] == reset, axis=1))
            eq(reset[:3] * 1000, tip[start])
            keep = act[(act[:, 0] >= k) & (act[:, 0] < k + 2000)]
            ref = keep[0, 27:34]
            assert np.all(keep[:, 27:34] == ref) and np.all(keep[:, 24] == 1)
            changed = [v for v in installs if a[start, 1] <= v[0] < a[k, 1]]
            if changed:
                t = changed[0]
                eq(t[1:8], ref)
                offered = next(k0 for n, k0, _ in marks if n == "static" and start <= k0 < h)
                used = int(act[act[:, 25] == t[0]][0, 0])
                at = np.searchsorted(a[:, 1], t[0])
                rec.update(
                    width=len(t) - 1,
                    at=at,
                    used=used,
                    offer=offered,
                    delay_ms=(used - offered) * 2,
                    geometry=[
                        [norm(tip[j] - r0[:3] * 1e3) for r0 in (reset, ref)]
                        for j in [offered, at, used]
                    ],
                )
            else:
                eq(ref, reset)
        else:
            stream = [v for v in policies if v[1] == i and v[2] == 2]
            reset = np.array(stream[0][-1])
            tick = samples[samples[:, 1] == i]
            tf = tick[tick[:, 2] == 200, 4][0]
            te = tick[tick[:, 2] == 1000, 4][0]
            seq = [v for v in stream if tf <= v[0] < te]
            ref = np.array(seq[0][-1])
            assert all(np.array_equal(v[-1], ref) for v in seq)
            sub = [v for v in events if v[1] == "submit" and v[2] == i]
            if sub:
                st = sub[0]
                first = next(v for v in stream if v[0] > st[0] and v[-1] == ref.tolist())
                assert not np.array_equal(ref, reset)
                at = int(tick[tick[:, 2] == st[3], 2][0])
                assert max(norm(ref[:3] - st[6]), norm(reset[:3] - st[6])) <= 0.01
                rec.update(
                    width=len(ref),
                    offer=start + at * 5 // 2,
                    delay_ms=(first[0] - st[0]) * 1000,
                    policy_time=first[0],
                    renew=len(set(v[4] for v in stream if v[-1] == ref.tolist())),
                    ee_offset=norm(ref[:3] - st[5][:3]) * 1000,
                    changed=len([v for v in stream if v[-1] == ref.tolist()]),
                    after=len(cmds[(cmds[:, 0] > first[0]) & (cmds[:, 0] < te)]),
                )
            else:
                eq(ref, reset)
            rec.update(
                policy_count=len(seq),
                applied_count=int((act[:, 17] > 0).sum()),
                max_age_ms=max(act[:, 3]) * 1e-6,
            )
        if not i:
            origin = reset[:3] * 1e3
        g = ref[:3] * 1e3
        rec.update(
            origin=origin,
            reset=reset[:3] * 1e3,
            target=g,
            original=error(p - origin),
            natural=error(p - reset[:3] * 1000),
            installed=error(p - g),
        )
        result["epochs"].append(rec)
        for n, j, v in marks:
            if n == "applied" and start <= j < h:
                assert b[v, 24] == 51 and rec["installed"]["max"] <= 10
                dz = b[v, 29] * 1000 - g[2]
                points = targets[
                    (targets[:, 0] >= b[v, 25]) & (targets[:, 0] <= b[v, 25] + 2.50001)
                ]
                assert len(points) == 51
                np.testing.assert_allclose(points[0, 1:4] * 1e3, g, atol=1e-9, rtol=0)
                offer = max(x for t, x, _ in marks if t in ("offer", "resume") and x <= j)
                mx = max(norm(points[:, 1:4] * 1000 - tip[offer]))
                assert mx <= 10.000001
                result["moves"].append(
                    dict(
                        **follow(a, j, g, dz),
                        offer=offer,
                        max_window=mx,
                        at_apply=max(norm(points[:, 1:4] * 1000 - tip[j])),
                    )
                )
                g = points[-1, 1:4] * 1e3
    if mode == "line":
        paths = obj(d / "paths.json")
        windows = obj(d / "windows.json")
        second = result["epochs"][1]
        origin = second["origin"]
        entry = second["entry"]
        act = a[entry : second["hold"]]
        initial = entry + 2500
        result["admissions"] = [v[2:] for v in events if v[1] == "admission"]
        result["retire"] = [v[2:] for v in events if v[1] == "retire"]
        result["clear_65ms"] = all(not any(v[1:]) for v in result["retire"])
        result["first_gap"] = norm(tip[initial] - origin)
        result["end_gap"] = error(tip[second["hold"] - 500 : second["hold"]] - origin)
        result["closest"] = min(norm(tip[initial : second["hold"]] - origin))
        result["net"] = tip[second["hold"] - 1] - tip[initial]
        result["last_target"] = second["target"]
        for j, (stamp, n, dz, start_pose, doc, final) in enumerate(paths):
            assert n == 1000 + 760 * j and all(obj(d / "evidence.json"))
            assert second["installed"]["max"] <= 10
            i = entry + n * 5 // 2
            last = paths[j + 1][0] if j + 1 < len(paths) else 1e10
            use = [v for v in windows if stamp <= v[0] < last]
            assert use
            poses = np.array([pt["position"] for pt in doc["ee"]["waypoints"]]) * 1000
            g = np.array(start_pose[:3]) * 1000
            eq(g, result["last_target"])
            np.testing.assert_allclose(poses[0], g, atol=1e-8, rtol=0)
            vec = np.array(final[:3]) * 1e3 - g
            assert norm(vec) <= 10.000001 and max(norm(poses - tip[i])) <= 10.000001
            np.testing.assert_allclose(use[-1][2][-1], final, atol=1e-6, rtol=0)
            response = int(tick[np.searchsorted(tick[:, 4], use[0][0]), 2])
            observed = entry + response * 5 // 2
            assert observed >= i and observed + 1750 < second["hold"]
            matrix = np.vstack([t[2] for t in use])
            assert matrix.shape[1] == 14 and np.all(np.isfinite(matrix))
            result["moves"].append(
                dict(
                    **follow(a, i, g, dz, vec),
                    vector=vec,
                    old=g,
                    endpoint=g + vec,
                    window_count=len(use),
                    points=len(matrix),
                    delay_ms=(use[0][0] - stamp) * 1e3,
                    solver_step=observed,
                    solver_aligned=follow(a, observed, g, dz, vec),
                    first_jump=norm(matrix[1, :3] - matrix[0, :3]) * 1e3,
                    max_window=max(norm(poses - tip[i])),
                    received_max=max(norm(matrix[:, :3] * 1000 - tip[i])),
                    end_gap=error(tip[i + 1250 : i + 1751] - origin),
                )
            )
            result["last_target"] = np.array(final[:3]) * 1e3
    if save:
        replay(m, a)
        (o / "verified" / f"{mode}-{name}.json").write_text(encode(result))
    return result


if __name__ == "__main__":
    m = scene()
    (o / "verified").mkdir(exist_ok=True)
    for group in sys.argv[1:]:
        for d in sorted((o / group).glob("*")):
            if (
                (d / "markers.csv").exists()
                and "simulation_end" in (d / "markers.csv").read_text()
                and not (o / "verified" / f"{group}-{d.name}.json").exists()
            ):
                print(d.name, flush=True)
                audit(d, m, True)
