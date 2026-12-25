"""Frozen scene geometry, release timing, projected displacement and prequential scores."""

import os
from pathlib import Path

import mujoco as mj
import numpy as np
from forecast import LINKS, TIMES, get_gains, pose, scene, trajectory
from paired import encode, lines, load, norm, obj
from settle import facts

from rua.evaluation.r2 import table


def candidate_pairs(m):
    base = [j for j in range(1, 59) if m.geom_contype[j]]

    def allowed(i, j):
        a, b = m.geom_bodyid[[i, j]]
        return a != b and b != m.body_parentid[a] and a != m.body_parentid[b]

    return {
        "body": [(i, j) for i in LINKS for j in base if allowed(i, j)],
        "self": [
            (i, j) for i in LINKS for j in LINKS if i > j and allowed(i, j) and (i, j) != (72, 70)
        ],
        "pad": [(70, 72)],
        "ground": [(i, 0) for i in LINKS],
    }


def geometry(m, q):
    d = mj.MjData(m)
    pairs = candidate_pairs(m)
    obs = []
    mx = []
    rot = []
    curves = {k: [] for k in pairs}
    for state in q:
        obs.append(pose(m, d, state))
        mount = d.body("x5_base_link")
        mx.append(mount.xpos.copy() * 1000)
        rot.append(mount.xmat.copy().reshape(3, 3))
        for k, group in pairs.items():
            a, i, j = min((mj.mj_geomDistance(m, d, i, j, 1, None) * 1000, i, j) for i, j in group)
            curves[k].append([a, i, j])
    return np.array(obs), np.array(mx), np.array(rot), {k: np.array(v) for k, v in curves.items()}


def metrics(name, m, t, wall, q, curve, eq, details, out):
    p, b, r, dist = geometry(m, q)
    diff = p[:, :3] - p[0, :3]
    translation = b - b[0]
    rotation = (r @ r[0].T - np.eye(3)) @ (p[0, :3] - b[0])
    arm = diff - translation - rotation
    assert np.allclose(arm + translation + rotation, diff)
    travel = norm(diff)
    j = int(np.argmax(travel))
    # Retrospective oracle only. Require at least 300 ms of future samples.
    residual = np.array([max(norm(p[k:, :3] - p[k, :3])) for k in range(len(p))])
    indices = np.flatnonzero((residual <= 0.5) & (t <= t[-1] - 0.30))
    ready = indices[0] if len(indices) else None
    methods = {}
    dynamic = np.stack([np.interp(t, TIMES, v) for v in curve.T], axis=1)
    for key, pred in [("flat", curve[0:1]), ("static", eq[None, :]), ("time", dynamic)]:
        errors = norm(p[:, :3] - pred[:, :3])
        predicted_sweep = norm(pred[:, :3] - curve[0, :3])
        link_error = norm((p[:, 4:] - pred[:, 4:]).reshape(len(p), -1, 3))
        peak = np.unravel_index(link_error.argmax(), link_error.shape)
        methods[key] = dict(
            endpoint=errors[-1],
            rms=np.sqrt(np.mean(errors**2)),
            peak=max(errors),
            late_start=next((x for x, e in zip(t, errors, strict=True) if e > 3), None),
            within={str(k): bool(np.max(errors) <= k) for k in [1, 3, 5, 10]},
            swept=max(predicted_sweep),
            under=max(0, max(travel) - max(predicted_sweep)),
            max_link_mm=link_error[peak],
            max_link_geom=LINKS[peak[1]],
            peak_link_s=t[peak[0]],
            pad_min=np.min(pred[:, 3]),
            pad_error=np.min(pred[:, 3]) - np.min(p[:, 3]),
        )
    summary = {}
    for group, rows in dist.items():
        i = np.argmin(rows[:, 0])
        summary[group] = dict(
            minimum=rows[i, 0],
            at=t[i],
            pair=rows[i, 1:].astype(int),
            start=rows[0, 0],
            end=rows[-1, 0],
        )
    result = dict(
        name=name,
        frames=len(t),
        duration=t[-1],
        wall=wall[-1],
        max_gap_ms=max(np.diff(t)) * 1000,
        delta=diff[-1],
        end=travel[-1],
        peak=travel[j],
        peak_s=t[j],
        length=sum(norm(np.diff(diff, axis=0))),
        arm=arm[-1],
        base=translation[-1],
        rotation=rotation[-1],
        pad_min=min(p[:, 3]),
        pad_end=p[-1, 3],
        pad_start=p[0, 3],
        pad_at=t[np.argmin(p[:, 3])],
        ready_s=t[ready] if ready is not None else None,
        ready_wall=wall[ready] if ready is not None else None,
        timing={
            str(i): float(residual[np.searchsorted(t, i / 1000)]) for i in [0, 500, 800, 1000, 1200]
        },
        methods=methods,
        proximity=summary,
        **details,
    )
    data = np.column_stack(
        [
            t,
            wall,
            diff,
            travel,
            arm[:, 2],
            translation[:, 2],
            rotation[:, 2],
            p[:, 3],
            dynamic[:, 3],
            residual,
            dynamic[:, 2] - curve[0, 2],
            p[:, 2],
            dist["body"][:, 0],
            dist["self"][:, 0],
            q[:, 21],
            q[:, 22],
        ]
    )
    np.savetxt(
        out / (name + ".csv"),
        data,
        delimiter=",",
        fmt="%.9f",
        header="sim,elapsed,x,y,z,norm,arm_z,mount_z,rot_z,pad,pred_pad,future,pred_z,world_z,body,self,q3,q4",
        comments="",
    )
    return result


