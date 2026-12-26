"""Conditional all-configuration clearance from kinematics. Never grants execution."""

import itertools
import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np

# World yaw and horizontal translation are unrestricted.

LOW = np.array(
    [
        0.275,
        0.54,
        -1.30,
        -0.29,
        0.65,
        -1.48,
        0.14,
        0.78,
        -1.44,
        -0.37,
        0.75,
        -1.375,
        -0.04,
        -0.02,
        -0.02,
        -0.18,
        -0.04,
        -0.04,
        -0.00035,
        -0.00035,
    ]
)
HIGH = np.array(
    [
        0.33,
        0.62,
        -1.23,
        -0.24,
        0.73,
        -1.405,
        0.22,
        0.85,
        -1.36,
        -0.27,
        0.83,
        -1.25,
        0.04,
        0.70,
        0.31,
        0.27,
        0.05,
        0.05,
        0.00035,
        0.00035,
    ]
)
Z = 0.310
TILT = 0.05
FOLD = (0.01, 0.44)
PAD = 1e-7


def domain(q, w):
    """Euler step interpolation uses the *new* angular velocity; include both endpoints."""
    assert q.shape[1] == 27 and w.shape == (len(q), 3) and len(q)
    if not (
        np.isfinite(q).all()
        and np.isfinite(w).all()
        and np.max(abs(np.linalg.norm(q[:, 3:7], axis=1) - 1)) < 1e-9
    ):
        raise ValueError("invalid state")
    tilt = 2 * np.arcsin(np.minimum(1, np.linalg.norm(q[:, 4:6], axis=1)))
    z = q[:, 2].min()
    cap = max(
        tilt.max(),
        (np.maximum(tilt[1:], tilt[:-1]) + 0.001 * np.linalg.norm(w[1:], axis=1)).max(initial=0),
    )
    lo = q[:, 7:].min(0)
    hi = q[:, 7:].max(0)
    outside = [f"joint_{j + 1}" for j in np.flatnonzero((lo < LOW) | (hi > HIGH))]
    fold = q[:, 20] - q[:, 21] - q[:, 22]
    if fold.min() < FOLD[0] or fold.max() > FOLD[1]:
        outside.append("fold")
    if cap > TILT:
        outside.append("tilt")
    if z < Z:
        outside.append("z")
    return dict(
        z=float(z),
        tilt=float(cap),
        pad_sum=float(q[:, 25:27].sum(1).min()),
        outside=outside,
        lo=lo.tolist(),
        hi=hi.tolist(),
    )


def forbidden(m):
    assert (
        not m.npair
        and not m.opt.disableflags
        and not np.any(m.jnt_pos)
        and (m.body_jntnum <= 1).all()
    )
    assert m.opt.integrator == 0 and m.opt.timestep == 0.002
    assert list(m.jnt_type) == [0] + [3] * 18 + [2, 2] and not m.geom_gap.any()
    exclusions = {tuple(sorted(divmod(int(n), 65536))) for n in m.exclude_signature}
    for i, j in itertools.combinations(range(m.ngeom), 2):
        if not (
            m.geom_contype[i] & m.geom_conaffinity[j] or m.geom_contype[j] & m.geom_conaffinity[i]
        ):
            continue
        a, b = m.geom_bodyid[[i, j]]
        x, y = m.body_weldid[[a, b]]
        if x == y or tuple(sorted([a, b])) in exclusions:
            continue
        if (
            x
            and y
            and (m.body_weldid[m.body_parentid[x]] == y or m.body_weldid[m.body_parentid[y]] == x)
        ):
            continue
        if i == 0 and m.geom(j).name in ("FL", "FR", "RL", "RR"):
            continue
        yield (i, j, float(m.geom_margin[i] + m.geom_margin[j]))


def support(m, d, g, n):
    """Support about the center along a world unit axis."""
    a, b, c = np.abs(d.geom_xmat[g].reshape(3, 3).T @ n)
    r, h, depth = m.geom_size[g]
    return {2: r, 3: r + h * c, 5: r * np.hypot(a, b) + h * c, 6: r * a + h * b + depth * c}[
        int(m.geom_type[g])
    ]


def chain(m, g):
    path = set()
    b = m.geom_bodyid[g]
    while b:
        if m.body_jntnum[b] and m.body_jntadr[b] > 0:
            path.add(int(m.body_jntadr[b]))
        b = m.body_parentid[b]
    return path


