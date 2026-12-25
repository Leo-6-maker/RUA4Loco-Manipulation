"""Independently reconstruct ROS replica delivery, solver, arm drive and tool geometry."""

import sys

import numpy as np
from forecast import scene
from paired import encode, load, norm, obj
from physical import replay
from quant28 import error, follow, markers
from session29 import rotation
from settle import facts
from sweep29 import o, out, prior, scan

sys.path.insert(0, str(o / "plan/docs/plans"))
from score_r29_pose import summarize


def R(q):
    x, y, z, w = (q / norm(q)[:, None]).T
    return np.stack(
        (
            1 - 2 * (y * y + z * z),
            2 * (x * y - z * w),
            2 * (x * z + y * w),
            2 * (x * y + z * w),
            1 - 2 * (x * x + z * z),
            2 * (y * z - x * w),
            2 * (x * z - y * w),
            2 * (y * z + x * w),
            1 - 2 * (x * x + y * y),
        ),
        axis=1,
    ).reshape(-1, 3, 3)


def pose_metrics(g, ref, start, h):
    k = int(g[0, 0])
    ticks = np.c_[g[:, 1:4], g[:, 5:8], g[:, 4]]
    z = summarize(
        dict(
            schema="rua.r29.pose.v1",
            frame="world",
            unit="m",
            step_ns=2000000,
            reset_xyzw=ref,
            ticks=[[i, *r] for i, r in enumerate(ticks.tolist(), k)],
            active_end_step=h - 1,
            hold_request_step=h,
        )
    )
    r0 = R(np.array([ref[3:]]))[0]
    rs = R(ticks[:, 3:])
    j = h - k
    i = start - k
    a = np.degrees(np.arccos(np.clip(rs[:, :, 0] @ r0[:, 0], -1, 1)))
    pads = g[:, 8:14].reshape(-1, 2, 3)
    anchors = ref[:3] + (pads[0] - ticks[0, :3]) @ rs[0] @ r0.T
    err = norm(pads - anchors) * 1000
    p = g[:, 1:4] * 1000
    delta = p - np.asarray(ref[:3]) * 1000
    tail = slice(j - 501, j)
    v = norm(delta)
    seg = rs[i:j]
    th = np.degrees(np.arccos(np.clip(((seg[:-1] * seg[1:]).sum((1, 2)) - 1) / 2, -1, 1)))
    ok = (
        np.flatnonzero(
            np.convolve((v[i:j] > 10 + 1e-9).astype(int), np.ones(501, dtype=int), "valid") == 0
        )
        if j >= i + 501
        else []
    )
    tail0 = v[j - 500 : j]
    z.update(
        peak500=max(tail0),
        old_pass=bool(max(tail0) <= 10),
        first_second_s=(ok[0] + 500) * 0.002 if len(ok) else None,
        axis_peak=max(a[tail]),
        axis_pass=bool(max(a[tail]) <= 5 and z["tail_position_ok"]),
        anchors=anchors,
        pad_peak=err[tail].max(0),
        clearance_mm=min(g[:, 14]) * 1e3,
        position_path=sum(norm(np.diff(p[i:j], axis=0))),
        angle_path=sum(th),
        duration=(h - start) * 0.002,
        hold_min=p[j:].min(0),
        hold_max=p[j:].max(0),
        hold_vector=p[-1] - p[j],
        hold_1s=max(v[j : j + 501]),
        hold_pads=max(norm(pads[j:] - pads[j]).max(1)) * 1e3,
        last_vector=delta[j - 1],
        initial=delta[i],
        closest=min(v[i:j]),
    )
    return z


