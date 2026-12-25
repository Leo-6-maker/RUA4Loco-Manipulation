"""Independently verify capsule contact from the two medial segments, including endcaps."""

import json
import sys

import mujoco as mj
import numpy as np
from branches import lab, load, o, obj, original
from clearance import domain, segment_gap
from forecast import scene
from study import readcsv


def trace(m, key, tag, entry):
    d = mj.MjData(m)
    mj.mj_forward(m, d)
    if tag == "switch":
        path = lab / entry["batch"] / str(entry["id"])
        a, _ = load(original(key))
        k = int(entry["hold"])
        for u in a[:k, 59:79]:
            d.ctrl[:] = u
            mj.mj_step(m, d)
        assert np.array_equal(d.qpos, a[k, 6:33])
        v = np.fromfile(path / "states.bin").reshape(-1, 76)
        control = v[0, 53:73]
        n = int(entry["delay_steps"])
        i, j = int(entry["delay_a"]), int(entry["delay_b"])
        expected = float(entry["delay_gap_mm"])
        nominal = np.arange(1, len(v) + 1)[np.flatnonzero((v[:, 53:73] != control).any(1))[0]] - 1
        ident = int(entry["id"])
    else:
        path = o / "timing" / key
        a = np.fromfile(path / "input.bin").reshape(-1, 76)
        if key == "R30":
            d = mj.MjData(m)
            d.ctrl[:] = a[np.flatnonzero(a[:, 1])[0], 56:]
            mj.mj_forward(m, d)
        ident = int(entry["row"])
        k = int(entry["k"])
        for r in a[:ident]:
            d.ctrl[:] = r[56:]
            if r[1]:
                mj.mj_step(m, d, nstep=int(r[1]))
        assert np.array_equal(d.qpos, a[ident, 3:30])
        control = a[ident, 56:]
        n = int(entry["steps"])
        i, j = int(entry["a"]), int(entry["b"])
        expected = float(entry["net_m"]) * 1000
        nominal = int(entry["observed"])
    assert m.geom_type[i] == m.geom_type[j] == 3
    d.ctrl[:] = control
    logs = []
    for step in range(n + 1):
        q = d.qpos.copy()
        w = d.qvel.copy()
        mj.mj_step(m, d)

        def segment(g):
            return d.geom_xpos[g], d.geom_xmat[g].reshape(3, 3)[:, 2] * m.geom_size[g, 1]

        p, a1 = segment(i)
        y, b = segment(j)
        mm = (
            segment_gap(p, a1, y, b)
            - m.geom_size[[i, j], 0].sum()
            - m.geom_margin[[i, j]].sum()
            - 1e-7
        ) * 1e3
        pairs = [sorted(r.tolist()) for r in d.contact.geom]
        assert ([i, j] in pairs) == (step == n)
        assert all(r in pairs for r in [[0, g] for g in (20, 32, 44, 56)])
        if step < n:
            assert mm > 0 and len(pairs) == 4
        outside = domain(q[None], w[None, 3:6])["outside"]
        logs.append(
            dict(
                tick=step,
                q=q.tolist(),
                v=w.tolist(),
                tcp=d.site("x5_ee").xpos.tolist(),
                gap_mm=mm,
                contact=pairs,
                segments=np.array([p - a1, p + a1, y - b, y + b]).tolist(),
                outside=outside,
            )
        )
        if step < int(nominal) and tag == "switch":
            assert np.array_equal(d.qpos, v[step, :27])
    assert mm < 0 and abs(mm - expected) < 1e-7, (key, mm, expected)
    r = dict(
        key=key,
        kind=tag,
        index=ident,
        k=k,
        actual=int(nominal),
        pair=[i, j],
        radii=m.geom_size[[i, j], 0].tolist(),
        gap_mm=mm,
        ticks=n,
        control=control.tolist(),
        exit=next(x["tick"] for x in logs if x["outside"]),
    )
    print(key, tag, ident, r["pair"], r["actual"], n, r["exit"], round(mm, 5), flush=True)
    if tag == "switch":
        observed = np.vstack([np.array(logs[0]["tcp"]), v[2 : n + 2, 73:]])
    else:
        observed = np.fromfile(path / "baseline.bin").reshape(-1, 60)[k : k + n + 1, 57:60]
    (o / "examples" / f"{key}-{tag}.json").write_text(
        json.dumps(dict(**r, trace=logs, observed=observed.tolist()), allow_nan=False)
    )
    return r


def main():
    m = scene()
    results = []
    (o / "examples").mkdir(exist_ok=True)
    for p in sorted((o / "timing").glob("*/events.csv")):
        key = p.parent.name
        hold = obj(p.parent / "meta.json")["hold"]
        for tag in ("active", "released"):
            rows = [
                r
                for r in readcsv(p)
                if int(r["status"]) == 1
                and int(r["observed"]) > 0
                and (int(r["k"]) < hold) == (tag == "active")
            ]
            if rows:
                results.append(trace(m, key, tag, min(rows, key=lambda x: int(x["steps"]))))
    if "all" in sys.argv:
        for key in ["P0", "N0", "P2", "P3", "N2", "N3", "B1Y", "B0Y", "B3Y"]:
            rows = [
                r
                for r in readcsv(o / "Ledger.csv")
                if r["key"] == key
                and r["status"] == "complete"
                and int(r["id"]) > 14
                and r["delay_status"] == "1"
            ]
            if rows:
                results.append(
                    trace(m, key, "switch", min(rows, key=lambda x: int(x["delay_steps"])))
                )
    (o / "witness.json").write_text(json.dumps(results, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
