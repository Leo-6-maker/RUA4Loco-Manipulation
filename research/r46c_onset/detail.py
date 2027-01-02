"""Selected historical V only. Independently inspect the old pose, contact clock and impact."""

import argparse
import csv
import math
from pathlib import Path

from research.r46c.archives import digest, load, require, save
from research.r46c.dynamics import local as body
from research.r46c.motion import rotation
from research.r46c.onset import STATE, TICK, read_at, step
from research.r46c.targets import imu, mapped

from .mechanism import land, local, mx
from .recount import OUT, rows
from .sources import g2_rows


def mat(r):
    return tuple(tuple(r[18 + i * 3 : 21 + i * 3]) for i in range(3))


def angle(rot, now):
    trace = sum(
        x * y for row1, row2 in zip(rot, now, strict=True) for x, y in zip(row1, row2, strict=True)
    )
    return math.degrees(math.acos(max(-1, min(1, (trace - 1) / 2))))


def yaw(rot, theta):
    c, s = math.cos(theta), math.sin(theta)
    return tuple(
        tuple(f(a, b) for a, b in zip(rot[0], rot[1], strict=True))
        for f in (lambda x, y: c * x - s * y, lambda x, y: s * x + c * y)
    ) + (rot[2],)


def analyze(d, k, drive):
    require(digest(d / "targets.csv") == load(d / "hashes.json")["targets.csv"], "pose file")
    with (d / "ticks.bin").open("rb") as t:
        prior, rx, mid, new = [read_at(t, TICK, i) for i in range(drive - 1, drive + 3)]
    require(
        prior[6:12] == rx[6:12] == mid[6:12]
        and prior[6] == 51
        and new[6] == 1
        and step(drive) == k
        and all(abs(new[j] - (k + 5) * 0.002) < 1e-7 for j in (5, 7, 8)),
        "reference chronology",
    )
    with (d / "targets.csv").open() as fp:
        goals = [r for r in csv.DictReader(fp) if abs(float(r["time"]) - prior[8]) < 1e-7]
    require(len(goals) == 1, "old pose")
    goal = goals[0]
    require(tuple(float(goal[x]) for x in ("x", "y", "z")) == prior[9:12], "prior goal")
    pose = rotation([float(goal[x]) for x in ("qw", "qx", "qy", "qz")])
    with (d / "states.bin").open("rb") as fp:
        earlier = read_at(fp, STATE, k - 1)
        w = [read_at(fp, STATE, i) for i in range(k, k + 1001)]
    xy, alpha = imu(earlier)
    _, beta = imu(w[4])
    desired = yaw(mat(w[0]), beta - alpha)
    x, y = (a - b for a, b in zip(prior[9:11], xy[:2], strict=True))
    forward = math.cos(alpha) * x + math.sin(alpha) * y
    lateral = -math.sin(alpha) * x + math.cos(alpha) * y
    xyz, _, _ = mapped(earlier, w[4], prior[9:12])
    result = dict(
        forward_mm=1000 * forward,
        lateral_mm=1000 * lateral,
        x_pred=xyz[0],
        y_pred=xyz[1],
        z_pred=xyz[2],
        numerical_error_nm=1e9 * math.dist(xyz, new[9:12]),
        end_before_rx_ms=1000 * (0.002 * k - prior[8]),
        reset_angle_deg=angle(pose, desired),
        angle_to_measured_deg=angle(pose, mat(w[0])),
        measured_10_deg=angle(mat(w[0]), mat(w[5])),
        measured_50_deg=angle(mat(w[0]), mat(w[25])),
        measured_100_deg=angle(mat(w[0]), mat(w[50])),
    )
    out = local(w)
    if out.get("residual") is not None:
        b = out["tap_ms"] // 2
        a = out["off_ms"] // 2
        pre = w[b - 1]
        residual = mx(pre) - mx(w[a]) - w[a][56] * (b - 1 - a) * 2
        # Decomposition of net x travel from receipt to first support.
        result.update(
            max_dvx_pre=max(abs(1000 * (r[56] - w[a][56])) for r in w[a:b]),
            integrated_error=mx(w[b]) - mx(w[a]) - 2 * sum(r[56] for r in w[a + 1 : b + 1]),
            local_delta100=1000 * math.dist(body(w[0], w[1]), body(w[50], w[51])),
            local_delta_off=1000 * math.dist(body(w[0], w[1]), body(w[a], w[a + 1])),
            wrist_deg_off=angle(mat(w[0]), mat(w[a])),
            pre_tap_mx=mx(pre),
            pre_tap_vx=1000 * pre[56],
            dv_tap=1000 * (w[b][56] - pre[56]),
            pre_tilt=land(pre)["tilt_deg"],
            pre_near_tip=land(pre)["near_tip"],
            residual_pre=residual,
            pre_off_vx=1000 * w[a - 1][56],
            post_off_vx=1000 * w[a + 1][56],
            off_position_change=mx(w[a]) - mx(w[0]),
            pre_to_tap=mx(w[b]) - mx(pre),
            tip_cross_ms=next(
                (2 * j for j, row in enumerate(w[: b + 1]) if land(row)["near_tip"] < 0), None
            ),
            center_cross_ms=next((2 * j for j, row in enumerate(w) if mx(row) < 0), None),
            before_wrench=int(b < 210),
        )
    return result, out


def run(root, dest):
    clocks = rows(OUT / "v_clock.csv")
    finish = {
        r["block"]: r
        for r in rows(OUT.parent / "r46c" / "finish.csv")
        if r["cohort"] == "r44G2" and r["arm"] == "V"
    }
    out = []
    for c, (key, d, _, h, _) in zip(clocks, g2_rows(root), strict=True):
        require(
            h == c["seal"] and key["block"] == c["block"] and c["sl_ms"] == c["accepted_ms"],
            "archive",
        )
        result, obs = analyze(d, int(c["receipt_k"]), int(c["drive_index"]))
        result.update({n: finish[key["block"]][n] for n in ("at42", "exit42", "J", "stage_loss")})
        out.append(dict(block=key["block"], **result, **obs))
    save(dest / "panel_v.csv", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("dest", type=Path)
    a = p.parse_args()
    run(a.root, a.dest)
