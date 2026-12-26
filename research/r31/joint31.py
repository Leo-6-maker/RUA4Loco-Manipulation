"""Join all archived switches, reconstruct every first B failure including the omitted sensor sample."""

import collections
import csv
import os
from pathlib import Path

import mujoco as mj
import numpy as np
from forecast import scene
from paired import load
from trials import o, obj, p30, save


def audit():
    m = scene()
    d = mj.MjData(m)
    both = {}
    for name in ["N0", "P0"]:
        a, _ = load(Path(os.environ["P29"]) / "fork" / name)
        table = both[name] = {}
        for path in sorted((p30 / "judged").glob(name + "-*.json")):
            for row in obj(path):
                i, h = row["id"], row["hold"]
                assert i not in table and h == (1268 + i) * 5 // 2
                base = p30 / "lab" / path.stem / str(i)
                status = row["status"]
                v = np.fromfile(base / "states.bin").reshape(-1, 76)
                assert len(v) == row["steps"]
                r = table[i] = dict(
                    status=status,
                    quiet=row.get("quiet"),
                    sweep=row.get("tcp_mm"),
                    material=row.get("material_upper_mm"),
                    steps=len(v),
                    j2=row["J2"],
                    fail_index=None,
                    fault_step=None,
                    drift=None,
                    height=None,
                    prev=None,
                    dz=None,
                    lateral=None,
                    base_dz=None,
                    dx=None,
                    dy=None,
                )
                if status == "complete":
                    assert row["quiet"] and len(v) + h == 6920 and not (base / "veto.csv").exists()
                    continue
                log = (base / "process.log").read_text()
                if status == "limit":
                    assert not len(v) and "TERMINATED: actuator limit" in log
                    r.update(fail_index=i, fault_step=h)
                    continue
                k, n, height, drift = np.loadtxt(base / "veto.csv", delimiter=",")
                k, n = int(k), int(n)
                assert (
                    status == "B"
                    and "TERMINATED: B bounds" in log
                    and k == h + len(v) == (n + 1268) * 5 // 2
                    and 200 < n <= 1000
                )
                # At k, xpos comes from FK on q[k-1]. The rejected tick is not in v.
                d.qpos[:] = v[-2, :27]
                mj.mj_fwdPosition(m, d)
                idx = (np.arange(200, n + 1) + 1268) * 5 // 2
                tip = np.vstack([a[:h, 91:94], v[:, 73:76], d.site("x5_ee").xpos])[idx]
                delta = 1000 * (tip - tip[0])
                errors = np.linalg.norm(delta, axis=1)
                assert (
                    abs(errors[-1] - 1000 * drift) < 1e-7
                    and max(errors[:-1]) <= 30 < errors[-1]
                    and height <= 0.03
                )
                q = np.vstack([a[: h + 1, 6:33], v[:, :27]])
                r.update(
                    fail_index=n,
                    fault_step=k,
                    drift=drift * 1e3,
                    height=height * 1e3,
                    prev=float(errors[-2]),
                    dz=float(delta[-1, 2]),
                    dx=float(delta[-1, 0]),
                    dy=float(delta[-1, 1]),
                    lateral=float(np.linalg.norm(delta[-1, :2])),
                    base_dz=float(1000 * (q[k - 1, 2] - q[3669, 2])),
                )
        assert set(table) == set(range(1003))
    result = {}
    rows = []
    for i in range(1003):
        r = dict(index=i, stage="pre" if i <= 14 else "post", step=(1268 + i) * 5 // 2)
        for name in both:
            r.update({name + "_" + key: val for key, val in both[name][i].items()})
        rows.append(r)
    with (o / "Switches.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for stage in ["pre", "post", "all"]:
        parts = [r for r in rows if stage in ("all", r["stage"])]
        ok = [r for r in parts if r["N0_quiet"] and r["P0_quiet"]]
        result[stage] = dict(
            counts=dict(collections.Counter(r["N0_status"] + "/" + r["P0_status"] for r in parts)),
            n=len(parts),
            both=len(ok),
            **{
                key: float(np.mean([r["P0_" + key] - r["N0_" + key] for r in ok]))
                for key in ["sweep", "material"]
            },
        )
    for name in both:
        failures = [r for r in both[name].values() if r["status"] == "B"]
        result[name] = {
            k: [float(x) for x in np.percentile([r[k] for r in failures], [0, 50, 100])]
            for k in ["fail_index", "drift", "height", "dx", "dy", "dz", "base_dz", "lateral"]
        }
    save(o / "joint.json", result)
    print(result)


if __name__ == "__main__":
    audit()
