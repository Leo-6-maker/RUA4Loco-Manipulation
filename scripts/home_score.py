"""Predeclared control and physical endpoint checks for SYS0-R2."""

import numpy as np
from check_e005 import need
from handoff_data import Trace, csvout, deg, read
from handoff_layers import accuracy, decompose, stream
from handoff_t0 import path, trace
from home_history import ROOT, edges

from rua.evaluation.handoff import window
from rua.evaluation.record import write_json


def inspect(x, arm):
    i, j = edges(x)
    c = x.c
    n = len(c)
    assert np.all(c[:, 74] == (arm == "B")) and np.all(c[:, 84] == 1)
    assert c[i - 1, 76] == c[i - 1, 82] == 1 and x.h[i - 1, 10] == 15
    np.testing.assert_array_equal(c[:, 75], (np.arange(n) >= i) & (np.arange(n) < j))
    assert np.all(c[i : j + 1, 77] == 1) and c[j, 78] == 1
    assert np.all(c[i:j, 79] == i) and np.all(c[i:j, 80] == c[i - 1, 80] + 1)
    assert np.all(c[i : j + 1, 81] == c[i - 1, 81]) and not x.h[:, 4].any()
    assert np.all(c[i:j, 14:20] == 0) and np.all(c[i:j, 68:74] == 0)
    assert np.all(c[i:j, 50:62] == c[i - 1, 50:62])
    home = np.tile(c[i - 1, 8:14], (j - i, 1))
    expected = home if arm == "B" else x.h[i:j, 121:127].astype("f4")
    np.testing.assert_array_equal(c[i:j, 8:14], expected)
    a = x.a
    rx = a[(a[:, 3] == 8) & (a[:, 1] >= x.start)]
    begin = a[(a[:, 3] == 18) & (a[:, 1] >= x.start)]
    use = a[(a[:, 3] == 9) & (a[:, 4] == 1)][0]
    got = rx[rx[:, 4] == use[5]][0]
    assert begin[0, 1] <= rx[0, 1] <= got[1] <= use[1] <= c[j, 1]
    assert not np.any((a[:, 3] == 9) & (a[:, 1] >= rx[0, 1]) & (a[:, 1] < use[1]))
    np.testing.assert_array_equal(got[8:14], c[j, 8:14])
    assert not np.any(c[j:, 75])
    demand = (
        c[:, 68:74]
        + c[:, 50:56] * (c[:, 8:14] - x.h[:, 121:127])
        + c[:, 56:62] * (c[:, 14:20] - x.h[:, 139:145])
    )
    np.testing.assert_allclose(demand[i - 1 : j + 1], c[i - 1 : j + 1, 32:38], atol=1e-5, rtol=0)
    return i, j, begin[0, 1], rx[0, 1], got[1]