def center_bound(m, d, i, j):
    diff = d.geom_xpos[j] - d.geom_xpos[i]
    if i == 0:
        n = np.array([0.0, 0.0, 1.0])
        return diff[2] - support(m, d, j, n), n
    # GJK result supplies a direction only. Certify by the actual primitive supports.
    line = np.zeros(6)
    mj.mj_geomDistance(m, d, i, j, 10, line)
    axes = [line[3:] - line[:3], diff]
    if (i, j) == (70, 72):
        axes.append(d.xaxis[19])
    best = -np.inf
    for ray in axes:
        size = np.linalg.norm(ray)
        if not np.isfinite(size) or size < 1e-12:
            continue
        n = ray / size
        gap = abs(n @ diff) - support(m, d, i, n) - support(m, d, j, n)
        if gap > best:
            best, axis = gap, n
    return best, axis


def certify(m, i, j, margin):
    # Self-pairs are expressed in their common ancestor. Perturb each branch
    # from proximal to distal, so all lower levers are still nominal up to rigid motion.
    d = mj.MjData(m)
    a, b = chain(m, i), chain(m, j)
    active = {k: i if k in a else j for k in sorted(a ^ b)}
    todo = [(LOW, HIGH, "")]
    leaves = []
    while todo:
        lo, hi, path = todo.pop()
        if {14, 15, 16} <= active.keys() and (
            lo[13] - hi[14] - hi[15] > FOLD[1] + 1e-10 or hi[13] - lo[14] - lo[15] < FOLD[0] - 1e-10
        ):
            continue
        d.qpos[:7] = [0, 0, Z, 1, 0, 0, 0]
        d.qpos[7:] = (lo + hi) * 0.5
        mj.mj_fwdPosition(m, d)
        gap, axis = center_bound(m, d, i, j)
        cost = {}
        for k, g in active.items():
            v = d.geom_xpos[g] - d.xanchor[k]
            rho = 1.0 if k > 18 else np.linalg.norm(np.cross(v, d.xaxis[k])) + m.geom_rbound[g]
            cost[k] = (hi[k - 1] - lo[k - 1]) * 0.5 * rho
        tilt = 0.0
        if not i:
            r = d.geom_xpos[j] - d.qpos[:3]
            tilt = (
                np.linalg.norm(r[:2]) * np.sin(TILT)
                + abs(r[2]) * (1 - np.cos(TILT))
                + m.geom_rbound[j] * TILT
            )
        lower = gap - margin - PAD - tilt - sum(cost.values())
        if (
            lower < 0.0003
            and gap - margin - PAD > tilt + 0.0003
            and len(path) < 30
            and len(leaves) < 4000
            and cost
        ):
            k = max(cost, key=cost.get) - 1
            left, right = hi.copy(), lo.copy()
            left[k] = right[k] = (hi[k] + lo[k]) / 2
            todo.extend([(lo, left, path + "L"), (right, hi, path + "R")])
            continue
        leaves.append(
            dict(path=path, lower=lower, axis=axis.tolist(), nominal=gap, tilt=tilt, charges=cost)
        )
    return dict(i=i, j=j, margin=margin, lower=min(r["lower"] for r in leaves), leaves=leaves)


def missing(pairs, terms):
    absent = [name for name, v in terms.items() if v is not True]
    if len({(r["i"], r["j"]) for r in pairs}) != 403 or not all(
        np.isfinite(r["lower"]) and r["lower"] > 0 for r in pairs
    ):
        absent.append("strict_clearance")
    return absent


def segment_gap(p, a, q, b):
    """Segments p+s*a, q+t*b for -1<=s,t<=1, endpoints and interior."""
    delta = p - q
    candidates = []
    for r in [-1, 1]:
        candidates.append((r, np.clip((delta + r * a) @ b / (b @ b), -1, 1)))
        candidates.append((np.clip((r * b - delta) @ a / (a @ a), -1, 1), r))
    s, t = np.linalg.lstsq(np.column_stack([a, -b]), -delta, rcond=None)[0]
    if max(abs(s), abs(t)) <= 1:
        candidates.append((s, t))
    return min(float(np.linalg.norm(delta + s * a - t * b)) for s, t in candidates)


def main():
    from forecast import scene

    m = scene()
    active = list(forbidden(m))
    assert len(active) == 403 and np.array_equal(
        active, np.loadtxt(Path(os.environ["P29"]) / "distances/pairs.txt")
    )
    rows = [certify(m, *p) for p in active]
    out = Path(os.environ["O"]) / "proof.json"
    out.write_text(
        json.dumps(
            dict(fold=FOLD, lo=LOW.tolist(), hi=HIGH.tolist(), z=Z, tilt=TILT, pad=PAD, pairs=rows),
            allow_nan=False,
        )
    )
    print(sum(r["lower"] > 0 for r in rows), sum(len(r["leaves"]) for r in rows))
    print(
        [
            (r["i"], r["j"], round(1000 * r["lower"], 4), len(r["leaves"]))
            for r in sorted(rows, key=lambda u: u["lower"])[:12]
        ]
    )


if __name__ == "__main__":
    main()
