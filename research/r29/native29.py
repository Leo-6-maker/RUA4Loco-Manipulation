"""Read the sealed historical A1; charge geometry and tails to the new design offline."""

import os
from pathlib import Path

import factor28
import mujoco as mj
import numpy as np
from forecast import scene
from paired import encode, lines, load, norm, obj
from session29 import rotation
from static29 import describe

from rua.evaluation.r2 import table

o = Path(os.environ["O"])
prior = Path(os.environ["P28"])


def read_a1():
    factor28.o = prior
    m = scene()
    f = prior / "A1"
    s = obj(f / "score.json")
    d = f / "runs" / s["run"]
    z = factor28.native(m)
    q = z["reset"]
    t = next(t for t, k, _ in lines(d / "ros.jsonl") if k == "policy_window")
    v = np.loadtxt(f / "physical.csv", delimiter=",", skiprows=1)
    y = v[:, 3:6] - np.array(q[:3]) * 1e3
    p = s["phases"]["B_hold"]
    c = s["precheck"]
    j, h = v[:, 1].searchsorted((p, c))
    gap = norm(y)
    duration = np.diff(np.r_[v[j:h, 2], v[h, 2]])
    w = np.sqrt(np.average(gap[j:h] ** 2, weights=duration))
    assert h - j == s["B_frames"] and np.all(duration >= 0)
    time = v[:, 1]
    ck = s["chain"]
    r = table(d, "sim2")
    r = r[r[:, 3] == 10]
    a = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(len(r) + 1, 224))
    z0 = mj.MjData(m)
    orient = []
    for row in v:
        z0.qpos[:] = a[int(row[0]), 16:43]
        mj.mj_fwdPosition(m, z0)
        quat = np.zeros(4)
        mj.mju_mat2Quat(quat, z0.site("x5_ee").xmat)
        orient.append(rotation(q[3:], np.roll(quat, -1)))
    z.update(
        t_first=t,
        mode=s["mode"],
        ready=s["ready"],
        B=p,
        precheck=c,
        sim_rms=w,
        zero_dt=(duration == 0).sum(),
        Bdata=describe(y[j:h]),
        last1_peak=max(gap[(v[:, 2] >= v[h, 2] - 1) & (v[:, 2] < v[h, 2])]),
        first_policy_adjacent=gap[np.searchsorted(time, t) - 1 : np.searchsorted(time, t) + 1],
        angles_approx=max(orient[j:h]),
        M0=s["pre_geometry"]["M0"],
        chain=ck,
        steady=s["steady"],
        hold={},
        sample_ms=[min(duration) * 1000, max(duration) * 1000],
        line=np.c_[time - s["mode"], v[:, 2], gap, orient, v[:, 7], v[:, 10]],
    )
    for k in ("publish", "change", "ack"):
        i = time.searchsorted(ck[k])
        z["hold"][k] = dict(
            at=ck[k],
            adjacent=gap[i - 1 : i + 1],
            end=gap[-1],
            sweep=max(norm(y[i:] - y[i])),
            last_s=v[-1, 2] - v[i, 2],
        )
    return z


def gate():
    scope = obj(Path(os.environ["E"]) / "clear_result.json")
    assert scope["roles"]["forbidden"] == 403
    rows = {}
    for d in sorted((o / "fork").glob("[NIPT]*")):
        a, b = load(d)
        info = obj(o / "distances" / ("fork-" + d.name + ".json"))
        k = info["first"]
        raw = np.fromfile(o / "distances" / ("fork-" + d.name + ".bin")).reshape(-1, 17)
        np.testing.assert_allclose(raw[:-1, 1:4], a[k:, 91:94], atol=1e-10)
        # Fitted pad spacing is known analytically for the parallel slides.
        delta = raw[:, 14] + 1e-7 - (0.001048 + a[k - 1 :, 31:33].sum(1))
        rows[d.name] = dict(
            k=k,
            minimum=info["net_mm"],
            pair=info["pair"],
            max_fit_um=max(abs(delta)) * 1e6,
            min_at_entry=a[k, 80:82],
            mins=a[k:, 26:28].min(0),
            fingers=a[k:, 31:33].min(0),
            gap_required_m=-0.001048 + 1e-7,
            observed_min_m=min(a[k:, 31:33].sum(1)),
            entry_max_velocity=np.abs(a[k : k + 35, 52:57]).max(0),
        )
    return dict(
        native_starts=0,
        native_writes=0,
        scope=scope["status"],
        prior=scope["tightened"],
        missing=scope["missing"],
        uncertainty="no finite certified bound on stop time, root motion and pad compression; no positive lower bound",
        measured=rows,
    )


if __name__ == "__main__":
    s = read_a1()
    g = gate()
    (o / "A1-history.json").write_text(encode(s))
    (o / "gate.json").write_text(encode(g))
    print(s["sim_rms"], s["hold"], s["first_policy_adjacent"], s["angles_approx"])
    print(g["measured"]["P0"])
