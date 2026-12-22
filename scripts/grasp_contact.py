"""Measure fixture forces on the original free coupon without an arm or lift."""

from pathlib import Path

import mujoco as mj
import numpy as np
from check_e005 import need, read
from check_finger_fixture import build
from grasp_screen import fresh
from handoff_data import BENCH, csvout

from rua.evaluation.record import write_json

PLAN = read(Path("configs/experiments/SYS0_R4_D.json"))


def forces(m, d):
    pads = [m.geom(k + "_surface").id for k in ("left", "right")]
    obj = m.geom("coupon_geom").id
    n = np.zeros(2)
    table = other = depth = 0.0
    count = 0
    for i, c in enumerate(d.contact):
        a, b = map(int, c.geom)
        wrench = np.empty(6)
        mj.mj_contactForce(m, d, i, wrench)
        if obj in (a, b):
            partner = b if a == obj else a
            if partner in pads:
                j = pads.index(partner)
                # Normal must point into the block from the correct face.
                dot = c.frame[1] * (-1 if j == 0 else 1) * (1 if a == partner else -1)
                if dot > 0.95:
                    n[j] += wrench[0]
                    count += 1
                else:
                    other += wrench[0]
                depth = max(depth, -c.dist)
            elif m.geom_type[partner] == mj.mjtGeom.mjGEOM_PLANE:
                table += wrench[0]
            else:
                other += wrench[0]
        elif a in pads or b in pads:
            other += wrench[0]
    return n[0], n[1], depth, table, other, count


def trial(case, offset):
    loaded = offset is not None
    m, h = build(True, loaded, offset=offset or 0)
    d = mj.MjData(m)
    start = 0.04 if loaded else 0
    if loaded:
        need(
            m.body("coupon").mass[0] == 0.05
            and np.all(m.body("coupon").inertia > 0)
            and abs(m.opt.gravity[2] + 9.81) < 1e-9,
            "coupon",
        )
    out = []
    for phase, target in [("open", 0.04), ("close", 0.012 if loaded else 0.003), ("release", 0.04)]:
        for tick in range(65):
            d.ctrl[:] = start + (target - start) * min(1.0, (tick + 1) / 50)
            for _ in range(10):
                mj.mj_step(m, d)
                mj.mj_forward(m, d)
                a, b, depth, desk, other, count = forces(m, d) if loaded else (0.0,) * 6
                pos = d.body("coupon").xpos if loaded else [None] * 3
                out.append(
                    dict(
                        case=case,
                        stage=phase,
                        t=d.time,
                        cmd=d.ctrl[0],
                        gap=np.linalg.norm(d.site("left_inner").xpos - d.site("right_inner").xpos),
                        left=a,
                        right=b,
                        depth=depth,
                        table=desk,
                        other=other,
                        contacts=count,
                        x=pos[0],
                        y=pos[1],
                        z=pos[2],
                        speed=max(abs(d.qvel[:2])),
                        actuator=max(abs(d.actuator_force)),
                        symmetry=abs(d.qpos[0] - d.qpos[1]),
                        low=min(d.qpos[:2]),
                        high=max(d.qpos[:2]),
                    )
                )
        start = target
    tail = out[1200:1300]
    noise = max(max(o["left"], o["right"]) for o in out[:650])
    release = max(max(o["left"], o["right"]) for o in out[-100:])
    bilateral = min(min(o["left"], o["right"]) for o in tail)
    slip = max(np.linalg.norm([o[k] - tail[0][k] for k in "xyz"]) for o in tail) if loaded else 0
    peak = max(o["depth"] for o in out)
    inherited = (
        out[649]["gap"] > 0.078
        and out[-1]["gap"] > 0.078
        and max(o["speed"] for o in out) < 0.1
        and max(o["actuator"] for o in out) <= 8
        and max(o["symmetry"] for o in out) < 0.001
        and all(0 <= o["low"] <= o["high"] <= 0.044 for o in out[9::10])
        and slip <= 0.002
    )
    ok = (
        inherited
        and noise < 0.01
        and not release
        and peak <= 0.002
        and max(o["other"] for o in out) == 0
        and (
            bilateral >= 0.31 and all(0.036 < o["gap"] < 0.042 for o in tail)
            if loaded
            else tail[-1]["gap"] < 0.009
        )
    )
    result = dict(
        case=case,
        sha=h,
        status="PASS" if ok else "FAIL",
        samples=len(out),
        noise=noise,
        opening=out[649]["gap"],
        gap=tail[-1]["gap"],
        bilateral_min=bilateral,
        depth=peak,
        slip=slip,
        table_mean=np.mean([o["table"] for o in tail]),
        residual=release,
        other=max(o["other"] for o in out),
        speed=max(o["speed"] for o in out),
        peak_N=max(o["actuator"] for o in out),
        symmetry=max(o["symmetry"] for o in out),
        inertia=m.body("coupon").inertia[0] if loaded else None,
        mu=m.geom("coupon_geom").friction[0] if loaded else None,
        lift="NOT_RUN",
    )
    return out, result


if __name__ == "__main__":
    out = fresh("forces")
    bench = read(BENCH / "result.json")
    need(len(bench["tests"]) == 9 and all(v["passed"] for v in bench["tests"]), "bench")
    write_json(
        out / "schedule.json", dict(cases=["empty", "center", "+4mm"], settings=PLAN, dt=0.002)
    )
    summary = []
    for case, offset in [("empty", None), ("center", 0.0), ("offset", 0.004)]:
        data, result = trial(case, offset)
        csvout(out / (case + ".csv"), data)
        print(result)
        summary.append(result)
    csvout(out / "contact.csv", summary)
