"""Independent analysis of the censored natural stop. No extrapolation after the last row."""

import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np
from branches import o, obj
from clearance import domain
from forecast import get_gains, scene


def analyze():
    s = obj(o / "A1/score.json")
    d = o / "timing/R30"
    meta = obj(d / "meta.json")
    states = np.fromfile(d / "baseline.bin").reshape(-1, 60)
    rows = np.fromfile(d / "input.bin").reshape(-1, 76)
    t = np.array(meta["wall"])
    first = np.searchsorted(t, s["chain"]["change"])
    ack = np.searchsorted(t, s["chain"]["ack"])
    h = np.memmap(meta["file"], mode="r", dtype="<f8").reshape(-1, 224)[1 : len(rows) + 1]
    kp, kd = get_gains(Path(os.environ["W"]))
    fixed = h[first, 121:127].astype("f")
    demand = kp * (fixed - h[:, 121:127]) - kd * h[:, 139:145]
    np.testing.assert_array_equal(demand[first:], h[first:, 81:87])
    assert np.any(demand[first - 1] != h[first - 1, 81:87])
    n = int(rows[first, 0])
    q = np.vstack([states[:, :27], rows[-1, 3:30]])
    w = np.vstack([states[:, 27:53], rows[-1, 30:56]])
    np.testing.assert_array_equal(q[rows[:, 0].astype(int)], h[:, 16:43])
    np.testing.assert_array_equal(w[rows[:, 0].astype(int)], h[:, 43:69])
    m = scene()
    x = mj.MjData(m)
    x.qpos[:] = q[-1]
    mj.mj_fwdPosition(m, x)
    tip = np.vstack([states[:, 57:], x.site("x5_ee").xpos]) * 1000
    # Match every native control observation to its synchronous FK, including the last frame.
    for i in np.flatnonzero(rows[:, 2]):
        k = int(rows[i, 0])
        x.qpos[:] = h[i, 16:43]
        mj.mj_fwdPosition(m, x)
        assert np.allclose(tip[k], x.site("x5_ee").xpos * 1000, atol=1e-9, rtol=0)
    journey = np.linalg.norm(tip[n:] - tip[n], axis=1)
    speed = np.linalg.norm(np.diff(tip[n:], axis=0), axis=1) / 0.002
    r = dict(
        row=int(first),
        hold_step=n,
        end_step=len(states),
        times_ms=(np.arange(len(journey)) * 2).tolist(),
        reached_mm=journey.tolist(),
        max_seen_mm=float(max(journey)),
        last_speed_mm_s=float(speed[-1]),
        arm_rad_s=float(np.linalg.norm(w[-1, 18:24])),
        sim_s=(len(states) - n) * 0.002,
        observations=len(t) - int(first),
        acked=len(t) - int(ack),
        wall_s=float(t[-1] - s["chain"]["ack"]),
        sensor_steps=rows[first:, 0].tolist(),
        feed=domain(q[meta["start"] :], w[meta["start"] :, 3:6]),
        max_wall_ms=meta["max_wall_ms"],
        stop="CENSORED",
        steady=None,
        demands=demand[first:].tolist(),
        lock_rad=fixed.tolist(),
    )
    (o / "tail.json").write_text(json.dumps(r, allow_nan=False, indent=2))
    print(n, len(states), r["max_seen_mm"], r["last_speed_mm_s"])


if __name__ == "__main__":
    analyze()
