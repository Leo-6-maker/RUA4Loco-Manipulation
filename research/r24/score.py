"""Independent scorer. Use all 2 ms physics frames, all issued intents and all client refusals."""

import csv
import json
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from physical import BENCH, eq, load, replay, sha


def read(p):
    return json.loads(p.read_text())


def lines(p):
    return list(map(json.loads, p.read_text().splitlines()))


def mm(x):
    return np.linalg.norm(x, axis=-1)


def check_policy(d, a, e, acts):
    # Reconstruct every polynomial and the consumed suffix. No future installed target in interpolation.
    target = np.loadtxt(d / "targets.csv", skiprows=1, delimiter=",", ndmin=2)
    start = 0
    ref = np.zeros((len(a), 3))
    ts = a[:, 1]
    groups = []
    for event in [None, *acts]:
        count = 1 if not event or event["event"] == "cut" else 51
        q = target[start : start + count]
        assert len(q) == count
        if event:
            want = ref[np.argmin(abs(ts - q[0, 0]))]
            np.testing.assert_allclose(want, q[0, 1:4], atol=1e-12, rtol=0)
        if count == 51:
            z = np.arange(51)[:, None] / 50.0
            np.testing.assert_allclose(q[:, 0], q[0, 0] + z[:, 0] * 2.5, atol=1e-9, rtol=0)
            step = np.array(event["u"])
            assert mm(step) <= 10
            np.testing.assert_allclose(
                q[:, 1:4],
                q[0, 1:4] + step / 1000 * z**3 * (10 - 15 * z + 6 * z * z),
                atol=1e-12,
                rtol=0,
            )
        k = np.argmin(abs(ts - q[0, 0]))
        assert abs(ts[k] - q[0, 0]) < 1e-10
        ref[k:] = np.stack([np.interp(ts[k:], q[:, 0], v) for v in q[:, 1:4].T], axis=1)
        ix = np.flatnonzero(e[:, 25] == q[0, 0])
        assert len(ix) > 0 and np.all(e[ix, 24] == count)
        np.testing.assert_allclose(e[ix, 27:30] - q[-1, 1:4], 0, atol=1e-12)
        groups.append(
            dict(
                issue=event["t"] if event else None,
                install=int(k),
                selected=int(e[ix[0], 0]),
                n=len(ix),
            )
        )
        start += count
    assert start == len(target) and sum(g["n"] for g in groups) == len(e)
    return ref, groups


