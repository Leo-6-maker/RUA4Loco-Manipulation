"""Read-only T0 and passive FK diagnostics on every R1 attempt."""

import argparse
import itertools
import json
from pathlib import Path

import mujoco as mj
import numpy as np

from rua.evaluation.r1 import CFG, ROOT, angles, clocks, counts, motion, trace
from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, NativeModel, digest


def check():
    audit = {}
    for report, root, key in [
        ("E003", "E003", "sha256"),
        ("E003_R1", "E003-R1/runs", "raw_hashes"),
    ]:
        for r in json.loads((ROOT / f"reports/{report}_evidence.json").read_text())["runs"]:
            for k, v in r[key].items():
                p = ROOT / "outputs" / root / r["run"] / k
                audit[str(p.relative_to(ROOT))] = p.exists() and digest(p) == v
    return audit


def rotation(f):
    m = np.empty(9)
    q = f["mount"][3:]
    mj.mju_quat2Mat(m, np.roll(q, 1))
    return m.reshape(3, 3)


def pose(f, raw):
    i = f["idx"]
    j = i - 1
    while j >= 0 and raw[j, 1] == raw[i, 1]:
        j -= 1
    dq = (raw[i, 26:] - raw[j, 26:]) / (raw[i, 1] - raw[j, 1]) if j >= 0 else None
    return dict(
        **{k: f[k] for k in ("wall", "controller_time", "t", "imu", "mount", "base", "tcp")},
        q=f["q"][19:],
        dq_backward=dq.tolist() if dq is not None else None,
        contacts=None,
        leg_history=None,
        inferences=int(raw[i, 2]),
    )


def distance(a, b):
    xyz = {
        k: float(np.linalg.norm(np.subtract(a[k][:3], b[k][:3])) * 1000)
        for k in ("base", "imu", "mount", "tcp")
    }
    arm = max(abs(np.subtract(a["q"], b["q"])))
    return dict(
        xyz_mm=xyz,
        angles_deg={k: angles(a[k][3:], b[k][3:]) for k in xyz},
        arm_rad=arm,
        passed=bool(
            arm <= CFG["max_restarted_arm_difference_rad"]
            and max(xyz[k] for k in ("tcp", "base", "imu"))
            <= 1000 * CFG["max_restarted_position_difference_m"]
        ),
    )


def geometry(model, fs, ac):
    rows = []
    for f in fs:
        i = np.searchsorted(ac[:, 0], f["wall"], side="right") - 1
        if i < 0:
            continue
        q = np.array(f["q"])
        delta = ac[i, 1:] - q[19:]
        model.read(q)
        jac = np.empty((3, model.model.nv))
        mj.mj_jacSite(model.model, model.data, jac, None, model.model.site("x5_ee").id)
        linear = jac[:, 18:] * delta * 1000

        def fk(ids, q=q, delta=delta, f=f):
            alt = q.copy()
            alt[19:][ids] += delta[ids]
            return np.subtract(model.read(alt)["tcp"][:3], f["ee"]) * 1000

        exact = [fk(ids) for ids in ([2], [3], [2, 3], list(range(6)))]
        rows.append(
            np.r_[
                delta * 1000,
                linear.T.ravel(),
                np.ravel(exact),
                exact[-1] - linear.sum(axis=1),
                exact[-1] - exact[2],
                1000 * (f["wall"] - ac[i, 0]),
            ]
        )
    x = np.mean(rows, axis=0)
    return dict(
        n=len(rows),
        delta_mrad=x[:6].tolist(),
        linear_by_joint_mm=x[6:24].reshape(6, 3).tolist(),
        fk_3_4_34_all_mm=x[24:36].reshape(4, 3).tolist(),
        nonlinear_mm=x[36:39].tolist(),
        other_mm=x[39:42].tolist(),
        age_ms=x[42],
    )


def lag(fs, ac):
    # Exploratory alignment only. Never used to shift scores.
    t = np.array([f["wall"] for f in fs])
    q = np.array([f["q"][19:] for f in fs])
    loss = []
    for delay in range(0, 151, 5):
        idx = np.searchsorted(ac[:, 0], t - delay * 0.001, side="right") - 1
        if min(idx) < 0:
            return None
        loss.append(np.std(q - ac[idx, 1:], axis=0) * 1000)
    return dict(
        best_ms=(5 * np.argmin(loss, axis=0)).tolist(),
        min_sd_mrad=np.min(loss, axis=0).tolist(),
        sd0_mrad=loss[0].tolist(),
    )


