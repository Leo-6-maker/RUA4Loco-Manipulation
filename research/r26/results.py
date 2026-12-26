"""Aggregate by start or physical branch. Do not count telemetry as trials."""

import csv
import os
from pathlib import Path

import mujoco as mj
import numpy as np
from forecast import pose, scene
from paired import encode, lines, load, norm, obj


def summarize(o):
    v, *s = obj(o / "sweeps.json")
    experiments = obj(o / "pairs.json")
    t = obj(o / "tail.json")
    result = {}
    method = {}
    for k in ["ack", "fixed", "quiet", "predicted", "measured", "fixed120"]:
        w = [x["shadows"][k] for x in s]
        long = [x["methods"][k] for x in t]
        result[k] = dict(
            wait=[a["wait"] for a in w],
            remaining=[a["remaining"] for a in w],
            cost_ms=[a["margin"] * 1000 for a in w],
            horizons={j: [a["fixed_horizons"][j] for a in long] for j in ["0.5", "1", "2", "4"]},
            crosses=[a["first_over"] for a in long],
        )
    for k in ["flat", "static", "time"]:
        a = [r["methods"][k] for r in s]
        planes = []
        for r, m in zip(s, a, strict=True):
            for z in [500, 512, 515, 535, 565]:
                planes.append(
                    dict(name=r["name"], z=z, actual=r["pad_min"] - z, pred=m["pad_min"] - z)
                )
        method[k] = dict(
            median={
                j: np.median([m[j] for m in a]) for j in ["endpoint", "rms", "peak", "pad_error"]
            },
            under=max(m["under"] for m in a),
            corridor={j: sum(m["within"][j] for m in a) for j in ["1", "3", "5", "10"]},
            miss=sum(p["actual"] <= 0 < p["pred"] for p in planes),
            block=sum(p["pred"] <= 0 < p["actual"] for p in planes),
            risk=sum(p["actual"] <= 0 for p in planes),
            planes=planes,
        )
    m = scene()
    d = mj.MjData(m)
    decomposed = []
    for x in s:
        a = load(o / "tail" / x["name"])[0]
        q = a[x["brake"] + 1000, 6:33]
        q2 = a[-1, 6:33]
        start = pose(m, d, q)[:3]
        base = pose(m, d, np.r_[q2[:7], q[7:]])[:3]
        end = pose(m, d, q2)[:3]
        decomposed.append(
            dict(
                name=x["name"],
                total=norm(end - start),
                base=norm(base - start),
                arm=norm(end - base),
                delta=end - start,
            )
        )
    h = obj(Path(os.environ["G"]) / "c06/history.json")
    assert len(set(x["path"].split("/")[-1] for x in h)) == len(h)
    history = dict(
        n=len(h),
        median_gain=np.median([x["constant_mm"] - x["prediction_mm"] for x in h]),
        improve=sum(x["prediction_mm"] < x["constant_mm"] for x in h),
        smoke_overlap=[
            x["path"]
            for x in h
            if x["path"].endswith(("cc2072da", "d5719114", "f1c29700", "6235fcd4", "d434a3b3"))
        ],
    )
    workers = []
    for x in experiments:
        if not x["paced"]:
            continue
        d = o / "lab" / x["name"]
        log = np.loadtxt(d / "arrival.csv", delimiter=",", skiprows=1)
        tx = log[log[:, 6] == 1]
        assert len(tx) == 2
        hit = x["consumed"][-1]
        start_cycle = next(
            int(r["cycle"])
            for r in csv.DictReader((d / "markers.csv").read_text().splitlines())
            if r["event"] == "reenter"
        )
        assert hit["event"] == "next" and (start_cycle + int(tx[1, 4])) * 5 // 2 == hit["first"]
        workers.append(
            dict(
                name=x["name"],
                peak=x["peak"],
                delay_sim_ms=(hit["first"] - hit["issued"]) * 2,
                arrival_ms=(tx[1, 5] - tx[1, 2]) / 1000,
                commands=len(log),
            )
        )
    early = obj(o / "interface/samples.json")[:46]
    probe = obj(o / "interface/results.json")[:46]
    counts = {}
    for kind in ["C2", "world", "offset"]:
        successes = [
            a for a, b in zip(early, probe, strict=True) if not b["probes"][kind]["reject"]
        ]
        counts[kind] = dict(
            frames=len(successes),
            observations=len(set((a["tag"], a["epoch"], tuple(a["pose"])) for a in successes)),
            tags=sorted(set(a["tag"] for a in successes)),
        )
    z = dict(
        method=method,
        history=history,
        candidates=counts,
        decisions=result,
        workers=workers,
        creep=decomposed,
    )
    (o / "analysis.json").write_text(encode(z))
    for k, stats in method.items():
        print(k, {j: r for j, r in stats.items() if j != "planes"})
    print(counts, history)
    print(
        "creep",
        [
            (k, min(a[k] for a in decomposed), max(a[k] for a in decomposed))
            for k in ["total", "arm"]
        ],
    )
    print(
        "worker",
        [
            (k, min(a[k] for a in workers), max(a[k] for a in workers))
            for k in ["arrival_ms", "delay_sim_ms"]
        ],
    )


def ledger(o):
    a = obj(o / "A1/admission.json")
    rows = [
        dict(
            backend="native",
            name="A1",
            result="保护停止 · 时钟连续性",
            file="A1/runs/" + a["run_id"],
            sent=0,
        )
    ]
    for backend, source in [
        ("lab", "pairs"),
        ("world", "world"),
        ("tail", "tail"),
        ("session", "session"),
    ]:
        data = {z["name"]: z for z in obj(o / (source + ".json"))}
        for ev in lines(o / backend / "islands.jsonl"):
            k = ev["case"]
            assert ev["post"] == dict(processes=[], released_after_check=3)
            d = o / backend / k
            s = obj(d / "scenario.json")
            x = data.get(k, {})
            cmd = lines(d / "client.jsonl")
            send = any(c["event"] == "send" for c in cmd)
            if not ev["completed"]:
                result = {"DB": "超时 · 求解", "NW": "拒绝后状态断言"}.get(k, "技术中断")
            elif k.startswith("pilot"):
                result = "开发试跑"
            elif backend == "tail" or s["method"] == "observe":
                result = "无动作观察"
            elif s.get("coast"):
                result = "静置对照"
            elif not send:
                assert x.get("disposition") == "REPLAN" or "refusal" in x
                result = "超出范围 · 重规划"
            else:
                result = "达标" if x["success"] else "超差"
            check = x.get("check", x)
            rows.append(
                dict(
                    backend=backend,
                    name=k,
                    result=result,
                    file=backend + "/" + k,
                    method=s["method"],
                    intent=s["intent"],
                    paced=int(s["paced"]),
                    bias=int("bias" in s),
                    prior_mm=(s["prior"] or [0, 0, 0])[2],
                    request_mm=s["delta"][2],
                    sent=int(send),
                    wait_s=x.get("decision", x.get("wait")),
                    bound_s=x.get("wait_to_bind"),
                    peak_mm=x.get("peak"),
                    remaining_mm=x.get("residual"),
                    steps=check.get("steps"),
                    goal=x.get("goal"),
                    trace_complete=ev["completed"],
                )
            )
    with (o / "Ledger.csv").open("w", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)
    print("ledger", len(rows))


if __name__ == "__main__":
    o = Path(os.environ["O"])
    summarize(o)
    if (o / "session.json").exists():
        ledger(o)
