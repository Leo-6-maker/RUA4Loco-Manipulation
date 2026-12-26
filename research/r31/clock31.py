"""Detached same-state contrasts. All changes to cadence occur in numerical copies only."""

import copy
import json
import os
import time
from pathlib import Path

import mujoco as mj
import numpy as np
from clearance import domain, forbidden
from forecast import get_gains, scene
from paired import encode, load
from trials import digest, o, obj, p30

m = scene()
kp, kd = get_gains(Path(os.environ["W"]))
limits = m.actuator_ctrlrange[12:18, 1]
assert mj.mj_version() == 327 and m.opt.timestep == 0.002 and not m.opt.disableflags
proof = obj(p30 / "proof.json")
assert (
    len(proof["pairs"]) == 403
    and min(r["lower"] for r in proof["pairs"]) > 0
    and {(p["i"], p["j"]) for p in proof["pairs"]} == {(a, b) for a, b, _ in forbidden(m)}
)


def cold(actions):
    d = mj.MjData(m)
    mj.mj_forward(m, d)
    for u in actions:
        d.ctrl[:] = u
        mj.mj_step(m, d)
    return d


def main(out):
    log = (out / "steps.jsonl").open("x")

    def record(**row):
        print(json.dumps(row, default=lambda x: x.tolist(), allow_nan=False), file=log)

    info = dict(
        integrator=int(m.opt.integrator),
        step=m.opt.timestep,
        kp=kp,
        kd=kd,
        limit=limits,
        lower_mm=1000 * min(r["lower"] for r in proof["pairs"]),
        runs={},
    )
    raw = np.fromfile(p30 / "timing/W1/input.bin").reshape(-1, 76)
    meta = obj(p30 / "timing/W1/meta.json")
    assert digest(meta["file"]) == meta["sha"]
    hand = np.memmap(meta["file"], mode="r", dtype="<f8").reshape(-1, 224)[1 : 1 + len(raw)]
    wall = np.array(meta["wall"])
    np.testing.assert_array_equal(raw[:, 3:], hand[:, 16:89])
    idx = 1997
    gap = raw[idx:, 1].astype(int)
    info.update(w1_observed=gap[:25], wall_ms=np.diff(wall[idx : idx + 26]) * 1000)
    d = cold(np.repeat(raw[:idx, 56:], raw[:idx, 1].astype(int), axis=0))
    h = int(raw[idx, 0])
    assert h == 5660 and gap[0] == 2 and np.array_equal(d.qpos, raw[idx, 3:30])
    for label in ["as_recorded", "persist", "pause"]:
        c = copy.copy(d)
        c.ctrl[:] = raw[idx, 56:]
        before = time.monotonic_ns()
        if label == "pause":
            time.sleep(0.088)
            assert d.time == c.time and np.array_equal(c.qpos, d.qpos)
        cursor = idx
        for k in range(45 if label != "pause" else 1):
            if label == "as_recorded":
                while raw[cursor + 1, 0] <= h + k:
                    cursor += 1
                if raw[cursor, 0] == h + k:
                    assert np.array_equal(c.qpos, raw[cursor, 3:30])
                    c.ctrl[:] = raw[cursor, 56:]
            # Measure actual FK at the integration input on a read-only copy.
            f = copy.copy(c)
            mj.mj_fwdPosition(m, f)
            collision = [list(sorted(map(int, ab))) for ab in f.contact.geom if 0 not in ab]
            if k == 0:
                start = f.site("x5_ee").xpos.copy()
            travel = np.linalg.norm(f.site("x5_ee").xpos - start) * 1e3
            mono = time.monotonic_ns()
            step = int(raw[cursor, 0])
            apply = not collision and label != "pause" and k < 44
            if apply:
                mj.mj_step(m, c)
            record(
                case=label,
                k=h + k,
                sim_s=(h + k) * 0.002,
                wall_ns=mono,
                original_ns=int(wall[cursor] * 1e9),
                source=step - 1,
                write=step,
                age_ms=(h + k - step + 1) * 2,
                ctrl=c.ctrl,
                force=c.actuator_force if apply else None,
                travel=travel,
                contact=collision,
            )
            if collision:
                break
        info[label] = dict(
            steps=k, contact=collision, travel=travel, wall_ms=(time.monotonic_ns() - before) * 1e-6
        )
    assert (
        info["persist"]["contact"]
        and info["persist"]["steps"] == 44
        and not info["as_recorded"]["contact"]
    )
    for key, i in [("P0", 15), ("P0", 18), ("P0", 28), ("N0", 27)]:
        a, _ = load(Path(os.environ["P29"]) / "fork" / key)
        v = np.fromfile(p30 / "lab" / (key + "-0000") / str(i) / "states.bin").reshape(-1, 76)
        h = (1268 + i) * 5 // 2
        d = cold(a[:h, 59:79])
        assert np.array_equal(a[h, 6:33], d.qpos)
        fixed = d.sensordata[12:18].astype("f")
        assert np.array_equal(d.sensordata[12:18], a[h, 79:85])
        name = f"{key}-{i}"
        results = info["runs"][name] = {}
        grid = np.diff((np.arange(401) + 1268 + i) * 5 // 2)
        clocks = {
            "grid": grid,
            "rawW1": gap,
            "persist": [999],
            "paused": grid,
            "reversed": grid[::-1],
        }
        for j in range(1, 6):
            clocks["gap" + str(j)] = [j, *grid]
            clocks["all" + str(j)] = [j, *grid]
        for label, sequence in clocks.items():
            c = copy.copy(d)
            when = 0
            seq = iter(sequence)
            prior = 0
            zs = []
            ws = []
            largest = 0
            start = time.monotonic_ns()
            status = "observed"
            if label == "paused":
                time.sleep(0.088)
            for k in range(101):
                # Replay same leg and gripper stream to isolate arm cadence.
                ix = 0 if label.startswith("all") and k < sequence[0] else k
                c.ctrl[:] = v[ix, 53:73] if len(v) else a[h, 59:79]
                sample = time.monotonic_ns()
                if when == k:
                    u = kp * (fixed - c.sensordata[12:18]) - kd * c.sensordata[30:36]
                    prior = k
                    while when == k:
                        when += int(next(seq))
                    write = time.monotonic_ns()
                if name == "P0-15" and label.startswith("all") and k == sequence[0]:
                    table = np.loadtxt(p30 / "intervals/P0.csv", delimiter=",", skiprows=1)
                    assert u[1] == table[(table[:, 0] == 15) & (table[:, 2] == k), 5][0]
                largest = max(largest, max(abs(u / limits)))
                c.ctrl[12:18] = u
                zs.append(c.qpos.copy())
                ws.append(c.qvel[3:6].copy())
                q = c.sensordata[12:18].copy()
                dq = c.sensordata[30:36].copy()
                # Diagnose the first offending step only. Never continue a clipped branch.
                mj.mj_step(m, c)
                if not np.array_equal(u, c.actuator_force[12:18]):
                    status = "limit"
                if c.ncon != 4 or np.any(np.sort(c.contact.geom.max(axis=1)) != [20, 32, 44, 56]):
                    status = "contact"
                record(
                    case=name,
                    clock=label,
                    k=h + k,
                    source=h + prior - 1,
                    write=h + prior,
                    age_ms=2 * (k - prior + 1),
                    sim_s=0.002 * (h + k),
                    sample_ns=sample,
                    write_ns=write,
                    done_ns=time.monotonic_ns(),
                    q=q,
                    dq=dq,
                    lock=fixed,
                    pre=u,
                    clipped=np.clip(u, -limits, limits),
                    force=c.actuator_force[12:18],
                    status=status,
                )
                if label in ("grid", "paused") and len(v):
                    assert np.array_equal(c.qpos, v[k, :27]) and np.array_equal(c.qvel, v[k, 27:53])
                if status != "observed":
                    break
            inside = domain(np.array(zs), np.array(ws))["outside"]
            results[label] = dict(
                status=status,
                last_ms=k * 2,
                wall_ms=(time.monotonic_ns() - start) * 1e-6,
                ratio=largest,
                outside=inside,
            )
    log.close()
    source = Path(os.environ["C"]) / "src/rl_sim_mujoco.cpp"
    info["source"] = digest(source)
    info["hold_audit"] = {}
    for n in ["R30", "W1"]:
        dd = p30 / "timing" / n
        s = obj(dd / "meta.json")
        assert digest(s["file"]) == s["sha"]
        t = np.array(s["wall"])
        raw = np.fromfile(dd / "input.bin").reshape(-1, 76)
        h = np.memmap(s["file"], mode="r", dtype="<f8").reshape(-1, 224)[1 : 1 + len(raw)]
        # Use the original monotonic change boundary rather than ambiguous equal-step observations.
        sc = obj((p30 / "A1" if n == "R30" else Path(s["file"]).parents[2]) / "score.json")
        j = int(np.searchsorted(t, sc["chain"]["change"]))
        demand = kp * (h[j, 121:127].astype("f") - h[j:, 121:127]) - kd * h[j:, 139:145]
        matches = np.all(demand == h[j:, 81:87], axis=1)
        info["hold_audit"][n] = dict(
            total=len(matches),
            matches=int(sum(matches)),
            h=j,
            first_step=raw[j, 0],
            gaps=raw[j:, 1],
            times=t[j:],
        )
    with (out / "schedule.json").open("x") as f:
        f.write(encode(info))
    print(
        info["persist"],
        info["as_recorded"],
        [(k, v["matches"], v["total"]) for k, v in info["hold_audit"].items()],
    )


if __name__ == "__main__":
    import sys

    out = o / sys.argv[1]
    out.mkdir()
    main(out)
