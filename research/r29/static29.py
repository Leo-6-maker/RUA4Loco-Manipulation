"""Compare common histories, the actual source policy and future physical state."""

import os
from pathlib import Path

import mujoco as mj
import numpy as np
from factor28 import rot
from forecast import scene
from paired import encode, load, norm, obj
from physical import replay
from quant28 import error, markers

o = Path(os.environ["O"])
base = o / "fork"


def describe(x):
    return dict(error(x), mean=x.mean(0), last_second=max(norm(x[-501:])))


def forecast(m, d, a, e, origin, ref):
    raw = np.fromfile(d / "plans.bin", dtype="<f8").reshape(-1, 73)
    plans = raw[:, 1:].reshape(-1, 6, 12)
    np.testing.assert_array_equal(raw[:, 0], a[e[:, 0].astype(int), 1])
    assert max(abs(raw[:, 0] - e[:, 23])) < 0.006001
    np.testing.assert_array_equal(e[:, 5:11], plans[:, 2, 6:].astype("f"))
    np.testing.assert_array_equal(e[:, 11:17], (0.4 * plans[:, 5, 6:]).astype("f"))
    z = mj.MjData(m)
    rows = []
    for i, w in enumerate(e):
        k = int(w[0])
        if raw[i, 0] != w[23]:
            continue
        if not (origin + 500 <= k and k + 75 < origin + 2500):
            continue
        obs, _, pi, _, _, _ = plans[i]
        assert w[23] + 0.15 <= w[26] and abs(a[k + 75, 1] - w[23] - 0.15) < 1e-8
        # Site, IMU and joint sensors were evaluated at the start of the preceding mj_step.
        z.qpos[:] = a[k + 74, 6:33]

        def fk(arm, pi=pi):
            z.qpos[19:25] = arm
            mj.mj_fwdPosition(m, z)
            mount = z.body("x5_base_link")
            p = z.site("x5_ee").xpos
            local = mount.xmat.reshape(3, 3).T @ (p - mount.xpos)
            return (pi[:3] + rot(pi[3:6]) @ local) * 1000, p * 1000, mount.xpos.copy()

        S, A, actual = fk(a[k + 75, 79:85])
        P, Q, _ = fk(pi[6:])
        z.qpos[:] = a[k - 1, 6:33]
        _, _, now = fk(obs[6:])
        moved = 1000 * (actual - now)
        predicted = 1000 * (pi[:3] - obs[:3])
        rows.append(
            dict(
                k=k,
                replans=int(
                    (
                        (raw[:, 0] == e[:, 23])
                        & (raw[:, 0] > w[23])
                        & (raw[:, 0] < w[23] + 0.15 - 1e-8)
                    ).sum()
                ),
                seen_bias=1000 * (obs[:3] - now),
                predicted=predicted,
                moved=moved,
                mount_error=predicted - moved,
                plan=P - ref,
                world=A - ref,
                mount=Q - P,
                arm=A - Q,
                reversed_arm=S - P,
                reversed_mount=A - S,
                interaction=A - Q - S + P,
                fk_residual=norm(A - a[k + 75, 91:94] * 1e3),
                measured_q=a[k + 75, 79:85],
                planned_q=pi[6:],
                actuator=a[k, 118:124],
                cmd=w[5:17],
            )
        )
    for x in rows:
        np.testing.assert_allclose(x["world"], x["mount"] + x["arm"] + x["plan"], atol=1e-8)
        np.testing.assert_allclose(
            x["world"], x["reversed_mount"] + x["reversed_arm"] + x["plan"], atol=1e-8
        )
    out = o / "decomposition"
    out.mkdir(exist_ok=True)
    (out / (d.name + ".json")).write_text(encode(rows))
    return dict(
        n=len(rows),
        max_residual=max(x["fk_residual"] for x in rows),
        mean={key: np.mean([x[key] for x in rows], axis=0) for key in rows[0]},
    )