def score(doc, out, arm):
    x = Trace(ROOT, doc)
    i, j, arrive, rx, used = inspect(x, arm)
    s = stream(x, "steps", 184)
    f = stream(x, "foot", 32)
    sel = stream(x, "selected", 256)
    np.testing.assert_array_equal(s[:, :3], f[:, :3])
    info, ee, recv, swaps = accuracy(x, sel, s)
    write_json(out / "checks.json", info)
    c = x.c
    t = s[:, 2]
    idx = np.searchsorted(t, x.v - 1e-9)
    t0, t1 = idx[i], idx[j]
    for k in [i - 1, i, j]:
        assert abs(t[idx[k]] - x.v[k]) < 1e-9
        np.testing.assert_allclose(s[idx[k], 4:31], x.h[k, 16:43], atol=1e-10, rtol=0)
    np.testing.assert_array_equal(s[t1, 69:75], c[j, 32:38])
    assert s[t1, 1] > c[j, 1] and s[t1, 1] < c[j + 1, 1]
    assert t1 >= t0 and (j == i or t1 > t0)
    if j > i:
        np.testing.assert_array_equal(s[t0, 69:75], c[i, 32:38])
    assert not any(k == "send" for _, k, _ in x.events)
    metric = read(x.folder / "metrics.json")
    b = metric["v1"]["B_hold"]
    assert b["qualified"] and not metric["v1"]["interventions"]
    s0 = x.times["B_hold"]
    stat = window(x.p, x.target[:3], x.wall, s0, x.end)
    assert abs(stat["drift"] - b["tcp_drift_mm"]) < 1e-6
    cs = window(x.p, x.target[:3], x.wall, x.end - 1, x.end)
    mask = (x.wall >= x.end - 1) & (x.wall < x.end)
    p = s[:, 163:166] * 1000
    anchor = x.p[i - 1] * 1000
    bottom = t0 + int(np.argmin(p[t0 : t1 + 1, 2]))
    turn = np.flatnonzero((np.arange(len(t)) >= t0) & (f[:, 3] != 15) & (t < t[t0] + 1))
    events = {
        "HOME 末周期": c[i - 1, 1],
        "t0 切入 WBC": x.start,
        "首次接收": arrive,
        "首次校验入缓存": rx,
        "实际采用包入缓存": used,
        "t1 首次采用": x.first,
        "空档最低点": s[bottom, 1],
        "接管 +500 ms": s[t0 + 250, 1],
        "B_hold": s0,
        "B 末秒": x.end - 1,
        "退出 HOLD": x.times["E_cancel"],
    }
    if len(turn):
        events["首次接触变化"] = s[turn[0], 1]
    write_json(out / "events.json", events)
    rows = []
    for k in range(i - 1, np.searchsorted(c[:, 1], x.times["E_cancel"])):
        h = c[k]
        step_idx = idx[k]
        stepped = step_idx < idx[k + 1]
        rows.append(
            dict(
                cycle=k + 1,
                wall=h[1],
                sim=h[4],
                source="home"
                if k < i
                else ("candidate" if arm == "B" else "encoder")
                if k < j
                else "wbc",
                saved=h[79],
                mode=h[80],
                generation=h[81],
                q=h[8:14].tolist(),
                dq=h[14:20].tolist(),
                tau=h[32:38].tolist(),
                jump_q=(h[8:14] - c[k - 1, 8:14]).tolist(),
                jump_v=(h[14:20] - c[k - 1, 14:20]).tolist(),
                jump_tau=(h[32:38] - c[k - 1, 32:38]).tolist(),
                j4=h[35],
                loss=abs(h[35] - c[i - 1, 35]),
                effort=s[step_idx, 132:138].tolist() if stepped else None,
                passive=f[step_idx, 8:14].tolist() if stepped else None,
                saturated=int(np.any(abs(h[32:38]) >= x.m.actuator_ctrlrange[12:18, 1])),
                steps=int(idx[k + 1] - step_idx),
            )
        )
    csvout(out / "cycles.csv", rows)
    write_json(
        out / "home.json",
        dict(
            tcp=x.tcp[i - 1].tolist(),
            imu=x.imu[i - 1].tolist(),
            body=x.body[i - 1].tolist(),
            arm=c[i - 1, 20:26].tolist(),
            arm_speed=c[i - 1, 26:32].tolist(),
            target=c[i - 1, 8:14].tolist(),
            j4=c[i - 1, 35],
            gap=x.h[i - 1, 7],
            support=x.h[i - 1, 10],
        ),
    )
    transport = trace(x, out)
    csvout(out / "transport.csv", transport)
    paths = path(x)
    csvout(out / "paths.csv", paths)
    policies = decompose(x, sel, s, ee, recv, swaps, out)
    same = [u for u in policies if u["covered"] and x.end - 1 <= u["observed_wall"] < x.end]
    need(len(same) > 0, "no steady state")
    nominal = np.mean([u["nom_z"] for u in same])
    actual = np.mean([u["measured_z"] for u in same])
    result = dict(
        run=x.key,
        arm=arm,
        cycles=j - i,
        gap_ms=1000 * (t[t1] - t[t0]),
        wall_gap_ms=1000 * (x.first - x.start),
        arrived_ms=1000 * (arrive - x.start),
        accepted_ms=1000 * (rx - x.start),
        applied_ms=1000 * (c[j, 1] - x.start),
        home=c[i - 1, 35],
        first=c[i, 35],
        before=c[j - 1, 35],
        adopt=c[j, 35],
        loss=abs(c[i, 35] - c[i - 1, 35]),
        effort=s[t0, 135],
        adopt_jump=abs(c[j, 35] - c[j - 1, 35]),
        adopt_force=s[t1, 135],
        drop=max(0.0, anchor[2] - p[bottom, 2]),
        net=anchor[2] - p[t1, 2],
        b_drift=stat["drift"],
        rms=cs["rms"],
        x=cs["x"],
        y=cs["y"],
        z=cs["z"],
        angle=deg(x.tcp[mask, 3:], x.target[3:]).mean(),
        nominal_z=nominal,
        residual_z=actual - nominal,
        actual_z=actual,
        age_ms=info["max_age_ms"],
        sat=info["saturated"],
        coverage=sum(u["covered"] for u in policies),
        total=len(policies),
        cpu=b["cpu_cores"],
        rss=b["peak_rss_mib"],
        control=b["control_hz"],
        rl=b["rl_hz"],
        physics=b["physics_hz"],
        rtf=b["rtf"],
        first_jump=paths[0]["R_first_mm"],
        max_R=paths[0]["R_max_mm"],
        angle_jump=paths[0]["R_first_deg"],
        ack=metric["chain"]["ms"]["ack"],
    )
    physical(result, x, s, f, t0, t1, i, anchor, out)
    write_json(out / "result.json", result)
    return result


