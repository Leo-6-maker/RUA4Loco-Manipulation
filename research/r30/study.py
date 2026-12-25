"""Matched comparisons. Time is in simulation steps unless labelled otherwise."""

import collections
import csv
import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np
from branches import lab, load, o, obj, original, spec
from clearance import domain
from forecast import get_gains, scene
from settle import facts


def readcsv(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def groups():
    for f in sorted(lab.glob("*/outcomes.json")):
        if f.parent.name != "pilot":
            yield f.parent


def outcomes(p):
    s = obj(p / "scenario.json")
    rows = obj(p / "outcomes.json")
    assert s["ids"] == [i for i, _, _ in rows]
    for idx, rc, status in rows:
        d = p / str(idx)
        log = (d / "process.log").read_text()
        if status == "error":
            assert p.name == "P0-0000" and idx in range(16, 24)
            status = "limit"
        assert status in ("complete", "B", "limit") and rc == int(status != "complete")
        if rc:
            assert "TERMINATED: " + ("B bounds" if status == "B" else "actuator limit") in log
        yield idx, status, d


def ranges(ids):
    out = []
    for i in sorted(ids):
        if not out or out[-1][1] + 1 != i:
            out.append([i, i])
        else:
            out[-1][1] = i
    return out


def arm_effort(a, h, kp, kd):
    q = a[h, 79:85]
    return kp * (q.astype("f") - q) - kd * a[h, 85:91]


def judge(a, m, work, idx, d, status, start, kp, kd, ind):
    h = (start + idx) * 5 // 2
    t = np.fromfile(d / "ticks.bin").reshape(-1, 17)
    v = np.fromfile(d / "states.bin").reshape(-1, 76)
    assert (
        len(t)
        and t[0, 0] == h
        and np.array_equal(t[:, 0], (np.arange(len(t)) + start + idx) * 5 // 2)
    )
    assert np.all(t[:, 5:11] == a[h, 79:85].astype("f")) and np.all(t[:, 11:17] == 0)
    eff = arm_effort(a, h, kp, kd)
    row = dict(
        id=idx, hold=h, ms=(h - start * 5 // 2) * 2, status=status, steps=len(v), J2=float(eff[1])
    )
    clipped = np.flatnonzero(np.abs(eff) > m.actuator_ctrlrange[12:18, 1])
    if status == "limit":
        assert not len(v) and len(t) == 1 and len(clipped)
        return dict(**row, clipped=",".join(str(j + 1) for j in clipped))
    assert not len(clipped) and np.array_equal(v[0, 65:71], eff)
    assert len(v) == int(ind["steps"])
    q = np.vstack([a[h, 6:33], v[:, :27]])
    w = np.vstack([a[h, 33:59], v[:, 27:53]])
    chart = domain(q, w[:, 3:6])
    assert (v[0, 73:] == a[h, 91:94]).all()
    tip = np.empty((len(q), 3))
    tip[:-2] = v[1:, 73:]
    for j in (-2, -1):
        work.qpos[:] = q[j]
        mj.mj_fwdPosition(m, work)
        tip[j] = work.site("x5_ee").xpos
    tip *= 1000
    peak = float(np.linalg.norm(tip - tip[0], axis=1).max())
    assert abs(peak - float(ind["tcp_mm"])) < 1e-9
    assert abs(float(ind["net_mm"]) - (1.0479 + 1000 * chart["pad_sum"])) < 1e-8
    row.update(
        {
            j: float(ind[j])
            for j in (
                "net_mm",
                "tcp_mm",
                "center_mm",
                "material_upper_mm",
                "delay_gap_mm",
                "delay_tcp_mm",
            )
        }
    )
    row.update(
        {
            j: int(ind[j])
            for j in (
                "a",
                "b",
                "tip_step",
                "geom",
                "delay_steps",
                "delay_status",
                "delay_a",
                "delay_b",
                "delay_mask",
            )
        }
    )
    row.update(
        z_min=chart["z"],
        tilt_max=chart["tilt"],
        slide_min=chart["pad_sum"],
        outside=",".join(chart["outside"]),
        stream_peak=float(np.linalg.norm(v[:, 73:] - v[0, 73:], axis=1).max() * 1000),
        sensor_peak=float(np.linalg.norm(tip - v[0, 73:] * 1000, axis=1).max()),
    )
    if status == "B":
        bound, cyc, height, drift = np.loadtxt(d / "veto.csv", delimiter=",")
        assert bound == h + len(v) and 200 <= cyc <= 1000 and (height > 0.03 or drift > 0.03)
        stop = tip[-2]
        begin = (start + 200) * 5 // 2
        origin = tip[begin - h - 1] if begin > h else a[begin, 91:94] * 1000
        assert abs(np.linalg.norm(stop - origin) - drift * 1000) < 1e-9
        return dict(**row, veto_ms=len(v) * 2, b_mm=drift * 1000)
    assert len(v) + h == (start + 1500) * 5 // 2
    rates = np.column_stack(
        [np.linalg.norm(w[:, i:j], axis=1) for i, j in [(18, 24), (0, 3), (3, 6)]]
    )
    state = facts(np.arange(len(tip)) * 0.002, tip, np.c_[q[:, 19:25], rates])
    return dict(
        **row,
        quiet=state["measured"],
        arm_rad=float(np.abs(q[-501:, 19:25] - q[-1, 19:25]).max()),
        end_mm=float(np.linalg.norm(tip[-1] - tip[0])),
        last_speed=state["peak_speed"],
    )


def evaluate():
    kp, kd = get_gains(Path(os.environ["W"]))
    m = scene()
    state = mj.MjData(m)
    for p in groups():
        dest = o / "judged" / f"{p.name}.json"
        if dest.exists():
            continue
        audit = o / "recheck" / f"{p.name}.csv"
        if not audit.exists():
            continue
        s = obj(p / "scenario.json")
        key = s["parent"]
        a, _ = load(original(key))
        ind = {int(r["id"]): r for r in readcsv(audit)}
        rows = [
            dict(
                key=key,
                batch=p.name,
                **judge(a, m, state, i, d, status, 1300 + s["shift"], kp, kd, ind.get(i)),
            )
            for i, status, d in outcomes(p)
        ]
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(json.dumps(rows, allow_nan=False))
        print(key, p.name, dict(collections.Counter(r["status"] for r in rows)), flush=True)


def summarize(rows):
    valid = [r for r in rows if r["steps"]]
    complete = [r for r in rows if r["status"] == "complete"]
    stalls = [r for r in valid if r["delay_status"]]

    def peak(field, fn=max, group=valid):
        return list(fn((r[field], r["id"]) for r in group)) if group else None

    return dict(
        n=len(rows),
        ticks=sum(r["steps"] for r in rows),
        counts=collections.Counter(r["status"] for r in rows),
        intervals={
            k: ranges(r["id"] for r in rows if r["status"] == k) for k in ["limit", "complete", "B"]
        },
        B_latency_ms=peak("veto_ms", min, [r for r in rows if r["status"] == "B"]),
        max_arm=peak("arm_rad", max, complete),
        quiet=sum(r["quiet"] for r in complete),
        max_pd=peak("J2", min, rows),
        max_tip=peak("tcp_mm"),
        max_body=peak("material_upper_mm"),
        min_gap=peak("net_mm", min),
        min_z=peak("z_min", min),
        max_tilt=peak("tilt_max"),
        min_slide=peak("slide_min", min),
        exceptions=collections.Counter(r["outside"] for r in valid if r["outside"]),
        delay=collections.Counter(r["delay_status"] for r in valid),
        earliest=peak("delay_steps", min, stalls),
        first_contact=peak("delay_steps", min, [r for r in stalls if r["delay_status"] == 1]),
        by_50=sum(r["delay_steps"] <= 50 for r in stalls),
        by_8=sum(r["delay_steps"] <= 8 for r in stalls),
    )


def collect():
    rows = sorted(
        [r for p in (o / "judged").glob("*.json") for r in obj(p)],
        key=lambda r: (r["key"], r["id"]),
    )
    runs = {}
    for key in spec["primary"] + spec["check"]:
        group = [r for r in rows if r["key"] == key]
        assert [r["id"] for r in group] == (
            list(range(1003)) if key in spec["primary"] else spec["validation"]
        )
        runs[key] = summarize(group)
    with (o / "Ledger.csv").open("w") as f:
        tab = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        tab.writeheader()
        tab.writerows(rows)
    n, p = [[r for r in rows if r["key"] == k] for k in ["N0", "P0"]]
    same = collections.Counter(a["status"] + "/" + b["status"] for a, b in zip(n, p, strict=True))
    dt = np.array(
        [
            a["tcp_mm"] - b["tcp_mm"]
            for a, b in zip(n, p, strict=True)
            if a["status"] == b["status"] == "complete" and a["id"] > 14
        ]
    )
    return dict(
        overall={k: v for k, v in summarize(rows).items() if k != "intervals"},
        runs=runs,
        matched=same,
        n_minus_i14=dict(
            n=len(dt), mean=dt.mean(), median=np.median(dt), min=dt.min(), max=dt.max()
        ),
    )


if __name__ == "__main__":
    import sys

    evaluate()
    if "collect" in sys.argv:
        (o / "results.json").write_text(json.dumps(collect(), indent=2, allow_nan=False))
