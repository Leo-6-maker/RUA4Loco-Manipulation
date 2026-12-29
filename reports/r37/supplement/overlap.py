"""Static oriented-box separating-axis tests at *recorded* poses.

A signed maximum projected separation, not Euclidean distance and not a force.
"""

import numpy as np

from research.r36_j1_results.review.geometry import rot
from research.r37.records import check


def separation(center, rotation, half, other, orientation, size):
    """All inputs are world poses except the local half-sizes. Return millimetres."""
    a, b = rotation.transpose(0, 2, 1), orientation.transpose(0, 2, 1)
    c = np.cross(a[:, :, None, :], b[:, None, :, :]).reshape(len(a), 9, 3)
    axes = np.concatenate([a, b, c], axis=1)
    length = np.linalg.norm(axes, axis=-1)
    good = length > 1e-10
    axes = axes / np.where(good, length, 1)[:, :, None]
    gap = np.abs(np.einsum("ijk,ik->ij", axes, other - center))
    gap -= abs(axes @ rotation) @ half
    gap -= abs(axes @ orientation) @ size
    return 1000 * np.max(np.where(good, gap, -np.inf), axis=1)


def geometry(geom, s, exposure):
    _, a, b, _, _ = exposure
    k = np.arange(a, b)
    cube = s[k, 49:52]
    rc = np.array([rot(q) for q in s[k, 52:56]])
    box = np.array([0.018, 0.018, 0.022])
    tcp = s[k + 1, 15:18]
    rp = s[k + 1, 18:27].reshape(-1, 3, 3)
    check(a > 1 and b < len(s) and np.max(abs(np.linalg.det(rp) - 1)) < 1e-10, "site clock")
    # pose k and finger k are stored in different rows.
    out = {
        "site_z_minus_cube_mm": 1000 * (tcp[:, 2] - cube[:, 2]),
        "site_y_minus_cube_mm": 1000 * (tcp[:, 1] - cube[:, 1]),
    }
    for j, (offset, axis, size) in enumerate(geom.pads):
        local = offset + axis * s[k - 1, 45 + j, None]
        center = tcp + np.einsum("ijk,ik->ij", rp, local)
        key = ["left", "right"][j]
        out[key + "_sep_mm"] = separation(cube, rc, box, center, rp, size)
        out[key + "_vertical_gap_mm"] = 1000 * (
            center[:, 2] - abs(rp[:, 2, :]) @ size - cube[:, 2] - abs(rc[:, 2, :]) @ box
        )
    for t in ("a", "b"):
        lo, hi = geom.tables[t]
        pos = np.broadcast_to((lo + hi) / 2, cube.shape)
        rt = np.broadcast_to(np.eye(3), rc.shape)
        out[t + "_sep_mm"] = separation(cube, rc, box, pos, rt, (hi - lo) / 2)
    out["floor_sep_mm"] = 1000 * (cube[:, 2] - abs(rc[:, 2, :]) @ box)
    return out