def run(m, d, name):
    scan(d, name)
    a, b = load(d)
    events = obj(d / "events.json")
    pol = obj(d / "policies.json")
    paths = obj(d / "paths.json") if (d / "paths.json").exists() else []
    stamps = markers(d)
    start = [k for n, k, _ in stamps if n == "reset_OCS2"]
    hold = [k for n, k, _ in stamps if n == "HOLD"]
    g = np.fromfile(out / (name + ".bin")).reshape(-1, 17)[:-1]
    np.testing.assert_allclose(g[:, 1:4], a[start[0] :, 91:94], atol=1e-10)
    np.testing.assert_array_equal(a[:, 0], np.arange(len(a)))
    f = a[a[:, 2] >= 2]
    assert np.all(f[:, 4:6] == [15, 0])
    b = b[(b[:, 0] >= start[0]) & (b[:, 0] < len(a))]
    valid = b[:, 17] > 0
    cmd = np.array(obj(d / "commands.json")).reshape(-1, 16)
    u = cmd[b[valid, 17].astype(int) - 1]
    np.testing.assert_array_equal(u[:, 4:], b[valid, 5:17])
    assert np.all(u[:, 2] == 2)
    r = a[b[:, 0].astype(int)]
    pd = (b[:, 5:11] - r[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (b[:, 11:17] - r[:, 85:91]) * [
        3,
        15,
        15,
        2,
        2,
        2,
    ]
    np.testing.assert_allclose(pd, r[:, 71:77], atol=1e-7)
    np.testing.assert_allclose(pd, r[:, 118:124], atol=1e-7)
    late = int(np.sum(valid & (r[:, 2] == 3)))
    assert not late
    replay(m, a)
    z = dict(
        name=name,
        n=len(a),
        drives=len(b),
        events=stamps,
        late=late,
        coverage=int(valid.sum()),
        distinct=len(np.unique(b[valid, 17])),
        end=events[-3][1],
        done=stamps[-1][0] == "simulation_end",
        cleanup=obj(d / "after.json"),
        stop=obj(d / "requests.json"),
        admissions=[x[2:] for x in events if x[1] == "admission"],
        agent=[
            x for x in events if x[1] in ("contract", "receipt", "choice", "after_hold", "withdraw")
        ],
        wait=[x[2:] for x in events if x[1] == "wait"],
        epochs=[],
        moves=[],
        paths=len(paths),
        mode_acks=[x[2:] for x in events if x[1] == "retire"],
        misses=[x[1:] for x in events if x[1] in ("not_fresh", "lag", "cancel_queued")],
    )
    if not pol:
        assert not valid.any() and not z["done"]
        z.update(reset=None, B_count=0)
        return z
    ref = pol[0][5][:7]
    tick = np.array(obj(d / "samples.json"))
    z["reset"] = ref
    z["reset_offset"] = 1e3 * norm(a[start[0], 91:94] - ref[:3])
    if not name.startswith("past-"):
        z["B_count"] = sum(obj(d / "evidence.json"))
    for ix, (k, h) in enumerate(zip(start, hold, strict=False)):
        j = k + 500
        t = tick[tick[:, 1] == ix]
        origin = next(v[5] for v in pol if v[1] == ix and v[2] == 2)
        stream = [
            v
            for v in pol
            if v[1] == ix and t[t[:, 2] == 200, 4][0] <= v[0] < t[t[:, 2] == 1000, 4][0]
        ]
        w = stream[0][-1]
        assert all(v[-1] == w for v in stream)
        end = start[ix + 1] if len(start) > ix + 1 else len(a)
        tail = a[h + 5 : end : 5]
        p = a[j : j + 2000, 91:94] * 1000
        rec = dict(
            reset=origin,
            ref=w,
            keys=len(set(x[4] for x in stream)),
            installed=error(p - np.array(w[:3]) * 1000),
            B=error(p - np.array(ref[:3]) * 1000),
            local=error(p - np.array(origin[:3]) * 1000),
            start=k,
            h=h,
            quiet=facts(
                tail[:, 1],
                tail[:, 91:94] * 1e3,
                np.c_[
                    tail[:, 79:85], norm(tail[:, 85:91]), norm(tail[:, 33:36]), norm(tail[:, 36:39])
                ],
            ),
            sweep=1000 * max(norm(a[h:end, 91:94] - a[h, 91:94])),
        )
        sub = [v for v in events if v[1] == "submit" and v[2] == ix]
        if sub:
            assert len(sub) == 1
            st = sub[0]
            use = next(v for v in pol if v[0] >= st[0] and v[5] == w)
            rec.update(
                offer=st[3],
                solver_ms=1000 * (use[0] - st[0]),
                ee_offset=norm(np.array(st[5][:3]) - w[:3]) * 1000,
            )
            if name.startswith("line-"):
                np.testing.assert_allclose(w, st[8], atol=1e-7)
                assert st[7] == use[4]
                coverage = [x for x in events if x[1] == "reference_family" and x[2] == ix]
                if coverage:
                    _, _, _, index, horizon, obs, first, num = coverage[0]
                    assert (
                        obs > horizon + 0.15
                        and pol[first][5] == w
                        and cmd[int(num) - 1, 0] > use[0] + 0.15
                    )
                    rec.update(
                        policy_index=first,
                        old_end=horizon,
                        obs=obs,
                        arm_packet=int(num),
                        drive=k + index * 5 // 2,
                        drive_after=int(
                            np.sum((b[:, 0] >= k + index * 5 // 2) & (b[:, 0] < k + 2500) & valid)
                        ),
                    )
        z["epochs"].append(rec)
    if z["done"]:
        e = start[-1]
        h = hold[-1]
        i = e + 2500
        z.update(pose_metrics(g, ref, i if not name.startswith("past") else e + 500, h))
        z["q"] = a[i, 79:85]
        z["first"] = i
        z["h"] = h
        z["wall"] = tick[-1, 4] - tick[0, 4]
        z["wall_active"] = (
            tick[(tick[:, 1] == 1) & (tick[:, 3] == 3), 4][0]
            - tick[(tick[:, 1] == 1) & (tick[:, 2] == 1000), 4][0]
        )
        z["path_mm"] = z["path_deg"] = 0.0
        if paths:
            windows = obj(d / "windows.json")
            flow = obj(d / "flow.json") if (d / "flow.json").exists() else []
            z.update(
                sent_windows=len(flow),
                last_window=flow[-1][2] if flow else None,
                last_solve=windows[-1][0] - paths[-1][0],
                remaining=events[-3][0] - windows[-1][0],
            )
            for j, (t0, n, amount, old, doc, goal) in enumerate(paths):
                k = e + n * 5 // 2
                w = [
                    s
                    for s in windows
                    if t0 <= s[0] < (paths[j + 1][0] if j + 1 < len(paths) else np.inf)
                ]
                assert w
                matrix = np.vstack([v[2] for v in w])
                assert matrix.shape[1] == 14
                np.testing.assert_allclose(matrix[-1], goal, atol=1e-6)
                q = np.array([v["position"] for v in doc["ee"]["waypoints"]]) * 1000
                z["path_mm"] += sum(norm(np.diff(q, axis=0)))
                z["path_deg"] += rotation(old[3:7], goal[3:7])
                z["moves"].append(
                    dict(
                        **follow(a, k, q[0], amount, q[-1] - q[0]),
                        n=n,
                        window_count=len(w),
                        bind_to_solver_ms=(w[0][0] - t0) * 1e3,
                        received_max=max(norm(matrix[:, :3] * 1000 - a[k, 91:94] * 1e3)),
                        first_jump=1e3 * norm(matrix[0, :3] - matrix[1, :3]),
                        effect=a[k + 1750, 91:94] * 1e3 - a[k, 91:94] * 1e3,
                        commands=int(np.sum((b[:, 0] >= k) & (b[:, 0] <= k + 1750) & valid)),
                    )
                )
    return z


def main():
    m = scene()
    target = o / "measures"
    target.mkdir(exist_ok=True)
    for group in sys.argv[1:]:
        parent = {"prior": prior / "line", "line": o / "line", "past": prior / "loop"}[group]
        for d in sorted(parent.iterdir()):
            name = group + "-" + d.name
            if group != "line" and not (out / (name + ".json")).exists():
                continue
            if not (d / "after.json").exists():
                continue
            path = target / (name + ".json")
            if path.exists():
                continue
            result = run(m, d, name)
            path.write_text(encode(result))
            print(
                name,
                result["end"],
                result["paths"],
                round(result.get("tail_peak_mm", -1), 3),
                round(result.get("tail_peak_deg", -1), 3),
                flush=True,
            )


if __name__ == "__main__":
    main()