def native(o, m, out):
    slot = Path(os.environ["M"])
    s = obj(slot / "score.json")
    d = slot / "runs" / s["run"]
    a = table(d, "sim2")
    c = a[a[:, 3] == 10]
    h = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(len(c) + 1, 224))[1 : s["last"] + 1]
    ack = s["chain"]["ack"]
    j = np.searchsorted(h[:, 0], ack)
    k = np.searchsorted(c[:, 1], s["chain"]["change"])
    p = next(
        x
        for x in reversed(lines(d / "cursor.jsonl"))
        if x["done"] / 1.0e9 <= s["chain"]["publish"] - 0.03
    )
    i = p["head"] - 1
    assert h[i, 0] == p["source"] and i < k and p["done"] * 1e-9 >= h[i, 0]
    gains = get_gains(Path(os.environ["W"]))
    y, eq, *_ = trajectory(m, *gains, h[i, 16:43], h[i, 43:69])
    y0, eq0, *_ = trajectory(m, *gains, h[i, 16:43], np.zeros(26))
    details = dict(
        chain=s["chain"]["ms"],
        request=s["chain"]["publish"],
        pre_source_ms=1000 * (s["chain"]["publish"] - h[i, 0]),
        v0=norm(h[k, 61:67]),
        velocity_effect=max(norm(y[:, :3] - y0[:, :3])),
        zero_velocity_equilibrium=norm(eq[:3] - eq0[:3]),
        j3=[
            dict(
                phase=title,
                desired=c[z, 10],
                velocity=c[z, 16],
                drive=c[z, 34],
                bias=c[z, 46],
                actual=c[z, 22],
                dq=c[z, 28],
            )
            for title, z in [("last", k - 1), ("first", k), ("end", s["last"] - 1)]
        ],
        pre_hand=1000 * (h[j, 0] - ack),
        clock_skew_ms=1000 * ((h[-1, 1] - h[j, 1]) - (h[-1, 0] - h[j, 0])),
    )
    timeline = h[j:, 0] - ack
    data = metrics("V1", m, h[j:, 1] - h[j, 1], timeline, h[j:, 16:43], y, eq, details, out)
    ts = h[j:, 0] - ack
    pos = np.loadtxt(out / "V1.csv", skiprows=1, delimiter=",")
    a = np.c_[h[j:, 35:41], norm(h[j:, 61:67]), norm(h[j:, 43:46]), norm(h[j:, 46:49])]
    cand = {}
    for end in range(2, len(ts) + 1):
        flags = facts(ts[:end], pos[:end, 2:5], a[:end], float(52 * np.exp(-ts[end - 1] / 0.22)))
        if flags:
            flags.update(fixed=ts[end - 1] >= 1.0, fixed120=ts[end - 1] >= 1.20)
            for key in ("fixed", "quiet", "predicted", "measured", "fixed120"):
                if key not in cand and flags[key]:
                    cand[key] = dict(wait=ts[end - 1], remaining=pos[end - 1, 11], evidence=flags)
    cand["ack"] = dict(wait=ts[0], remaining=pos[0, 11])
    data["shadows"] = cand
    prev = np.arange(np.searchsorted(h[:, 0], ack - 0.2), s["last"])
    np.savetxt(
        out / "transition.csv",
        np.c_[
            h[prev, 0] - s["chain"]["publish"],
            h[prev, 1] - h[j, 1],
            c[prev, 10],
            c[prev, 16],
            c[prev, 22],
            c[prev, 28],
            c[prev, 34],
            c[prev, 46],
        ],
        delimiter=",",
        header="wall,sim,cmdq3,cmddq3,q3,dq3,ctrl3,bias3",
        comments="",
    )
    return data


