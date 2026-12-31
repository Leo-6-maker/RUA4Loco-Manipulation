"""V order 17. Read-only check of motion, geometry and typed protection.

No attempted reconstruction of the missing alarm step, force or counterfactual.
"""

import argparse
from pathlib import Path

import numpy as np

from research.r36_j1_results.measure import states
from research.r36_j1_results.review.geometry import axis_angle, rot, seg, vec

from . import island
from .contact import capsule, panel, setup
from .pickup import gap
from .records import REPORT, check, csvfile, data, rows, save, sha


def endpoint_chain(g, s, j):
    """Measured position of the link6 distal centreline point."""
    base = s[j - 1, 8:15]
    a, end, r = g.capsules[6]
    P = rot(base[3:])
    R = s[j, 18:27].reshape(3, 3)
    base_site = s[j, 15:18] - R @ g.site
    box = g.tables["a"]
    d, t = seg(base_site + R @ a, base_site + R @ end, box)
    target = base_site + R @ end
    check(
        abs(t - 1) < 1e-9
        and target[2] > box[1][2]
        and abs(np.linalg.norm(target - np.clip(target, *box)) - d) < 1e-10,
        "closest point changed",
    )
    transform = [P] + [
        axis_angle(vec(link.find("joint"), "axis"), joint)
        for link, joint in zip(g.links[1:], s[j, 27:33], strict=True)
    ]
    positions = [end]
    for i in range(6, 0, -1):
        positions.append(vec(g.links[i]) + transform[i] @ positions[-1])
    positions[-1] = positions[-1] + vec(g.links[0])
    points = positions[::-1]
    check(np.linalg.norm(target - base[:3] - P @ points[0]) < 1e-10, "inconsistent chain")
    return base[2], transform, points, 1000 * (d - r), 1000 * (d - target[2] + box[1][2])


