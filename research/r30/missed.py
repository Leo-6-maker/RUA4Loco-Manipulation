"""Detached HOLD PD readback at alternative inter-service intervals. No writes to a controller."""

import copy
import csv
import os
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from branches import load, o, obj, original
from forecast import get_gains, scene
from study import arm_effort, groups, outcomes


def analyze(key):
    m = scene()
    kp, kd = get_gains(Path(os.environ["W"]))
    f = o / "intervals"
    f.mkdir(exist_ok=True)
    cases = {}
    for p in groups():
        s = obj(p / "scenario.json")
        if s["parent"] != key:
            continue
        for i, status, path in outcomes(p):
            if status != "limit":
                j = 1300 + s["shift"] + i
                cases[j * 5 // 2] = (i, path, (j + 1) * 5 // 2 - j * 5 // 2)
    a, _ = load(original(key))
    d = mj.MjData(m)
    mj.mj_forward(m, d)
    demand = []
    for h in range(max(cases) + 1):
        assert np.array_equal(d.qpos, a[h, 6:33])
        if h in cases:
            i, path, nominal = cases[h]
            v = np.fromfile(path / "states.bin", count=4 * 76).reshape(-1, 76)
            c = copy.copy(d)
            c.ctrl[:] = v[0, 53:73]
            assert np.array_equal(c.ctrl[12:18], arm_effort(a, h, kp, kd))
            fixed = c.sensordata[12:18].astype("f")
            for k in range(18):
                u = kp * (fixed - c.sensordata[12:18]) - kd * c.sensordata[30:36]
                if k == nominal:
                    assert np.array_equal(u, v[k, 65:71])
                ratio = np.abs(u) / m.actuator_ctrlrange[12:18, 1]
                j = np.argmax(ratio)
                demand.append([i, h, k, nominal, j + 1, u[j], ratio[j], int(ratio[j] > 1)])
                if k < 17:
                    mj.mj_step(m, c)
                    assert c.ncon == 4 and np.all(
                        np.sort(c.contact.geom.max(axis=1)) == [20, 32, 44, 56]
                    )
        d.ctrl[:] = a[h, 59:79]
        mj.mj_step(m, d)
    with (f / (key + ".csv")).open("w") as stream:
        w = csv.writer(stream)
        w.writerow("id,hold,interval,nominal,joint,demand_Nm,ratio,limit".split(","))
        w.writerows(demand)
    print(
        key,
        len(cases),
        np.sum(np.array(demand)[:, -1].reshape(-1, 18), axis=0).astype(int),
        flush=True,
    )


if __name__ == "__main__":
    for key in sys.argv[1:]:
        analyze(key)
