"""Standalone, label-blind measurement of fingers. No imports from the Harness.

stdin-like projection: (simulation clock, qpos[27], qvel[2], actuator force[2],
support bits, pad contacts). Row zero is the last pre-command measurement.
The remaining rows end before the shared cutoff. No sensor claims or verdicts.
"""

import sys
from pathlib import Path

import mujoco as mj
import numpy as np


def periods(t, valid):
    """Return uninterrupted measured spans and fully sampled 2 ms spans."""
    if not (len(t) == len(valid) and len(t) and np.isfinite(t).all()):
        raise ValueError("invalid timeline")
    dt = np.diff(t, prepend=t[0])
    if np.any(dt < 0):
        raise ValueError("retrograde")
    n = np.arange(len(t))
    onset = np.maximum.accumulate(
        np.where(~valid | ~np.r_[False, valid[:-1]] | (dt > 0.020000001), n, 0)
    )
    tick_break = (dt > 1e-9) & (abs(dt - 0.002) > 1e-9)
    strict = np.maximum.accumulate(np.where(tick_break, n, onset))
    steps = np.cumsum(dt > 1e-9)
    # At least 101 distinct states (100 intervals), not 100 frames.
    return t - t[onset], steps - steps[strict]


def follow(t, inside):
    """No crossing into a subsequent command. A negative event precedes censoring."""
    verdicts = np.full(len(t), -1, dtype=int)
    for i, ts in enumerate(t):
        if not inside[i]:
            verdicts[i] = 0
            continue
        for j in range(i + 1, len(t)):
            if t[j] - t[j - 1] > 0.020000001:
                break
            # A later violation just outside the fixed horizon gives no bracket.
            if not inside[j]:
                if t[j] - ts <= 0.100000001:
                    verdicts[i] = 0
                break
            if t[j] - ts >= 0.099999999:
                verdicts[i] = 1
                break
    return verdicts


def score(model, states, goal_mm):
    if model.nq != 27 or model.nv != 26 or model.nu != 20 or model.opt.timestep != 0.002:
        raise ValueError("unregistered physical model")
    if [int(model.jnt_qposadr[model.joint(n).id]) for n in ("gripper_joint", "joint8")] != [25, 26]:
        raise ValueError("mapping")
    if (
        states.ndim != 2
        or states.shape[1] != 34
        or len(states) < 2
        or not np.isfinite(states).all()
    ):
        raise ValueError("bad projection")
    if goal_mm not in (3, 40):
        raise ValueError("unregistered goal")
    t = states[:, 0]
    q = states[:, 1:28]
    if not np.allclose(np.linalg.norm(q[:, 3:7], axis=1), 1, rtol=0, atol=1e-5):
        raise ValueError("base rotation")
    d = mj.MjData(model)
    gap = []
    for state in q:
        # Temporary evaluation data only. Neither mj_step nor a connection to the simulator.
        d.qpos[:] = state
        mj.mj_fwdPosition(model, d)
        gap.append(1000 * np.linalg.norm(d.site("left_inner").xpos - d.site("right_inner").xpos))
    gap = np.array(gap)
    sides = q[:, 25:] * 1000
    v = np.max(abs(states[:, 28:30]), axis=1)
    force = np.max(abs(states[:, 30:32]), axis=1)
    symmetric = abs(sides[:, 1] - sides[:, 0]) < 1
    quiet = (states[:, 32] == 15) & (states[:, 33] == 0) & (force <= 8) & (v < 0.1)
    open_goal = goal_mm == 40
    within = (np.abs(gap - (81.048 if open_goal else 7.048)) <= 2) & (
        (gap > 78) if open_goal else (gap < 9)
    )
    both = (abs(sides - goal_mm) <= 2).all(axis=1)
    excursion = (sides - sides[0]) * (1 if open_goal else -1)
    valid = within & both & symmetric & quiet & (excursion > 30).all(axis=1)
    dwell, exact = periods(t, valid)
    return dict(
        sim=t,
        gap_mm=gap,
        left_mm=sides[:, 0],
        right_mm=sides[:, 1],
        within=within,
        valid=valid,
        per_side_mm=excursion,
        min_side_mm=excursion.min(axis=1),
        sampled_ms=dwell * 1000,
        intervals=exact,
        follow=follow(t, within),
        load_ok=quiet,
        peak_speed=v,
        peak_effort=force,
    )


def main(source, scene, dest):
    if dest.exists():
        raise FileExistsError(dest)
    with np.load(source, allow_pickle=False) as data:
        if sorted(data.files) != ["goal_mm", "states"]:
            raise ValueError("forbidden information")
        trace = score(mj.MjModel.from_xml_path(str(scene)), data["states"], data["goal_mm"].item())
    with dest.open("xb") as out:
        np.savez(out, **trace)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