def analyze(folder, model):
    spec, sim, ev, frames = trace(folder, model)
    phase = {v: t for t, k, v in ev if k == "phase"}
    modes = {v: t for t, k, v in ev if k == "mode"}
    keys = {v: t for t, k, v in ev if k == "key"}
    tail = sim[sim[:, 0] >= keys["2"]]
    r = dict(
        run=folder.name,
        condition=spec["condition"],
        block=spec["block"],
        phases=phase,
        modes=modes,
        keys=keys,
        received_key_native=None,
        selected_policy=None,
        application_id=None,
        exits=[v for _, k, v in ev if k == "exit"],
        errors=[v for t, k, v in ev if k in ("error", "abort_cause")],
        after_key=counts(tail),
        tail_s=tail[-1, 0] - keys["2"],
        max_tail_gap_ms=max(np.diff(tail[:, 0])) * 1000,
        clocks=[v for _, k, v in ev if k == "clock"],
        status=json.loads((folder / "metrics.json").read_text())["status"],
    )
    r["timeline"] = {}

    def at(k, t):
        f = next((f for f in frames if f["wall"] >= t), None)
        if f:
            r["timeline"][k] = pose(f, sim)

    at("start", keys["0"])
    at("WBC", modes["WBC"])
    at("ready", phase["B_hold"])
    b = [f for f in frames if f["skill"] == "B_hold"]
    if len(b) < 2 or b[-1]["wall"] - phase["B_hold"] < 3.90:
        return r, []
    r["timeline"]["B_end"] = pose(b[-1], sim)
    r["hold_clock"] = clocks(b)
    ac = np.array([[t, *v] for t, k, v in ev if k == "ac"])
    r["static"] = geometry(model, [f for f in b if f["wall"] >= b[-1]["wall"] - 1], ac)
    # Earliest complete trailing 1s of stationary feedback inside the unchanged B budget.
    for j, f in enumerate(b):
        if f["wall"] - phase["B_hold"] < 1:
            continue
        window = [a for a in b[: j + 1] if a["wall"] >= f["wall"] - 1]
        if (
            all(a["mode"] == "WBC" and a["feedback_age_s"] < 0.1 for a in window)
            and max(np.linalg.norm(np.subtract(a["ee"], f["ee"])) for a in window)
            <= CFG["max_hold_tcp_drift_m"]
        ):
            at("ready_1s", f["wall"])
            break
    stop = phase["E_cancel"]
    send = next((e for e in ev if e[1] == "send"), None)
    t = phase.get("R1_drift", stop - 3.9)
    if send:
        t = send[0]
        m = motion(sim, frames, ev, send, stop)
        r["motion"] = {k: v for k, v in m.items() if k != "windows"}
        r["timeline"]["pre_send"] = pose(next(f for f in reversed(frames) if f["wall"] < t), sim)
        at("first_solver", m["solver"])
        t = m["solver"]
    fs = [f for f in frames if t <= f["wall"] < stop]
    r["early"] = geometry(model, [f for f in fs if f["wall"] < t + 0.25], ac)
    r["lag"] = lag(fs, ac)
    if stop - t >= 3.5:
        r["steady"] = geometry(model, [f for f in fs if f["wall"] >= stop - 1], ac)

    def xyz(f):
        return rotation(f).T @ np.subtract(f["ee"], f["mount"][:3])

    f0 = fs[0]
    rows = [
        [
            f["wall"] - t,
            *((np.subtract(f["ee"], f0["ee"])) * 1000),
            angles(f["tcp"][3:], f0["tcp"][3:]),
            *((xyz(f) - xyz(f0)) * 1000),
        ]
        for f in frames
        if t - 0.5 <= f["wall"] < stop
    ]
    return r, rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ws", type=Path)
    args = p.parse_args()
    out = run_dir(ROOT / "outputs/E003-R2", "offline")
    print(out, flush=True)
    before = check()
    write_json(out / "before.json", before)
    if not all(before.values()):
        raise ValueError([k for k, v in before.items() if not v])
    model = NativeModel(args.ws / SCENE)
    records = []
    for entry in json.loads((ROOT / "reports/E003_R1_evidence.json").read_text())["runs"]:
        folder = ROOT / "outputs/E003-R1/runs" / entry["run"]
        r, curve = analyze(folder, model)
        records.append(r)
        if curve:
            np.save(out / (r["run"] + ".npy"), curve)
        print(
            folder.name[-8:],
            r["status"],
            r.get("static", {}).get("fk_3_4_34_all_mm", [[0]])[-1],
            flush=True,
        )
    pairs = []
    for x, y in itertools.combinations(records, 2):
        if any("B_end" not in a["timeline"] for a in (x, y)):
            continue
        common = x["timeline"].keys() & y["timeline"].keys()
        pairs.append(
            dict(
                left=x["run"],
                right=y["run"],
                same=x["condition"] == y["condition"],
                both_confirm=all(r["block"].startswith("confirm") for r in (x, y)),
                events={k: distance(x["timeline"][k], y["timeline"][k]) for k in sorted(common)},
            )
        )
    assert before == check()
    write_json(
        out / "audit.json",
        dict(
            **revision(),
            script=digest(Path(__file__)),
            checked=len(before),
            records=records,
            pairs=pairs,
        ),
    )


if __name__ == "__main__":
    main()