def physical(row, x, s, f, t0, t1, i, anchor, out):
    p = s[:, 163:166] * 1000
    dt = x.m.opt.timestep
    assert abs(dt - 0.002) < 1e-10
    for prefix, k, n in [("w100", t0, 50), ("w500", t0, 250), ("post", t1, 50)]:
        v = s[k : k + n + 1]
        a = p[k : k + n + 1]
        foot = f[k : k + n]
        o = anchor if k == t0 and prefix != "post" else p[k]
        bt = x.body[i - 1, :3] if prefix != "post" else v[0, 4:7]
        rot = x.body[i - 1, 3:] if prefix != "post" else v[0, [8, 9, 10, 7]]
        from handoff_layers import quaternion

        q0 = x.tcp[i - 1, 3:] if prefix != "post" else quaternion(v[0, 166:175])
        angles = np.array([quaternion(y[166:175]) for y in v])
        stats = dict(
            drop=max(0.0, o[2] - min(a[:, 2])),
            rise=max(0.0, max(a[:, 2]) - o[2]),
            drift=max(np.linalg.norm(a - o, axis=1)),
            speed=max(np.linalg.norm(np.diff(a, axis=0), axis=1)) / dt,
            angle=max(deg(angles, q0)),
            body=max(np.linalg.norm(v[:, 4:7] - bt, axis=1)) * 1000,
            body_deg=max(deg(v[:, [8, 9, 10, 7]], rot)),
            lost_ms=float(np.sum(foot[:, 3] != 15)) * 2,
            peak_N=foot[:, 4:8].max(),
            peak_J4=max(abs(v[:, 135])),
        )
        row.update({prefix + "_" + a: b for a, b in stats.items()})
    step_idx = t0 - 1
    u = max(t0 + 501, t1 + 51)
    csvout(
        out / "integration.csv",
        [
            dict(
                step=k + 1,
                wall=s[k, 1],
                sim=s[k, 2],
                ms=round(1000 * (s[k, 2] - s[t0, 2]), 6),
                x=p[k, 0] - anchor[0],
                y=p[k, 1] - anchor[1],
                z=p[k, 2] - anchor[2],
                mask=f[k, 3],
                FL=f[k, 4],
                FR=f[k, 5],
                RL=f[k, 6],
                RR=f[k, 7],
                J4_ctrl=s[k, 72],
                J4_force=s[k, 135],
                bias=s[k, 141],
                passive=f[k, 11],
                constraint=s[k, 147],
                net=s[k, 147] + f[k, 17],
                v4=s[k, 52],
                v4_after=s[k, 127],
            )
            for k in range(step_idx, u)
        ],
    )
