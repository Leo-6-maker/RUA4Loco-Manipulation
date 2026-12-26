"""Offline static equilibrium on the measured Go2-X5 geometry, without simulator stepping.
Test a parameter-free HOLD endpoint prediction against the recorded post-ack tail.
"""

import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np
from geometry import load
from r7_common import BENCH

from rua.evaluation.r2 import table


def evaluate(model, measured, qref, kp):
    # Private FK scratch only. At rest, Kp*(qref - q) = gravity(q).
    state = mj.MjData(model)
    state.qpos[:] = measured

    def estimate(q):
        state.qpos[19:25] = q
        mj.mj_forward(model, state)
        return state.site("x5_ee").xpos.copy() * 1000, state.qfrc_bias[18:24].copy()

    observed, _ = estimate(measured[19:25])
    rigid, bias = estimate(qref)
    q = qref.copy()
    for _ in range(24):
        p, load = estimate(q)
        err = kp * (qref - q) - load
        if max(abs(err)) < 1e-9:
            break
        q = qref - load / kp
    assert max(abs(err)) < 1e-9
    return dict(base=observed, rigid=rigid, eq=p, q=q, bias=bias, residual=max(abs(err)))


def evaluate_hold(model, f, row):
    s = load(f / "score.json")
    d = f / "runs" / s["run"]
    a = table(d, "sim2")
    c = a[a[:, 3] == 10]
    h = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(len(c) + 1, 224))[1:]
    assert np.array_equal(c[:, 86], np.arange(1, len(c) + 1))
    np.testing.assert_array_equal(c[:, 20:26], h[:, 35:41])
    k = np.searchsorted(c[:, 1], s["chain"]["change"])
    sl = slice(k, None)
    assert k < len(c) and np.all(c[sl, 8:14] == c[k, 8:14]) and np.all(c[sl, 14:20] == 0)
    assert np.all(c[sl, 50:62] == c[k, 50:62]) and not np.any(c[sl, 68:74])
    demand = c[sl, 50:56] * (c[sl, 8:14] - h[sl, 121:127]) - c[sl, 56:62] * h[sl, 139:145]
    err = np.abs(c[sl, 32:38] - demand).max()
    assert err < 1e-4
    j = k
    pred = evaluate(model, h[j, 16:43], c[j, 8:14], c[j, 50:56])
    v = np.loadtxt(f / "physical.csv", delimiter=",", skiprows=1)
    t = v[:, 1]
    xyz = v[:, 3:6]
    assert np.array_equal(t, h[v[:, 0].astype(int) - 1, 0])
    mask = t >= s["chain"]["ack"]
    result = dict(
        tag=f.name,
        first_hold_cycle=int(c[k, 86]),
        latched_rad=c[k, 8:14],
        measured_rad=c[k, 20:26],
        kp=c[k, 50:56],
        kd=c[k, 56:62],
        demand_error_nm=err,
        estimate=pred,
        predicted_mm=pred["eq"] - pred["base"],
        cycles=len(c) - k,
        tail_observed=s["steady"],
    )
    b = (t >= s["phases"]["B_hold"]) & (t < s["precheck"])
    ii = v[b, 0].astype(int) - 1
    result["B_arm_reference_rad"] = np.median(c[ii, 8:14], axis=0)
    result["B_arm_velocity_ref_rad_s"] = np.median(c[ii, 14:20], axis=0)
    result["B_arm_actual_rad"] = np.median(c[ii, 20:26], axis=0)
    target = np.array(row["target_mm"])
    pos = c[ii, 50:56] * (c[ii, 8:14] - h[ii, 121:127])
    vel = c[ii, 56:62] * (c[ii, 14:20] - h[ii, 139:145])
    result["B_pd_median_nm"] = np.median([pos, vel, c[ii, 44:50]], axis=1)
    result["B_ff_peak_nm"] = np.max(np.abs(c[ii, 68:74]))
    z = evaluate(model, h[ii[-1], 16:43], c[ii[-1], 8:14], c[ii[-1], 50:56])
    result["B_last_ref_fk_mm"] = z["rigid"] - target
    result["B_last_fk_mm"] = z["base"] - target
    assert np.allclose(z["base"] - target, row["gap_axis_mm"])
    if s["steady"]:
        x = xyz[mask][0]
        time_ms = (t[mask] - s["chain"]["ack"]) * 1000
        delta = xyz[mask] - x
        dist = np.linalg.norm(delta, axis=1)
        result.update(
            last_mm=xyz[-1],
            latent_error_mm=np.linalg.norm(pred["rigid"] - xyz[-1]),
            predicted_error_mm=np.linalg.norm(pred["eq"] - xyz[-1]),
            observed_delta_rad=h[-1, 35:41] - c[k, 8:14],
            max_q_error_rad=max(abs(h[-1, 35:41] - pred["q"])),
            arm_range=np.max(abs(h[sl, 35:41] - c[k, 8:14]), axis=0),
            first_exceeds_ms={str(d): time_ms[dist > d][0] for d in (10, 20, 30, 40, 50)},
            near_final_ms=time_ms[
                np.flatnonzero(np.linalg.norm(xyz[mask] - xyz[-1], axis=1) > 2)[-1] + 1
            ],
            first_after_ms=time_ms[0],
            last_after_ms=time_ms[-1],
        )
    return result


def main(o):
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    assert all(model.joint("x5_joint" + str(i + 1)).qposadr[0] == 19 + i for i in range(6))
    records = load(o / "geometry.json")
    result = []
    for z in records:
        if "frames" in z:
            (f,) = o.parent.glob("c*/" + z["tag"])
            a = evaluate_hold(model, f, z)
            result.append(a)
            print(
                z["tag"], a["cycles"], np.round(a["predicted_mm"], 2), a.get("predicted_error_mm")
            )
    (o / "equilibrium.json").write_text(
        json.dumps(result, allow_nan=False, indent=2, default=lambda x: x.tolist())
    )


if __name__ == "__main__":
    main(Path(os.environ["O"]))
