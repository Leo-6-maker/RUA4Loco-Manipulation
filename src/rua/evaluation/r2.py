"""Qualification layers for E003-R2. No simulation or data publication."""

import json

import mujoco as mj
import numpy as np

from rua.evaluation.r1 import angles, percentiles


def classify(chain):
    if not chain.get("complete"):
        return "recorder_gap"
    if chain.get("ack") is not None and (not chain.get("change") or chain["ack"] < chain["change"]):
        return "stale_ack"
    if not chain.get("callback"):
        return "no_callback"
    if not chain.get("read"):
        return "input_not_consumed"
    if not chain.get("change"):
        return "consumed_not_accepted"
    if not chain.get("ack") or chain["ack"] - chain["publish"] > 2:
        return "ack_missing_or_late"
    if chain.get("late_apply"):
        return "application_after_ack"
    return "PASS"


def table(folder, name):
    raw = np.memmap(folder / (name + ".bin"), dtype="<f8", mode="r").reshape(-1, 88)
    if len(raw) != 65537 or raw[0, 0]:
        raise ValueError("Overflow or truncation " + name)
    data = raw[1:][raw[1:, 0] > 0]
    if (
        not len(data)
        or not np.array_equal(data[:, 0], np.arange(1, len(data) + 1))
        or not np.isfinite(data).all()
    ):
        raise ValueError("Probe integrity " + name)
    return data


def hold_chain(folder, events):
    sim = table(folder, "sim2")

    def event(k, v):
        return next((t for t, h, value in events if h == k and v == value), None)

    key = event("key", "2")
    if not key:
        return {"class": "no_request"}

    def at(kind, col=4):
        return next((x[1] for x in sim if x[1] >= key and x[3] == kind and x[col] == 1), None)

    apply = sim[(sim[:, 3] == 9) & (sim[:, 4] == 1)]
    ack = next((t for t, k, v in events if k == "mode" and v == "HOLD" and t >= key), None)
    chain = dict(
        create=next(t for t, k, v in events if k == "create" and v["value"] == "2"),
        publish=key,
        returned=event("published", "2"),
        callback=at(1),
        injected=at(2),
        read=at(3, 5),
        accept=at(4),
        change=at(5),
        ack=ack,
        last_apply=max(apply[:, 1]) if len(apply) else None,
        late_apply=int(sum(apply[:, 1] > ack)) if ack else None,
        before_clear=at(6, 5),
        complete=bool(len(apply) and sim[-1, 1] > key),
        callbacks=int(sum((sim[:, 3] == 1) & (sim[:, 4] == 1) & (sim[:, 1] >= key))),
        cycles=int(sum(sim[:, 3] == 10)),
    )
    chain["class"] = classify(chain)
    chain["ms"] = {
        k: (chain[k] - key) * 1000
        for k in (
            "create",
            "returned",
            "callback",
            "injected",
            "read",
            "accept",
            "change",
            "ack",
            "last_apply",
            "before_clear",
        )
        if chain[k] is not None
    }
    return chain


def bands(raw, events):
    result = {}
    for key in ["ee", "policy", "ac", "bc", "odom"]:
        ts = [t for t, k, v in events if k == key and raw[0, 0] <= t < raw[-1, 0]]
        result[key] = percentiles(np.diff(ts) * 1000)
    result["control"] = percentiles(np.diff(raw[:, 0]) * 1000)
    return result


