"""Two fixed R2 snapshots through the installed constraint and cost implementations."""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from check_e005 import need, read, sha
from handoff_data import csvout
from reach_backend import ROOT, WS
from run_home import BUILD, CACHE

from rua.evaluation.record import revision, run_dir, write_json
from rua.skills.feedback_reach import blend

KEYS = "dx dy dz qx qy qz collision_margin ee collision posture base effort box terminal terminal_base".split()
TASK = CACHE / BUILD / "share/go2_x5_ocs2/config/task_floating.info"
URDF = WS / "install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"


def margins(x, u):
    lo = np.array([-2.094, 0, 0, -1.671, -1.671, -2.094])
    hi = np.array([np.pi, 3.665, 3.24, 1.671, 1.671, 2.094])
    return dict(
        arm_margin=min(min(x[6:] - lo), min(hi - x[6:])),
        z_margin=min(x[2] - 0.35, 0.45 - x[2]),
        tilt_margin=min(0.30 - abs(x[4]), 0.15 - abs(x[5])),
        input_margin=min(
            np.array([0.6, 0.6, 0.2, 1, 0.4, 0.4, 5.5, 5.5, 5.5, 20, 20, 20]) - abs(u)
        ),
    )


def queries(s):
    y, b = np.array(s["selected"]), np.array(s["bridge"])
    t = y[4]
    r = s["target"]
    hold = [(b[74], r)]
    x = y[44:56]
    u = y[20:32]
    init = y[56:68]
    need(abs(y[7] - y[6] - 1) < 1e-7 and y[18] == 1 and b[83] == 1 and not y[68], "policy")
    yield "observed", b[44:56], u, hold
    yield "observed_self", b[44:56], u, [(t, s["fk_obs"])]
    yield "nominal", x, u, hold
    yield "nominal_self", x, u, [(t, s["fk_eval"])]
    yield "static", init, u * 0, hold
    yield "static_self", init, u * 0, [(t, s["zero_fk"])]
    # Same initial state, along actually selected input at this node.
    for label, direction in [("flow", u), ("J3", np.eye(12)[8]), ("z", np.eye(12)[2])]:
        for sign in (-1, 1):
            yield label + str(sign), x + direction * sign * 1e-6, u, hold
    a, b = (0.12, 0.23, 0.4, 0.0, 0.0, 0.0, 1.0), (0.32, -0.02, 0.52, 0.0, 0.6, 0.0, 0.8)
    v, w = (1.0, 0.0, 0.43, 0.8, 0.0, 0.0, 0.6), (0.0, 1.0, 0.41, 0.0, 0.0, 0.8, 0.6)
    for n in (1, 2):
        for dim in (7, 14):
            yield f"sentinel_{n}_{dim}", x, u, [(t - 1, (a + v)[:dim]), (t + 3, (b + w)[:dim])][:n]
    yield "expected_mid", x, u, [(t, blend(a, b, 0.25))]


def main(directory, exe, out):
    need(
        sha(Path("scripts/native/reach_cost.cpp")) == read(exe.parent / "build.json")["source"],
        "cost source",
    )
    manifest = dict(
        **revision(), task=sha(TASK), urdf=sha(URDF), binary=sha(exe), audit=directory.name
    )
    write_json(out / "manifest.json", manifest)
    expect = []
    with (out / "inputs.txt").open("x") as f:
        for label in ("revision", "stable"):
            s = read(directory / (label + ".json"))
            for name, x, u, goal in queries(s):
                expect.append((label, name, x, u))
                print(
                    s["selected"][4],
                    len(goal),
                    len(goal[0][1]),
                    *x,
                    *u,
                    *(v for tt, p in goal for v in (tt, *p)),
                    file=f,
                )
    with (
        (out / "inputs.txt").open() as inp,
        (out / "raw.log").open("x") as stdout,
        (out / "cost.log").open("x") as log,
    ):
        subprocess.run(
            [exe.resolve(), TASK, (out / "codegen").resolve(), URDF],
            env={
                **os.environ,
                "ROS_PACKAGE_PATH": str(WS / "install/share"),
                "AMENT_PREFIX_PATH": str(WS / "install"),
                "LD_LIBRARY_PATH": str(WS / "install/lib") + ":/opt/ros/jazzy/lib",
            },
            cwd=out,
            stdin=inp,
            stdout=stdout,
            stderr=log,
            timeout=120,
            check=True,
        )
    raw = [
        np.array(line.split()[1:], float)
        for line in (out / "raw.log").read_text().splitlines()
        if line.startswith("NODE ")
    ]
    totals = []
    node = []
    slopes = []
    for (label, k, x, u), v in zip(expect, raw, strict=True):
        need(np.all(np.isfinite(v)), "node")
        row = dict(snapshot=label, kind=k, **dict(zip(KEYS, v, strict=True)), **margins(x, u))
        node.append(dict(**row, running=sum(v[7:13])))
    csvout(out / "nodes.csv", node)
    for label in ("revision", "stable"):
        data = {r["kind"]: r for r in node if r["snapshot"] == label}
        s = read(directory / (label + ".json"))
        for key, fk in [("nominal", "fk_eval"), ("static", "zero_fk"), ("observed", "fk_obs")]:
            np.testing.assert_allclose(
                [data[key][k] for k in KEYS[:3]], np.subtract(s[fk][:3], s["target"][:3]), atol=1e-7
            )
            need(max(abs(data[key + "_self"][k]) for k in KEYS[:6]) < 1e-7, "FK self")
            need(abs(data[key]["base"]) < 1e-12, "7D base term")
        for n in (1, 2):
            lhs, rhs = [data[f"sentinel_{n}_{d}"] for d in (7, 14)]
            need(lhs["base"] == 0 and rhs["base"] > 0, "base sentinel")
            for k in KEYS[:6]:
                need(abs(lhs[k] - rhs[k]) < 1e-10, "dimension")
                if n == 2:
                    need(abs(lhs[k] - data["expected_mid"][k]) < 1e-10, "slerp")
        for tag in ("flow", "J3", "z"):
            slopes.append(
                dict(
                    snapshot=label,
                    axis=tag,
                    **{
                        k: (data[tag + "1"][k] - data[tag + "-1"][k]) / 2e-6
                        for k in (*KEYS, "running")
                    },
                )
            )
        v = data["static"]
        feasible = min(v[k] for k in v if k.endswith("margin")) >= 0
        cost = v["running"] + v["terminal"] + v["terminal_base"]
        totals.append(
            dict(
                snapshot=label,
                initial_feasible=feasible,
                selected_cost=s["selected"][9],
                static_cost=cost if feasible else None,
                delta_static=cost - s["selected"][9] if feasible else None,
                reported_sse=max(s["selected"][11:14]),
                stop="UNKNOWN",
                hot="UNKNOWN",
            )
        )
    csvout(out / "derivatives.csv", slopes)
    csvout(out / "comparison.csv", totals)
    print(totals)


if __name__ == "__main__":
    out = run_dir(ROOT, "nodes")
    print(out, flush=True)
    main(ROOT / "audit" / sys.argv[1], ROOT / "cost-build" / sys.argv[2] / "node", out)