def replica(d, m, out):
    a, _ = load(d)
    r = obj(d / "forecast.json")
    trace = lines(d / "client.jsonl")
    ack = next(v for v in trace if v["event"] == "ack_sample")
    i = r["stop"]
    assert a[i, 2] == 3 and a[i - 1, 2] == 2
    first = r["step"]
    assert r["done"] < ack["at"] and a[first, 2] == 2
    with np.load(d / "forecast.npz") as data:
        curve, eq = data["curve"], data["equilibrium"]
    q = a[i : i + 1001, 6:33]
    t = a[i : i + 1001, 1] - a[i, 1]
    details = dict(
        lead_to_ack_ms=(ack["at"] - r["done"]) / 1e6,
        compute_ms=(r["done"] - r["read"]) / 1e6,
        initial_velocity=norm(a[i, 51:57]),
        observed_before_ms=(i - first) * 2,
        brake=i,
    )
    result = metrics(d.name, m, t, t, q, curve, eq, details, out)
    # First observable ACK sample is ten ms after the local mode application.
    shadow = {}
    sensor = a[i:, 91:94] * 1000
    oracle = next(
        k for k in range(len(sensor) - 150) if np.max(norm(sensor[k:] - sensor[k])) <= 0.5
    )
    result.update(oracle_sensor_s=oracle * 0.002, sensor_tail_s=(len(sensor) - 1) * 0.002)
    for e in [*trace, dict(event="candidate", which="fixed120", k=120)]:
        if e["event"] not in ("ack_sample", "candidate"):
            continue
        key = e.get("which", "ack")
        j = i + 5 * e["k"]
        worst = np.max(norm((a[j:, 91:94] - a[j, 91:94]) * 1000))
        shadow[key] = dict(
            wait=e["k"] * 0.01,
            remaining=worst,
            early=bool(worst > 0.5),
            margin=e["k"] * 0.01 - result["oracle_sensor_s"],
            short_remaining=max(norm((a[j : i + 801, 91:94] - a[j, 91:94]) * 1000)),
        )
    result["shadows"] = shadow
    return result


def main(o):
    m = scene()
    out = o / "sweeps"
    out.mkdir(exist_ok=True)
    data = [native(o, m, out)]
    for name in "NPDFGKXYZ":
        data.append(replica(o / "lab" / (name + "A"), m, out))
    (o / "sweeps.json").write_text(encode(data))
    for x in data:
        print(
            x["name"],
            np.round(
                [x["end"], x["length"], x["ready_s"], x["pad_min"], x["methods"]["time"]["rms"]], 3
            ),
            list(x["shadows"]),
        )


if __name__ == "__main__":
    main(Path(os.environ["O"]))
