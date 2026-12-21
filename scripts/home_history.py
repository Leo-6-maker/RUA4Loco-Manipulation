"""Read-only R2 baseline reconstruction. Forces from saved controls are estimates."""

from pathlib import Path

import mujoco as mj
import numpy as np
from handoff_data import BASE, OLD, Trace, csvout, deg, read, sha
from handoff_layers import stream
from handoff_recheck import compare

from rua.evaluation.record import run_dir, write_json

ROOT = Path("outputs/SYS0-R2")
R1 = Path("../rua-sys0-r1/outputs/SYS0-R1")


def edges(x):
    mode = x.a[x.a[:, 3] == 5][1]
    i = int(mode[86]) - 1
    use = x.a[(x.a[:, 3] == 9) & (x.a[:, 4] == 1)][0]
    j = int(use[86]) - 1
    assert x.c[i, 1] >= mode[1] and x.c[i - 1, 1] < mode[1] and i <= j
    return i, j


def history(out):
    controls, contacts, samples, results, summaries = [], [], [], [], []
    docs = [(BASE, q) for q in OLD] + [(R1, read(next(R1.glob("registration/*/verified.json"))))]
    for root, item in docs:
        x = Trace(root, item)
        m = x.m
        cfg = read(x.folder / "manifest.json")
        met = read(x.folder / "metrics.json")
        assert met["status"] == "PASS" and not met["v1"]["interventions"]
        assert [m.joint(i + 13).name for i in range(6)] == [f"x5_joint{i + 1}" for i in range(6)]
        i, j = edges(x)
        c = x.c
        first = x.a[(x.a[:, 3] == 8) & (x.a[:, 1] >= x.start)][0]
        results += list(compare(x))
        h = x.h
        for k in range(i - 1, j + 1):
            a = c[k]
            pos = a[50:56] * (a[8:14] - h[k, 121:127])
            vel = a[56:62] * (a[14:20] - h[k, 139:145])
            assert np.max(abs(pos + vel + a[68:74] - a[32:38])) < 1.0e-5
            controls.append(
                dict(
                    run=x.key,
                    cycle=k + 1,
                    wall=a[1],
                    sim=a[4],
                    q=a[8:14].tolist(),
                    dq=a[14:20].tolist(),
                    pd_q=pos.tolist(),
                    pd_v=vel.tolist(),
                    ff=a[68:74].tolist(),
                    cmd=a[32:38].tolist(),
                    previous_force=a[38:44].tolist(),
                    clip=int(np.any(abs(a[32:38]) >= m.actuator_ctrlrange[12:18, 1])),
                )
            )
        d = mj.MjData(m)
        feet = [m.geom(n).id for n in ("FL", "FR", "RL", "RR")]
        floor = m.geom("floor").id
        pre = x.body[i - 1, 3:]
        phase = np.flatnonzero((x.v >= x.v[i]) & (x.v <= x.v[i] + 0.75))
        lost = phase[h[phase, 10] != 15]

        def ms(k, x=x, i=i):
            return 1000 * (x.v[k] - x.v[i])

        for k in phase:
            d.qpos[:] = h[k, 16:43]
            d.qvel[:] = h[k, 43:69]
            d.ctrl[:] = h[k, 69:89]
            mj.mj_forward(m, d)
            f = np.zeros(4)
            for contact_index, con in enumerate(d.contact):
                a, b = con.geom
                g = b if a == floor else a if b == floor else -1
                if g in feet:
                    force = np.zeros(6)
                    mj.mj_contactForce(m, d, contact_index, force)
                    f[feet.index(g)] += force[0]
            contacts.append(
                dict(
                    run=x.key,
                    ms=ms(k),
                    bits=h[k, 10],
                    tcp_z_mm=1000 * (x.p[k, 2] - x.p[i - 1, 2]),
                    body_deg=deg(pre, x.body[k, 3:]),
                    passive4=d.qfrc_passive[21],
                    estimated_N=f.tolist(),
                )
            )
        step = "UNKNOWN"
        if root == R1:
            a = stream(x, "steps", 184)
            step = a[np.searchsorted(a[:, 1], c[i, 1]), 1]
        for name, wall in [
            ("home", c[i - 1, 1]),
            ("mode", x.start),
            ("set", c[i, 1]),
            ("accepted", first[1]),
            ("use", x.first),
            ("apply", c[j, 1]),
            ("exit", x.times["E_cancel"]),
        ]:
            k = x.near(wall)
            obs = min(((abs(t - wall), v[0]) for t, tag, v in x.events if tag == "obs"))
            samples.append(
                dict(
                    run=x.key,
                    name=name,
                    wall=wall,
                    nearest_sim=x.v[k],
                    skew_ms=(x.wall[k] - wall) * 1000,
                    near_obs=obs[1] if obs[0] < 0.006 else "UNKNOWN",
                )
            )
        summaries.append(
            dict(
                run=x.key,
                build=cfg["git_commit"],
                model=cfg["sys0"]["model"],
                seal=sha(x.folder / "hashes.json"),
                n=j - i,
                rx_ms=1000 * (first[1] - x.start),
                use_ms=1000 * (x.first - x.start),
                step_wall=step,
                first_loss_ms=ms(lost[0]),
                low_ms=1000 * sum(x.v[lost + 1] - x.v[lost]),
                dt_max_ms=1000 * np.diff(x.v[phase]).max(),
                fall2_ms=ms(phase[np.flatnonzero(x.p[phase, 2] < x.p[i - 1, 2] - 0.002)[0]]),
                tilt_01_ms=ms(phase[np.flatnonzero(deg(pre, x.body[phase, 3:]) > 0.1)[0]]),
                B_pass=met["v1"]["B_hold"]["qualified"],
                loaded=read(x.folder / "loaded.json"),
            )
        )
    for name, rows in zip(
        ["cycles", "contacts", "events", "substitution"],
        [controls, contacts, samples, results],
        strict=True,
    ):
        csvout(out / (name + ".csv"), rows)
    write_json(out / "history.json", summaries)
    for q in summaries:
        print({k: v for k, v in q.items() if k not in ("loaded", "seal", "model")})


if __name__ == "__main__":
    out = run_dir(ROOT, "history")
    print(out, flush=True)
    history(out)