def layers(folder, model, frames, events):
    app = table(folder, "sim2")
    bridge = table(folder, "bridge")
    rx = table(folder, "rx")
    updated = table(folder, "update")
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    control = app[app[:, 3] == 10]
    if len(sim) != len(control) or not np.allclose(
        sim[:, 26:], control[:, 20:26], rtol=0, atol=1e-9
    ):
        raise ValueError("Native and probe snapshots differ")
    incoming = {r[4]: r for r in app if r[3] == 8}
    uses = {r[6]: r for r in app if r[3] == 9 and r[4] == 1}
    commands = {}
    for x in bridge:
        commands.setdefault(tuple(x[56:62]), []).append(x)
    rxt = {x[4]: x[1] for x in rx}
    upt = {x[4]: x[1] for x in updated}
    known = {}
    for _t, k, v in events:
        if k == "policy_window":
            current = v
        if k == "policy":
            known[v] = current
    phases = {v: t for t, k, v in events if k == "phase"}
    records = []
    possible = 0
    clips = 0
    for j, (f, a) in enumerate(zip(frames, control, strict=True)):
        if f["mode"] != "WBC" or f["skill"] not in ("B_hold", "R1_motion", "R1_drift", "E2_wait"):
            continue
        possible += 1
        u = uses.get(a[5])
        if u is None:
            continue
        rec = incoming.get(u[5])
        if rec is None or rec[1] > u[1] or not np.array_equal(a[8:14], rec[8:14]):
            continue
        candidates = [x for x in commands.get(tuple(rec[8:14]), []) if x[1] <= rec[1]]
        if len(candidates) != 1:
            continue
        b = candidates[0]
        if not (rxt.get(b[6], np.inf) <= upt.get(b[6], -1) <= b[1]):
            continue
        window = known.get(b[6])
        carry = bool(
            window and abs(window[0][0] - b[74]) < 1e-7 and abs(window[0][-1] - b[75]) < 1e-7
        )
        rot = np.empty(9)
        mj.mju_quat2Mat(rot, np.roll(f["mount"][3:], 1))

        def position(q, arm):
            alt = np.array(q)
            alt[19:] = arm
            return np.array(model.read(alt)["tcp"][:3])

        target = b[76:79]
        opt = position(f["q"], b[14:20])
        command = position(f["q"], b[56:62])
        applied = position(f["q"], a[8:14])
        measured = np.array(f["ee"])
        delta = 1000 * np.diff(np.stack([target, opt, command, applied, measured]), axis=0)
        clips += int(np.any(np.abs(a[32:38]) >= model.model.actuator_ctrlrange[12:, 1]))
        row = dict(
            t=f["wall"],
            phase=f["skill"],
            index=j,
            obs=b[4],
            eval=b[5],
            arm_time=b[7],
            selected=b[6],
            payload=carry,
            apply_s=u[1],
            target=target.tolist(),
            opt=opt.tolist(),
            command=command.tolist(),
            applied=applied.tolist(),
            tcp=f["ee"],
            world=delta.tolist(),
            local=(delta @ rot.reshape(3, 3)).tolist(),
            error_mrad=(1000 * (a[8:14] - a[20:26])).tolist(),
            dq=a[26:32].tolist(),
            bias=a[44:50].tolist(),
            ctrl=a[32:38].tolist(),
            force=a[38:44].tolist(),
            kp=a[50:56].tolist(),
            contacts=a[7],
            clamp=b[84],
        )
        records.append(row)
    if not records:
        raise ValueError("No command association")
    with (folder / "layers.jsonl").open("x") as out:
        for row in records:
            out.write(json.dumps(row, allow_nan=False) + "\n")

    def aggregate(rows):
        if not rows:
            return None
        return dict(
            n=len(rows),
            **{
                k: np.mean([r[k] for r in rows], axis=0).tolist()
                for k in ("world", "local", "error_mrad", "bias", "force", "ctrl", "kp", "dq")
            },
        )

    b_end = min(v for v in phases.values() if v > phases["B_hold"])
    finish = phases["E_cancel"]
    active = [r for r in records if r["phase"] in ("R1_motion", "R1_drift")]
    motion_start = phases.get("R1_motion", phases.get("R1_drift"))
    result = dict(
        rows=len(records),
        possible=possible,
        solver_matches=sum(r["payload"] for r in records),
        control_samples=len(sim),
        missing_native=0,
        mrt_received=len(rx),
        updates=len(updated),
        evaluations=len(bridge),
        clamps=bridge[-1, 84],
        ctrl_at_limit=clips,
        static=aggregate([r for r in records if b_end - 1 <= r["t"] < b_end]),
        early=aggregate([r for r in active if r["t"] < motion_start + 0.25]),
        final=aggregate([r for r in active if r["t"] >= finish - 1]),
        intervals_ms=bands(sim[(sim[:, 0] >= phases["B_hold"]) & (sim[:, 0] < b_end)], events),
    )
    return result


def response(fs, r):
    m = r["motion"][0] if r.get("motion") else None
    onset = m["solver"] if m else next(f["wall"] for f in fs if f["skill"] == "R1_drift")
    part = [f for f in fs if f["wall"] >= onset and f["skill"] in ("R1_motion", "R1_drift")]
    delta = 1000 * np.subtract([f["ee"] for f in part], part[0]["ee"])
    return dict(
        dxyz_mm=delta[-1].tolist(),
        net_angle_deg=angles(part[-1]["tcp"][3:], part[0]["tcp"][3:]),
        early_min_z_mm=min(
            d[2] for d, f in zip(delta, part, strict=True) if f["wall"] < onset + 0.25
        ),
        path_mm=np.linalg.norm(np.diff(delta, axis=0), axis=1).sum(),
        peak_mm=np.linalg.norm(delta, axis=1).max(),
    )
