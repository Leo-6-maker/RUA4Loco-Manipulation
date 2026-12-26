"""Use actual physical ticks, consumed references and independent actuator reconstruction."""

import csv
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
from forecast import scene
from paired import encode, eq, lines, load, norm, obj
from physical import replay


def read(p):
    return list(csv.DictReader(p.read_text().splitlines()))


def point(r, key):
    return np.array([float(r[key + k]) for k in "xyz"])


def check(d, model=None):
    a, b = load(d)
    c = obj(d / "scenario.json")
    m = read(d / "markers.csv")
    log = read(d / "effect.csv")
    w = np.fromfile(d / "feed.bin", dtype="<f8").reshape(-1, 14)
    eq(a[:, 0], np.arange(len(a)))
    eq(b[:, 0], b[:, 1] * 5 // 2)
    assert np.isfinite(a).all() and np.isfinite(b).all()
    assert m[-1]["event"] == "simulation_end" and int(m[-1]["step"]) == len(a)
    assert np.all(a[a[:, 2] >= 2, 4:6] == [15, 0])
    e = b[b[:, 0] >= int(m[3]["step"])]
    assert m[3]["event"] == "reset_OCS2" and m[4]["event"] == "B"
    r = a[e[:, 0].astype(int)]
    drive = (e[:, 5:11] - r[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (e[:, 11:17] - r[:, 85:91]) * [
        3,
        15,
        15,
        2,
        2,
        2,
    ]
    eq(drive, r[:, 71:77])
    eq(drive, r[:, 118:124])
    live = e[r[:, 2] == 2]
    assert np.all(live[:, 26] > live[:, 23])
    hold = e[r[:, 2] == 3]
    if len(hold):
        assert not np.any(hold[:, 11:17]) and not np.any(hold[:, 24])
        assert np.all(hold[:, 5:11] == hold[0, 5:11]) and np.ptp(hold[:, 2]) == 0
        np.testing.assert_allclose(hold[0, 5:11], a[int(hold[0, 0]), 79:85], atol=1e-7)
    tx = [z for z in log if z["event"] == "submit"]
    req = [int(x["step"]) for x in m if x["event"] == "intent"]
    assert len(req) == len(tx) and len(set(x["id"] for x in tx)) == len(tx)
    raw = np.loadtxt(d / "targets.csv", delimiter=",", skiprows=1, ndmin=2)
    assert len(raw) == 1 + 51 * len(tx)
    arrival = np.loadtxt(d / "arrival.csv", delimiter=",", skiprows=1, ndmin=2)
    bound = arrival[arrival[:, 6] == 1]
    assert len(bound) == len(tx) + 1 and np.all(np.diff(arrival[:, 0]) > 0)
    assert np.all(np.diff(raw[:, 0]) > 0)
    origin = (2300 + c["shift"]) * 5 // 2
    p = a[:, 91:94]
    p0 = p[origin]
    t = w[:, 0].astype(int)
    assert np.all(np.diff(t) > 0) and np.all(np.diff(w[:, 1]) > 0)
    eq(p[origin + t * 5], w[:, 2:5])
    prior = raw[0, 1:]
    np.testing.assert_allclose(prior[:3], p[int(m[3]["step"])], atol=1.0e-10)
    start = int(m[3]["cycle"])
    checks = [z for z in log if z["event"] == "verify"]
    paths = []
    trace = live[live[:, 25] == raw[0, 0]].shape[0]
    for seq, (j, z) in enumerate(zip(req, tx, strict=True)):
        when = int(z["tick"])
        assert j == origin + 5 * when
        eq(point(z, ""), p[j])
        g = point(z, "g")
        u = point(z, "u")
        part = raw[seq * 51 + 1 : seq * 51 + 52]
        frac = np.linspace(0, 1, 51)[:, None]
        np.testing.assert_allclose(
            part[:, 1:4],
            prior[:3] + u / 1000 * frac**3 * (10 - 15 * frac + 6 * frac**2),
            atol=1.0e-12,
            rtol=0,
        )
        eq(part[0, 1:], prior)
        assert np.all(part[:, 4:] == prior[3:])
        prev = prior
        prior = part[-1, 1:]
        group = live[live[:, 25] == part[0, 0]]
        trace += len(group)
        delivery = int(group[0, 0])
        assert delivery == (start + int(bound[seq + 1, 4])) * 5 // 2 and j <= delivery < j + 50
        assert np.all(group[:, 24] == 51) and np.all(group[:, 27:34] == part[-1, 1:])
        assert abs(part[0, 0] - bound[seq + 1, 1]) < 1.0e-8
        window = a[j + 1300 : j + 1801]
        complete = len(window) == 501 and np.all(window[:, 2] == 2)
        s = dict(
            id=int(z["id"]),
            version=int(z["version"]),
            issued=j,
            apply=delivery,
            target=g,
            initial=p[j],
            command=u,
            previous=prev,
            reference_end=prior,
            reference_start_mm=norm(part[0, 1:4] - prev[:3]) * 1000,
            first_jump_mm=norm(part[1, 1:4] - part[0, 1:4]) * 1000,
            adjacent_mm=max(norm(np.diff(part[:, 1:4], axis=0))) * 1000,
            angle_rad=0,
            consumed_time=part[0, 0],
            solver_samples=len(group),
            last=int(group[-1, 0]),
            lag_ms=(delivery - j) * 2,
            drift_to_use_mm=norm(p[delivery] - p[j]) * 1000,
            completed=bool(complete),
            success=False,
        )
        if complete:
            steps = p[j + 1300 : j + 1801]
            peak = max(norm(steps - g)) * 1000
            verifier = next(y for y in checks if int(y["tick"]) == when + 360)
            assert abs(float(verifier["peak"]) * 1000 - peak) < 1.0e-8
            end = steps[-1]
            actual = end - p0
            s.update(
                peak=peak,
                error_mm=(end - g) * 1000,
                final=end,
                lateral_mm=norm((end - g)[:2]) * 1000,
                net_z_mm=actual[2] * 1000,
                return_mm=norm(actual) * 1000,
                move_mm=(end - p[j]) * 1000,
                success=bool(peak <= 0.5 + 1.0e-9),
            )
        # Diagnostic absolute tracking vs the command actually used at each servo tick.
        q = group[:, 0].astype(int)
        desired = np.stack(
            [np.interp(a[q, 1], part[:, 0], part[:, col]) for col in range(1, 4)], axis=1
        )
        error = norm(p[q] - desired) * 1000
        s.update(absolute_rms=np.sqrt(np.mean(error**2)), absolute_peak=max(error))
        paths.append(s)
    assert trace == len(live)
    if model is not None:
        replay(model, a)
    result = dict(
        name=d.name,
        scenario=c,
        origin=int(origin),
        p0=p0,
        paths=paths,
        physics=len(a),
        events=[(r["event"], int(r["tick"]), int(r["id"])) for r in log],
        gated=bool(len(hold)),
        steps=len(paths),
        feed_drops=int(c["duration"] + 51 - len(w) - (1 if len(hold) else 0)),
        replay=model is not None,
        max_pipeline_ms=5 * max(arrival[:, 4] - arrival[:, 0]),
        first_error=next((i + 1 for i, z in enumerate(paths) if not z["success"]), None),
    )
    if len(hold):
        j = int(hold[0, 0])
        result.update(
            release=j, post_mm=max(norm(p[j:] - p[j])) * 1000, post_s=(len(a) - 1 - j) * 0.002
        )
    if not c.get("agent"):
        expected = 1 if c["silent"] else len(c["goals_mm"])
        for z in paths:
            k = c["at"].index((z["issued"] - origin) // 5)
            g = z["initial"] if k and c.get("relative") else p0
            np.testing.assert_allclose(
                z["target"], g + np.array([0, 0, c["goals_mm"][k] * 0.001]), atol=1.0e-13, rtol=0
            )
        result["passed"] = bool(len(paths) == expected and all(z["success"] for z in paths))
        end = origin + (c["at"][-1] + 360) * 5
        result["closure"] = norm(p[end] - p0) * 1000
        if len(c["at"]) == 2:
            s1 = origin + 1800
            s2 = origin + c["at"][1] * 5
            peak = max(norm(p[end - 500 : end + 1] - p0 - [0, 0, 0.002])) * 1000

            def wall(tick):
                return w[w[:, 0] == tick][0, 1]

            result.update(
                gap_mm=max(norm(p[s1 : s2 + 1] - p[s1])) * 1000,
                wall_gap_ms=(wall(c["at"][1]) - wall(360)) * 1.0e-6,
                gap_a_mm=max(norm(p[s1 : s2 + 1] - p0 - [0, 0, 0.005])) * 1000,
                fixed_peak=peak,
                net_z=1000 * (p[end, 2] - p0[2]),
                down_mm=1000 * (p[s2, 2] - p[end, 2]),
            )
    return result


def pairs(o, data, source):
    sys.path.insert(0, str(o / "plan/docs/plans"))
    from score_r27_pair import score

    out = {}
    for key, silent in data.items():
        if not key.endswith("S") or key[:-1] not in data:
            continue
        label = key[:-1]
        active = data[label]
        t2 = active["scenario"]["at"][1] * 5
        record = dict(
            schema="rua.r27.fixed_pair.v1",
            frame="world",
            unit="m",
            dt_ns=2000000,
            a_end=1800,
            b_start=t2,
            b_end=t2 + 1800,
        )
        for role, x in [("active", active), ("silent", silent)]:
            a = load(source / x["name"])[0]
            k = x["origin"]
            record[role] = dict(
                id=x["name"],
                ticks=[[k + i, *map(float, p)] for i, p in enumerate(a[k : k + t2 + 1801, 91:94])],
            )
        out[label] = score(record)
        out[label]["initial_difference_mm"] = math.dist(active["p0"], silent["p0"]) * 1000
        assert abs(out[label]["extra_down_mm"] - (active["down_mm"] - silent["down_mm"])) < 1.0e-6
        (o / (label + "_pair.json")).write_text(json.dumps(record, separators=(",", ":")))
    (o / "pairs.json").write_text(encode(out))


def main(o, full):
    m = scene() if full else None
    folder = o / "verified"
    folder.mkdir(exist_ok=True)
    results = {}
    for root in ["rig", "agents", "xr", "repair", "study", "xrdelay"]:
        source = o / root
        if not (source / "islands.jsonl").exists():
            continue
        for e in lines(source / "islands.jsonl"):
            assert e["post"] == dict(processes=[], released_after_check=3)
            if not e["completed"]:
                continue
            k = e["case"]
            p = folder / (k + ".json")
            if p.exists() and "--redo" not in sys.argv:
                x = obj(p)
            else:
                x = check(source / k, m)
                if full:
                    p.write_text(encode(x))
            assert k not in results
            results[k] = dict(x, folder=root)
            print(k, [(round(y.get("peak", -1), 3)) for y in x["paths"]], flush=True)
    pairs(o, results, o / "rig")
    (o / "scores.json").write_text(encode(results))


if __name__ == "__main__":
    main(Path(os.environ["O"]), "--fast" not in sys.argv)
