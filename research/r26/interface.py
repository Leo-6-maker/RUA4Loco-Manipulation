"""No ROS. Inspect the installed planner on past observations vs actual replica targets."""

import csv
import os
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from paired import encode, lines, load, obj
from r7_exit import ownership
from r13_environment import island
from r17_batch import WS, legacy, own

sys.path.append(str(Path(__file__).resolve().parents[1] / "r25"))
from benchmark import PROGRAM  # noqa:E402

WORK = (
    PROGRAM.split("x=json.load")[0]
    + r"""
import math
from rua.evaluation.r1_request import request
rows=[]
for v in json.load(open('samples.json')):
 old,pose=v['old'],v['pose']
 u=v['u']
 probes={}
 for kind in ('world','offset','C2'):
    doc=request('C2') if kind=='offset' else world(old,pose)
    if kind!='C2':
        for j,pt in enumerate(doc["ee"]["waypoints"]):
            f=j/50
            pt["position"]=[(old[i] if kind=='world' else 0)+b*f**3*(10-15*f+6*f*f)/1000 for i,b in enumerate(u)]
    w=bound(ee_trajectory,doc,pose,v['epoch'])
    m=inspect(old,pose,doc,w)
    first=w[0][1]
    final=w[-1][1][-1]
    m.update(start=first[0],step=first[1],end=final,old_start_mm=math.dist(first[0][:3],old[:3])*1000,
        end_vs_relative_mm=math.dist(final[:3],[a+b/1000 for a,b in zip(pose,u)])*1000)
    if 'applied' in v and kind=='world':
        m['vs_solver_mm']=[1000*math.dist(first[i][:3],v["applied"][i][:3]) for i in (0,1)]
        m['vs_solver_mm'].append(1000*math.dist(final[:3],v['applied'][-1][:3]))
    probes[kind]=m
 rows.append(dict(tag=v['tag'],label=v["label"],probes=probes))
json.dump(rows,open('results.json','x'),allow_nan=False,indent=2)
TEST"""
)


def samples(o):
    g = Path(os.environ["G"])
    result = []
    summary = []
    u = lines(o / "lab/FS/client.jsonl")[0]["u"]
    for p in sorted(g.glob("c*/*/physical.csv")):
        a = np.loadtxt(p, delimiter=",", skiprows=1)
        s = obj(p.parent / "score.json")
        b = (a[:, 1] >= s["phases"]["B_hold"]) & (a[:, 1] < s["precheck"])
        ix = np.flatnonzero((a[:, 1] >= s["ready"]) & (a[:, 1] < s["key"]["2"]) & (a[:, 6] <= 10))
        blocks = np.split(ix, np.flatnonzero(np.diff(ix) > 1) + 1)
        summary.append(
            dict(
                tag=s["tag"],
                count=len(ix),
                B_frames=int(b.sum()),
                B_hit=int((b & (a[:, 6] <= 10)).sum()),
                spans_ms=[(a[z[-1], 1] - a[z[0], 1]) * 1000 for z in blocks],
                end_before_B_ms=1000 * (s["phases"]["B_hold"] - a[ix[-1], 1]),
            )
        )
        ev = lines(p.parent / "runs" / s["run"] / "ros.jsonl")
        for j in ix:
            t = a[j, 1]

            def last(kind, stamp, ev=ev):
                return max(
                    ((h, y) for h, k, y in ev if h <= stamp and k == kind), key=lambda item: item[0]
                )

            f, ee = last("ee", t)
            h, obs = last("obs", t)
            policy_stamp, w = last("policy_window", t)
            result.append(
                dict(
                    tag=s["tag"],
                    label="early",
                    frame=int(a[j, 0]),
                    wall=t,
                    pose=ee[1],
                    epoch=obs[0],
                    old=w[1][-1],
                    age_ms=[1000 * (t - v) for v in (f, h, policy_stamp)],
                    physical_gap=a[j, 6],
                    u=u,
                )
            )
    assert len(result) == 46 and sum(r["B_frames"] for r in summary) == 2172
    v = next(
        x
        for x in obj(g / "c06/binding.json")["inputs"]
        if x["tag"] == "V1" and x["label"] == "lastB"
    )
    result.append(dict(v, u=u))
    for name in ["FS", "FC", "NasyncCcal"]:
        d = o / "lab" / name
        a, _ = load(d)
        j = int(
            next(
                r["step"]
                for r in csv.DictReader((d / "markers.csv").read_text().splitlines())
                if r["event"] == "next"
            )
        )
        q = np.empty(4)
        mj.mju_mat2Quat(q, a[j, 94:103].copy())
        pose = np.r_[a[j, 91:94], q[1:], q[0]]
        target = np.loadtxt(d / "targets.csv", delimiter=",", skiprows=1)
        cmd = next(z for z in lines(d / "client.jsonl") if z["event"] == "send")
        np.testing.assert_allclose(pose[:3] * 1000, cmd["x"], atol=1e-9)
        result.append(
            dict(
                tag=name,
                label="replica",
                epoch=a[j, 1],
                pose=pose,
                old=target[-52, 1:],
                applied=target[-51:, 1:],
                u=cmd["u"],
            )
        )
    return result, summary


def run(o):
    x, y = samples(o)
    save = o / "interface"
    if not save.exists():
        save.mkdir()
        (save / "samples.json").write_text(encode(x))
        (save / "intervals.json").write_text(encode(y))
    assert encode(x) == (save / "samples.json").read_text()
    clean = dict(processes=[], released_after_check=3)
    assert ownership() == clean
    if not (save / "results.json").exists():
        with own(WS, legacy.native.r3.r2.OUT):
            island(save, Path("scripts"), "bindings", WORK, {})
    assert ownership() == clean
    rows = obj(save / "results.json")
    assert len(rows) == len(x)
    for k in ("C2", "world", "offset"):
        print(k, sum(not r["probes"][k]["reject"] for r in rows[:46]))
    for r in rows[46:]:
        print(
            r["tag"],
            [
                (
                    k,
                    round(m["old_start_mm"], 3),
                    round(m["first_jump_m"] * 1000, 3),
                    round(m["max_m"] * 1000, 3),
                    m.get("vs_solver_mm"),
                    m["reject"],
                )
                for k, m in r["probes"].items()
            ],
        )


if __name__ == "__main__":
    run(Path(os.environ["O"]))