def score(d, model):
    s = read(d / "scenario.json")
    a, b = load(d)
    assert np.isfinite(a).all() and np.isfinite(b).all()
    eq(a[:, 0], np.arange(len(a)))
    eq(b[:, 0], b[:, 1] * 5 // 2)
    marks = list(csv.DictReader((d / "markers.csv").read_text().splitlines()))
    assert marks[-1]["event"] == "simulation_end" and int(marks[-1]["step"]) == len(a)
    e = b[b[:, 2] > 0]
    r = a[e[:, 0].astype(int)]
    torque = (e[:, 5:11] - r[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (e[:, 11:17] - r[:, 85:91]) * [
        3,
        15,
        15,
        2,
        2,
        2,
    ]
    eq(r[:, 71:77], torque)
    eq(r[:, 118:124], torque)
    assert np.all(a[a[:, 2] == 2, 4:6] == [15, 0])
    assert np.all(e[:, 26] > r[:, 1])
    age = (r[:, 1] - e[:, 23]) * 1000
    assert min(age) >= 0 and max(age) < (100 if s.get("async") else 6.001)
    raw = [
        "states.bin",
        "ticks.bin",
        "targets.csv",
        "inputs.json",
        "markers.csv",
        "observed.csv",
        "scenario.json",
        "client.jsonl",
    ]
    hashes = {k: sha(d / k) for k in raw}
    proof = d / "reintegrated.json"
    if not proof.exists():
        _, xyz, _ = replay(model, a)
        np.savez_compressed(d / "bones.npz", xyz=xyz)
        proof.write_text(json.dumps(dict(hashes=hashes, steps=len(a))))
    assert read(proof)["hashes"] == hashes
    logs = lines(d / "client.jsonl")
    acts = [x for x in logs if x["event"] in ("consume", "cut", "command")]
    ref, groups = check_policy(d, a, e, acts)
    start = (2300 + s["shift"]) * 5 // 2
    end = start + 5 * s["duration"]
    act_steps = [start + 5 * x["t"] for x in acts]
    assert act_steps == [int(x["step"]) for x in marks if x["event"] in ("interrupt", "move")]
    for k, g in zip(act_steps, groups[1:], strict=True):
        assert k <= g["install"] <= g["selected"] < k + 50
    observed = np.loadtxt(d / "observed.csv")
    eq(observed[:, 2:5], a[start : end + 1 : 5, 91:94])
    # Row i+1's site state was evaluated on qpos[i]. Decision saw row i.
    xyz = a[start + 1 : end + 2, 91:94] * 1000
    p = xyz - xyz[0]
    err = mm(xyz - ref[start : end + 1] * 1000)
    assert len(err) == s["duration"] * 5 + 1
    summary = dict(
        name=d.name,
        method=s.get("variant", s["method"]),
        steps=len(a),
        solver_plans=len(np.unique(e[:, 23])),
        p95_age=float(np.percentile(age, 95)),
        max_age=max(age),
        installations=len(acts),
        rms=np.mean(err**2) ** 0.5,
        peak=max(err),
        groups=groups,
    )
    summary["absolute_pass"] = bool(summary["rms"] <= 10 and summary["peak"] <= 20)
    if s.get("async"):
        packet = np.loadtxt(d / "arrival.csv", delimiter=",", skiprows=1)
        assert np.all(np.diff(packet[:, 0]) > 0) and np.all(np.diff(packet[:, 4]) > 0)
        assert np.all(packet[:, 3] >= packet[:, 2]) and np.all(packet[:, 5] >= packet[:, 3])
        eq(packet[packet[:, 6] > 0, 4], np.cumsum([0] + [g["n"] for g in groups[:-1]]))
        summary.update(
            not_applied=len(e) - len(packet),
            response_p95=np.percentile((packet[1:, 5] - packet[1:, 2]) / 1000, 95),
        )
    if s["kind"] == "chain":
        spacing = 360 if "async" in s else 350
        pre = len(s.get("prep", []))
        tasks = s.get("prep", []) + s["moves"]
        k = spacing * 5 * pre
        points = xyz[k:] - xyz[k]
        summary.update(q0=a[start + k, 25:31].tolist(), xyz0=xyz[k].tolist())
        gates = []
        for i, _ in enumerate(tasks):
            a0 = 0 if i < pre else k
            t = (i + 1) * spacing * 5
            want = np.sum(tasks[(0 if i < pre else pre) : i + 1], axis=0)
            miss = mm(xyz[t - 500 : t + 1] - xyz[a0] - want)
            tick = (i + 1) * spacing * 2
            servo = r[1000 + tick - 200 : 1000 + tick + 1, 91:94]
            worst = max(mm((servo - a[start + a0, 91:94]) * 1000 - want))
            gates.append(
                dict(
                    step=i, executed=i < len(acts), last=float(miss[-1]), servo=worst, max=max(miss)
                )
            )
        target = np.sum(s["moves"], axis=0) if s["moves"] else np.zeros(3)
        summary.update(
            gates=gates,
            accepted=len(acts) == len(tasks),
            goal=target.tolist(),
            reached=points[-1].tolist(),
            final=mm(points[-1] - target),
            window=max(mm(points[-501:] - target)),
            success=bool(
                len(acts) == len(tasks)
                and all(g["max"] <= 0.5 and g["servo"] <= 0.5 for g in gates)
            )
            if tasks
            else None,
        )
        summary["gate_mismatch"] = sum(
            x["servo"] > 0.5 and gates[i + 1]["executed"] for i, x in enumerate(gates[:-1])
        )
    else:

        def when(kind, packet=None):
            return next(
                (
                    x["t"]
                    for x in logs
                    if x["event"] == kind and (not packet or x.get("packet") == packet)
                ),
                None,
            )

        prod = lines(d / "producer.jsonl")
        assert [(x["t"], v) for x in prod for v in x["release"]] == [
            (x["t"], x["packet"]) for x in logs if x["event"] == "released"
        ]
        gate = max(mm(p[1250:1751] - [0, 0, 5]))
        legal = s["case"] == "legal"
        goal = [0, 0, 10 if legal else 6]
        old, new, cancel = (
            when("consume", "old"),
            when("consume", "new"),
            when("released", "cancel"),
        )
        cut = when("cut")
        retired = when("retired")
        last = max(mm(p[-501:] - goal))
        stale = cancel is not None and old is not None and old > cancel
        summary.update(
            case=s["case"],
            old=old,
            new=new,
            cancel=cancel,
            cut=cut,
            veto=when("veto"),
            retired=retired,
            gate=gate,
            goal=goal,
            final=mm(p[-1] - goal),
            window=last,
            stale=stale,
            peak_z=max(p[1750:, 2]),
            success=bool(
                gate <= 0.5 and last <= 0.5 and (old is not None if legal else new is not None)
            ),
        )
        if cancel is not None:
            i = cancel * 5
            j = new * 5 if new else len(p) - 1
            summary.update(
                delay=None if not new else (new - cancel) * 10,
                after_cancel=max(p[i:, 2]) - p[i, 2],
                prior=max(p[i : j + 1, 2]) - p[i, 2],
                overshoot=max(0.0, max(p[i:, 2]) - 6),
                after_cut=None if not cut else max(p[cut * 5 : j + 1, 2]) - p[cut * 5, 2],
                early=bool(new and (not retired or new < retired)),
                exposure_ms=2 * int(np.sum(p[i:, 2] > 8)),
            )
    np.savez_compressed(
        d / "paths.npz", p=p, ref=(ref[start : end + 1] - ref[start]) * 1000, err=err
    )
    return summary


def save(o, redo=False):
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    rows = []
    for rec in lines(o / "islands.jsonl"):
        d = o / rec["case"]
        if not rec["completed"]:
            print("failed", d.name)
            continue
        f = d / "metrics24.json"
        if redo or not f.exists():
            row = score(d, model)
            f.write_text(json.dumps(row, default=lambda x: x.item(), allow_nan=False))
        rows.append(read(f))
    (o / "scores.json").write_text(json.dumps(rows, indent=2))
    print("replayed", len(rows), sum(x["steps"] for x in rows))


if __name__ == "__main__":
    save(Path(sys.argv[1]), len(sys.argv) > 2)