def one(m, d):
    a, b = load(d)
    e = b[b[:, 24] > 0]
    ref = e[0, 27:30] * 1000
    j = int(e[0, 0])
    install = j + 35
    assert len(e) == 1002 and dict((n, k) for n, k, _ in markers(d))["B"] == j + 500
    assert np.all(a[j:, 4] == 15) and np.all(a[j:, 5] == 0)
    z = describe(a[j + 500 : j + 2500, 91:94] * 1000 - ref)
    new = e[-1, 27:30] * 1e3
    if d.name[0] != "N":
        v = np.loadtxt(d / "installed.csv", delimiter=",")
        assert v.shape == ((15,) if d.name.startswith("P") else (8,))
        np.testing.assert_allclose(e[14:, 25], v[0])
        np.testing.assert_allclose(e[14:, 27:34] - v[1:8], 0, atol=1e-9)
        np.testing.assert_allclose(a[install, 91:94], v[1:4])
        if len(v) == 15:
            np.testing.assert_allclose(e[14, 34:37], v[8:11])
    else:
        assert np.all(e[:, 25] == e[0, 25])
    z.update(
        reset=e[0, 27:34],
        bind=e[-1, 27:34],
        k=j,
        install=install,
        pre=describe(a[j:install, 91:94] * 1e3 - ref),
        early=describe(a[install : install + 2000, 91:94] * 1e3 - ref),
        relabel=describe(a[j + 500 : j + 2500, 91:94] * 1e3 - new),
        estimate=forecast(m, d, a, e, j, ref),
    )
    return z


def compare(a, b, when):
    x = load(base / a)
    y = load(base / b)
    assert np.array_equal(x[0][:when], y[0][:when])
    v = x[1][x[1][:, 24] > 0]
    w = y[1][y[1][:, 24] > 0]
    assert np.array_equal(v[:14, 5:], w[:14, 5:])
    result = {}
    for name, t, u in (
        ("command", v[:, 5:17], w[:, 5:17]),
        ("PD", x[0][:, 71:77], y[0][:, 71:77]),
        ("tcp_mm", x[0][:, 91:94] * 1e3, y[0][:, 91:94] * 1e3),
    ):
        diff = norm(t - u)
        ids = np.flatnonzero(diff > 1e-10)
        result[name] = dict(
            first=int(v[ids[0], 0] if name == "command" else ids[0]) if len(ids) else None,
            max=max(diff),
            at_first=diff[ids[0]] if len(ids) else 0,
        )
    return result


if __name__ == "__main__":
    m = scene()
    data = {}
    pairs = {}
    for d in sorted(base.glob("[NIP]*")):
        z = one(m, d)
        data[d.name] = z
        print(
            d.name,
            round(z["rms"], 4),
            round(z["relabel"]["rms"], 4),
            z["estimate"]["mean"]["mount_error"].round(3),
            flush=True,
        )
    for p, _, _order in obj(Path(__file__).with_name("design.json"))["static"]:
        for x, y in ["NI", "IP", "NP"]:
            i = x + str(p)
            j = y + str(p)
            pairs[i + j] = dict(
                compare(i, j, data[i]["install"]), delta=data[i]["rms"] - data[j]["rms"]
            )
    for j in ["N0", "P0"]:
        pairs[j + "r"] = compare(j, j + "r", data[j]["install"])
    (o / "B1.json").write_text(encode(dict(data=data, pairs=pairs)))
    tails = {}
    for d in sorted(base.glob("T*")):
        a, b = load(d)
        h = next(k for n, k, _ in markers(d) if n == "HOLD")
        np.testing.assert_array_equal(a[:h], load(base / "P0")[0][:h])
        tails[d.name] = dict(
            n=len(a),
            k=h,
            ms=(len(a) - 1 - h) * 2,
            sweep=1000 * max(norm(a[h:, 91:94] - a[h, 91:94])),
            full=markers(d)[-1][0] == "simulation_end",
        )
    (o / "B1-stop.json").write_text(encode(tails))
    for d in sorted(base.glob("[NIPT]*")):
        a, b = load(d)
        replay(m, a)
        print("mj_step", d.name, len(a), flush=True)
