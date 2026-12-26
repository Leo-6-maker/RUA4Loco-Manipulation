"""Separate FK identities from hypotheses about forces and prediction. No live intervention."""

import os
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from forecast import scene
from paired import encode, lines, load, norm, obj

from rua.evaluation.r2 import table

sys.path.insert(0, str(Path(__file__).parents[1] / "r25"))
from equilibrium import evaluate_hold

o = Path(os.environ["O"])


def rot(ypr):
    a, b, c = ypr
    sy, sp, sr = np.sin([a, b, c])
    cy, cp, cr = np.cos([a, b, c])
    return np.array(
        [
            [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
            [-sp, cp * sr, cp * cr],
        ]
    )


def decompose(m, d):
    a, b = load(d)
    raw = np.fromfile(d / "plans.bin", dtype="<f8").reshape(-1, 73)
    plans = raw[:, 1:].reshape(-1, 6, 12)
    e = b[b[:, 24] > 0]
    assert np.array_equal(raw[:, 0], a[e[:, 0].astype(int), 1])
    np.testing.assert_array_equal(e[:, 5:11], plans[:, 2, 6:].astype("f"))
    np.testing.assert_array_equal(e[:, 11:17], (0.4 * plans[:, 5, 6:]).astype("f"))
    z = mj.MjData(m)
    rows = []
    for i in range(220, 956, 10):
        k = int(e[i, 0])
        target = e[i, 27:30] * 1e3
        p = a[k, 91:94] * 1e3
        obs, _, pi, _, end, dq = plans[i]
        z.qpos[:] = a[k - 1, 6:33]

        def local(q):
            z.qpos[19:25] = q
            mj.mj_fwdPosition(m, z)
            r = z.body("x5_base_link")
            return r.xmat.reshape(3, 3).T @ (z.site("x5_ee").xpos - r.xpos)

        def fk(q, r):
            return (q[:3] + rot(q[3:6]) @ r) * 1000

        measured = fk(obs, local(obs[6:]))
        offset = measured - p
        off = local(pi[6:])
        fixed = fk(obs, off)
        planned = fk(pi, off)
        terminal = fk(end, local(end[6:]))
        gap = p - target
        # Include a separate registration residual. No actuator attribution from FK alone.
        stack = np.array([-offset, measured - fixed, fixed - planned, planned - target])
        np.testing.assert_allclose(gap, stack.sum(0), atol=1e-8)
        future = plans[i + 30, 0]
        assert abs(raw[i + 30, 0] - raw[i, 0] - 0.15) < 1e-7
        rows.append(
            dict(
                t=raw[i, 0],
                gap=gap,
                axis=stack @ gap / norm(gap),
                terms=stack,
                terminal=terminal - target,
                mount150=(pi[:3] - obs[:3]) * 1000,
                mount_end=(end[:3] - obs[:3]) * 1000,
                moved150=(future[:3] - obs[:3]) * 1000,
                arm150=pi[6:] - obs[6:],
                arm_real150=future[6:] - obs[6:],
                cmd_vel=0.4 * dq[6:],
                actual_vel=a[k, 85:91],
                actuator=a[k, 118:124],
                future_error=a[k + 75, 91:94] * 1e3 - planned,
            )
        )
    return dict(
        samples=len(rows),
        mean={k: np.mean([r[k] for r in rows], axis=0) for k in rows[0]},
        max_registration=max(norm(r["terms"][0]) for r in rows),
        last=rows[-1],
        rows=rows,
    )


def native(m):
    f = o / "A1"
    s = obj(f / "score.json")
    assert s["qualified"] and s["chain_ok"] and not s["task_writes"] and not s["base_applied"]
    d = f / "runs" / s["run"]
    policies = [v[1][0] for t, k, v in lines(d / "ros.jsonl") if k == "policy_window"]
    assert len(set(map(tuple, policies))) == 1
    target = np.asarray(policies[-1][:3]) * 1000
    v = np.loadtxt(f / "physical.csv", delimiter=",", skiprows=1)
    mask = (v[:, 1] >= s["phases"]["B_hold"]) & (v[:, 1] < s["precheck"])
    gap = v[mask, 3:6] - target
    np.testing.assert_allclose(norm(gap), v[mask, 6])
    result = evaluate_hold(m, f, dict(target_mm=target, gap_axis_mm=gap[-1]))
    result.update(reset=policies[-1], rms=np.sqrt(np.mean(norm(gap) ** 2)), mean=gap.mean(0))
    c = table(d, "sim2")
    c = c[c[:, 3] == 10]
    h = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(len(c) + 1, 224))[1:]
    idx = v[mask, 0].astype(int) - 1
    q = mj.MjData(m)
    stacks = []
    for i, delta in zip(idx[::8], gap[::8], strict=True):
        q.qpos[:] = h[i, 16:43]
        q.qpos[19:25] = c[i, 8:14]
        mj.mj_fwdPosition(m, q)
        fixed = q.site("x5_ee").xpos * 1000 - target
        stacks.append(
            [
                norm(delta),
                norm(fixed),
                (delta - fixed) @ delta / norm(delta),
                fixed @ delta / norm(delta),
            ]
        )
    result["actual_rigid_armproj_remaining"] = np.mean(stacks, 0)
    return result


if __name__ == "__main__":
    m = scene()
    r = native(m)
    print("native", r["mean"], r["actual_rigid_armproj_remaining"], r["predicted_error_mm"])
    z = {"A1": r}
    for name in ("N", "I", "P", "R7_28", "R14_28"):
        z[name] = decompose(m, o / "lab" / name)
        t = z[name]["mean"]
        print(name, z[name]["max_registration"], t["gap"], t["axis"], t["mount150"], t["moved150"])
    (o / "factors.json").write_text(encode(z))