def parts(g, s, ori, start, stop):
    """Exact symmetric product identity for each link, not a force attribution."""
    z0, a0, u0, d0, e0 = endpoint_chain(g, s, ori + start // 2)
    z1, a1, u1, d1, e1 = endpoint_chain(g, s, ori + stop // 2)
    terms = {"edge_mm": float(e1 - e0), "height_mm": float(1000 * (z1 - z0))}
    direction = np.array([0, 0, 1000.0])
    for i, (r0, r1, p0, p1) in enumerate(zip(a0, a1, u0, u1, strict=True)):
        key = f"joint{i}_mm" if i else "attitude_mm"
        terms[key] = float(direction @ (r1 - r0) @ ((p1 + p0) / 2))
        direction = direction @ ((r1 + r0) / 2)
    residual = d1 - d0 - sum(terms.values())
    check(abs(residual) < 1e-8, "nonadditive height split")
    return dict(
        start_ms=start,
        end_ms=stop,
        from_mm=d0,
        to_mm=d1,
        delta_mm=d1 - d0,
        **terms,
        arm_mm=sum(terms[f"joint{i}_mm"] for i in range(1, 7)),
        error_mm=residual,
    )


def receipts(p, record):
    terminal = record["terminal"]
    safety = data(p / "settlement.json")
    publish, seen, restart = [data(p / (n + ".json")) for n in ("published", "caller", "recovered")]
    check(
        publish["commit"] == sha(p / "settlement.json")
        and seen["publication"] == sha(p / "published.json")
        and publish["result"] == seen["result"] == restart["result"]
        and publish["result"] == {k: safety[k] for k in publish["result"]}
        and safety["status"] == "safety"
        and safety["reason"] == "protection"
        and safety["claim_tick"] is None
        and not safety["effect_verified"],
        "alarm settlement",
    )
    wire = record["sent"]
    rx = rows(p / "events.csv")
    check(
        rx[-3]["event"] == "submit"
        and rx[-2]["event"] == "grip"
        and int(rx[-3]["id"]) == terminal["active_id"] == 1009
        and rx[-2]["id"] == "1010"
        and rx[-1]["event"] == "safety_stop:table_collision"
        and int(rx[-1]["step"]) == terminal["step"] == 8885
        and terminal["kind"] == "native_protection"
        and terminal["tick"] == 613,
        "alarm provenance",
    )
    last = max(v["end_ns"] for v in wire.values())
    check(
        len(wire) == 10
        and last
        == wire["1010"]["end_ns"]
        < int(rx[-2]["mono_ns"])
        < int(rx[-1]["mono_ns"])
        <= terminal["packet_ns"]
        <= terminal["arrival_ns"]
        <= terminal["visible_ns"]
        < publish["ns"]
        < restart["ns"]
        < seen["ns"],
        "write or delivery ordering",
    )
    causal = data(p / "causal.json")["controls"]
    check(
        causal["fields_verified"] and len(causal["first_drive"]) == len(wire),
        "missing drive report",
    )
    return dict(
        status=safety["status"],
        reason=safety["reason"],
        effect_verified=False,
        claim_tick=None,
        caller=True,
        recovered=True,
        writes=len(wire),
        post_alarm_writes=0,
        published_to_readback_wall_ms=(restart["ns"] - publish["ns"]) * 1e-6,
        readback_to_receipt_wall_ms=(seen["ns"] - restart["ns"]) * 1e-6,
        last_write_to_alarm_wall_ms=(terminal["packet_ns"] - last) * 1e-6,
        last_four=causal["first_drive"][-4:],
        alarm={k: terminal[k] for k in ("step", "tick", "active_id", "kind")},
        publication_sha256=sha(p / "published.json"),
        settlement_sha256=sha(p / "settlement.json"),
        caller_sha256=sha(p / "caller.json"),
        recovered_sha256=sha(p / "recovered.json"),
    )


def detail(g, h, p, s, ori):
    # Explicitly preserve both clocks. Site, velocity sensor and contact
    # classification are at saved row j, centre/quat at j-1, jaw position j-2.
    # Servo actions are separate and refer to row j on the actuation clock.
    raw = np.fromfile(p / "ticks.bin", dtype="<f8").reshape(-1, 24)
    active = raw[raw[:, 0] >= ori + 2800]
    k = active[:, 0].astype(int)
    check(
        k[0] == 8620
        and k[-1] == 8882
        and np.array_equal(s[k, 3], active[:, 2])
        and np.all(np.diff(active[:, 2]) == 1)
        and np.all(active[:, 3] > 0)
        and np.all(s[k, 2] == 2)
        and np.all(active[:, 6:12] == active[0, 6:12])
        and abs(active[0, 8] - s[ori, 1] - 6.05) < 1e-8,
        "trajectory or bridge changed",
    )
    error = active[:, 12:24].astype("<f4").astype("<f8") - s[k, 27:39]
    desired = error[:, :6] * [40, 70, 70, 25, 25, 25] + error[:, 6:] * [3, 15, 15, 2, 2, 2]
    bounds = np.array([27, 27, 27, 7, 7, 7])
    delta = abs(np.clip(desired, -bounds, bounds) - s[k, 39:45])
    check(delta.max() < 1e-8, "PD mismatch")
    after = k >= ori + 3025
    counts = dict(
        bridge_steps=int(after.sum()),
        mpc_initial_times=len(np.unique(active[after, 5])),
        first_mpc_ms=round(1000 * (active[after, 5].min() - s[ori, 1])),
        last_mpc_ms=round(1000 * (active[after, 5].max() - s[ori, 1])),
        rl_updates=int(np.diff(active[:, 4], prepend=active[0, 4])[after].sum()),
        max_arm_residual_Nm=float(delta.max()),
        post_end_saturations=int((abs(desired[after]) > bounds).sum()),
        end_position_mm=(1000 * active[0, 9:12]).tolist(),
        reference_knots=int(active[0, 6]),
    )
    idx = np.arange(ori + 2800, len(s))
    _, o, r = panel(g, s, idx, -1, h)
    tip = o + r @ (g.capsules[6][1] - g.site)
    residual = tip - np.clip(tip, -h, h)
    normal = residual / np.linalg.norm(residual, axis=1)[:, None]
    z, is_tip = capsule(g, o, r, h)
    check(
        is_tip.all()
        and (s[idx, 59] == 0).all()
        and (s[idx, 61] == 1).all()
        and (s[idx, 7] == 0).all(),
        "contact assumptions",
    )
    w = gap(g, s[idx])
    stamps = []
    for i, j in enumerate(idx):
        t = 2 * int(j - ori)
        if t < 6000 and t % 20:
            continue
        a = np.searchsorted(k, j, side="right") - 1
        stamps.append(
            dict(
                ms=t,
                k=int(j),
                tcp_mm=1000 * s[j, 17],
                wrist_mm=w[i],
                cube_gap_mm=z[i],
                wrist_x_cube_mm=1000 * tip[i, 0],
                wrist_z_cube_mm=1000 * tip[i, 2],
                local_dir_z=normal[i, 2],
                cube_z_mm=1000 * s[j - 1, 51],
                pad=int(s[j, 59]),
                table=int(s[j, 61]),
                jaw_mm=1000 * s[j - 2, 45:47].mean(),
                tip_vz_mm_s=500000 * (s[j, 17] - s[j - 1, 17]),
                q4_rad=s[j, 30],
                dq4_rad_s=s[j, 36],
                bridge_ms=int(k[a] - ori) * 2,
                mpc_ms=round(1000 * (active[a, 5] - s[ori, 1])),
                q4_target_rad=active[a, 15],
                dq4_target_rad_s=active[a, 21],
                effort4_Nm=s[j, 42],
                jaw_force_N=s[j, 47:49].mean(),
                jaw_post_mm=1000 * s[j, 45:47].mean(),
            )
        )
    check(stamps[-1]["k"] == 8884 and stamps[-1]["ms"] == 6128, "missing last valid frame")
    return counts, stamps


def recount(output, report):
    root = island.target("V")
    check(sha(root / "batch-seal.json") == data(report / "V/stage.json")["batch"], "V batch")
    files = data(root / "batch-seal.json")["files"]
    check(sha(root / "assigned.json") == files["assigned.json"], "changed assignment")
    row = data(root / "assigned.json")[16]
    p = root / row["run_id"]
    for n in (
        "states.bin",
        "ticks.bin",
        "events.csv",
        "record.json",
        "settlement.json",
        "caller.json",
        "published.json",
        "recovered.json",
        "causal.json",
    ):
        check(sha(p / n) == files[p.name + "/" + n], "mismatched V17 source")
    s = states(p)
    g, h = setup()
    origin = row["origin_step"]
    settlement = receipts(p, data(p / "record.json"))
    report, raw = detail(g, h, p, s, origin)
    windows = [
        (5600, 6050),
        (6030, 6050),
        (6050, 6056),
        (6056, 6080),
        (6080, 6128),
        (6050, 6128),
        (6056, 6128),
    ]
    split = [parts(g, s, origin, j, k) for j, k in windows]
    output.mkdir(parents=True, exist_ok=False)
    csvfile(output / "motion.csv", raw)
    csvfile(output / "height.csv", split)
    save(output / "events.json", dict(episode="V-17", receipt=settlement, bridge=report))
    print(settlement["status"], report)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--reports", type=Path, default=REPORT)
    args = ap.parse_args()
    recount(args.dest, args.reports)
