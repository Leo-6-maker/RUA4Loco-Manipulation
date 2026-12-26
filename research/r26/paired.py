"""Blind scorers use the measured branches, not their client verdicts."""

import csv
import json
import os
import sys
from pathlib import Path

import numpy as np
from forecast import scene
from physical import eq, load, replay


def obj(p):
    return json.loads(p.read_text())


def lines(p):
    return list(map(json.loads, p.read_text().splitlines()))


def norm(x):
    return np.linalg.norm(x, axis=-1)


def encode(v):
    return json.dumps(v, allow_nan=False, indent=2, default=lambda x: x.tolist())


def verify(d, m):
    a, b = load(d)
    events = lines(d / "client.jsonl")
    marks = {
        x["event"]: int(x["step"])
        for x in csv.DictReader((d / "markers.csv").read_text().splitlines())
    }
    eq(a[:, 0], np.arange(len(a)))
    eq(b[:, 0], b[:, 1] * 5 // 2)
    assert marks["simulation_end"] == len(a) and np.isfinite(a).all() and np.isfinite(b).all()
    assert np.all(a[a[:, 2] >= 2, 4:6] == [15, 0])
    e = b[b[:, 0] >= marks["reset_OCS2"]]
    r = a[e[:, 0].astype(int)]
    dose = (e[:, 5:11] - r[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (e[:, 11:17] - r[:, 85:91]) * [
        3,
        15,
        15,
        2,
        2,
        2,
    ]
    eq(dose, r[:, 71:77])
    eq(dose, r[:, 118:124])
    hold = r[:, 2] == 3
    if hold.any():
        lock = e[hold][0, 5:11]
        assert np.all(e[hold, 5:11] == lock) and not np.any(e[hold, 11:17])
        np.testing.assert_allclose(lock, r[hold][0, 79:85], atol=1e-7)
        assert np.ptp(e[hold, 2]) == 0 and not np.any(e[hold, 24])
    live = e[~hold]
    assert np.all(live[:, 26] > live[:, 23])
    target = np.loadtxt(d / "targets.csv", delimiter=",", skiprows=1, ndmin=2)
    groups = []
    i = 0
    for name in sorted(set(marks) & {"prior", "reset_OCS2", "reenter", "next"}, key=marks.get):
        count = 1 if name in ("reset_OCS2", "reenter") else 51
        group = target[i : i + count]
        idx = live[live[:, 25] == group[0, 0]]
        assert len(idx) and np.all(idx[:, 24] == count)
        np.testing.assert_allclose(idx[:, 27:34] - group[-1, 1:], 0, atol=1e-11)
        if count == 1:
            np.testing.assert_allclose(group[0, 1:4], a[marks[name], 91:94], atol=1e-12)
        else:
            intent = next(
                v for v in events if v["event"] == ("send" if name == "next" else "prior")
            )
            frac = np.linspace(0, 1, 51)[:, None]
            want = target[i - 1, 1:4] + np.array(intent["u"]) / 1000 * (
                frac**3 * (10 - 15 * frac + 6 * frac**2)
            )
            np.testing.assert_allclose(want, group[:, 1:4], atol=1e-12, rtol=0)
        groups.append(
            dict(event=name, first=int(idx[0, 0]), issued=marks[name], active=len(idx), size=count)
        )
        i += count
    assert sum(z["active"] for z in groups) == len(live) and i == len(target)
    replay(m, a)
    return dict(steps=len(a), consumed=groups, hold_cycles=int(hold.sum()), verified=True)


def outcome(d, control):
    s = obj(d / "scenario.json")
    a, b = load(d)
    trace = lines(d / "client.jsonl")
    marks = {
        x["event"]: int(x["step"])
        for x in csv.DictReader((d / "markers.csv").read_text().splitlines())
    }
    stop = (2300 + s["shift"] + 2 * s["brake"]) * 5 // 2
    assert marks["simulation_end"] == len(a)
    name = d.name
    result = dict(
        name=name,
        method=s["method"],
        paced=s["paced"],
        prior=s["prior"],
        intent=s["intent"],
        stop=stop,
        steps=len(a),
        decision=None,
        sent=False,
        success=None,
        marks=marks,
    )
    x = a[:, 91:94] * 1000
    result["before"] = x[stop - 5]
    if s["prior"]:
        j = marks["prior"]
        result["prior_peak"] = (
            max(norm(x[j + 1300 : j + 1801] - x[j] - s["prior"])) if s["brake"] == 360 else None
        )
        result["prior_velocity_z"] = (x[stop - 1, 2] - x[stop - 26, 2]) / 0.05
    if s["method"] == "same":
        assert "reenter" not in marks and "HOLD_applied" not in marks
        eq(a[:stop, :], control[:stop, :])
    else:
        assert marks["HOLD_applied"] == stop
        z = marks.get("reenter", min(len(a), len(control)))
        eq(a[:z], control[:z])
        hit = next((v for v in trace if v["event"] in ("reobserve", "ineligible")), None)
        if hit:
            j = stop + 5 * hit["k"]
            eq(x[j], hit["x"])
            residual = max(norm(control[j + 1 :, 91:94] * 1000 - x[j]))
            result.update(
                decision=hit["k"] * 0.01,
                residual=residual,
                early=bool(residual > 0.5),
                correction_mm=norm(x[j] - x[stop - 5]),
                position=x[j],
            )
        if s["intent"] == "world":
            assert hit["event"] == "ineligible" and "next" not in marks
            eq(x[stop - 5], hit["goal"])
            result["refusal"] = hit["reason"]
            return result
    if "next" in marks:
        t = marks["next"]
        v = next(r for r in trace if r["event"] == "send")
        goal = np.array(v["goal"])
        eq(x[t], v["x"])
        np.testing.assert_allclose(goal, x[t] + s["delta"], atol=1e-10)
        # Include every 2 ms physical sample and every servo observation in the final second.
        assert t + 1801 < len(x)
        samples = x[t + 1300 : t + 1801]
        servo = b[(b[:, 0] >= t + 1300) & (b[:, 0] <= t + 1800), 0].astype(int)
        assert len(servo) == 201
        peak = max(norm(samples - goal))
        peak2 = max(norm(x[servo] - goal))
        result.update(
            sent=True,
            goal=goal,
            bind=x[t],
            end=x[t + 1800],
            move=x[t + 1800] - x[t],
            peak=peak,
            servo_peak=peak2,
            success=bool(peak <= 0.5 and peak2 <= 0.5),
            wait_to_bind=(t - stop) * 0.002,
            wait_to_result=(t - stop) * 0.002 + 3.6,
            stale_error=norm(x[t + 1800] - (x[stop - 5] + s["delta"])),
            bind_shift=norm(x[t] - x[stop - 5]),
            reentry_motion=norm(x[t] - x[marks.get("reenter", stop)]),
            span=max(norm(x[stop : t + 1] - x[stop])),
        )
    elif s["method"] != "observe":
        result.update(success=False, refusal=trace[-1]["event"])
    return result


def main(o, redo=False):
    root = o / "lab"
    m = scene()
    cache = o / "reintegrated"
    cache.mkdir(exist_ok=True)
    output = []
    for r in lines(root / "islands.jsonl"):
        name = r["case"]
        if not r["completed"] or name.startswith("pilot"):
            continue
        d = root / name
        base = root / (name[0] + "A")
        ctrl = load(base)[0]
        z = outcome(d, ctrl)
        f = cache / (name + ".json")
        if redo or not f.exists():
            f.write_text(encode(verify(d, m)))
        z.update(obj(f))
        output.append(z)
        print(name, z["decision"], z["success"], round(z.get("peak", 0), 3), flush=True)
    (o / "pairs.json").write_text(encode(output))


if __name__ == "__main__":
    main(Path(os.environ["O"]), "--redo" in sys.argv)
