"""All A2 slots, raw latency validation and phase-aligned unladen C diagnostics."""

import argparse
import csv
import itertools
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
from audit_e003_r2 import distance, pose

from rua.evaluation.r1 import ROOT, angles, code, trace
from rua.evaluation.r2 import table
from rua.evaluation.r3 import qualified, timeline
from rua.evaluation.record import revision, run_dir, write_json
from rua.harness.capabilities import Capability, Evidence, Receipt, Scope
from rua.studio.native import SCENE, NativeModel, digest

R = ROOT / "outputs/E003-R3"


def read(path):
    return json.loads(path.read_text())


def phase(fs, q, start, duration, anchor, ref, limits):
    segment = [f for f in fs if start <= f["wall"] < start + duration]
    if (
        not segment
        or segment[0]["wall"] > start + 0.1
        or segment[-1]["wall"] < start + duration - 0.1
    ):
        raise ValueError("Incomplete window")
    x = q[[f["idx"] for f in segment]]
    a = np.array([f["tcp"] for f in segment])
    t = np.array([f["wall"] for f in segment])

    def span(y):
        return float(np.max(np.linalg.norm(y - y[0], axis=1)) * 1e3)

    d = np.linalg.norm(a[:, :3] - anchor[:3], axis=1) * 1000
    v = np.linalg.norm(np.diff(a[:, :3], axis=0), axis=1) * 1000 / np.diff(t)
    w = angles(a[:-1, 3:], a[1:, 3:]) / np.diff(t)
    err = angles(a[:, 3:], anchor[3:])
    tail = t >= start + duration - 1
    z = x[tail]
    p = z[:, 50:56] * (z[:, 8:14] - z[:, 20:26])
    vel = z[:, 56:62] * (z[:, 14:20] - z[:, 26:32])
    ff = z[:, 68:74]

    def avg(y):
        return y.mean(axis=0).tolist()

    return dict(
        n=len(t),
        span_s=t[-1] - t[0],
        max_gap_ms=max(np.diff(t)) * 1000,
        peak_mm=span(a[:, :3]),
        z_mm=(a[-1, 2] - a[0, 2]) * 1000,
        tail_mm=span(a[tail, :3]),
        tail_deg=max(angles(a[tail, 3:], a[tail, 3:][0])),
        angular_peak_deg=max(angles(a[:, 3:], a[0, 3:])),
        speed_peak_mm_s=max(v),
        angular_peak_deg_s=max(w),
        abs_rms_mm=np.sqrt(np.mean(d * d)),
        abs_peak_mm=max(d),
        abs_angle_deg=max(err),
        arm_drift=np.max(abs(x[:, 20:26] - x[0, 20:26]), axis=0).tolist(),
        all_joint_drift=np.max(
            abs(np.subtract([f["q"][7:] for f in segment], segment[0]["q"][7:])), axis=0
        ).tolist(),
        arm_error_rad=avg(z[:, 8:14] - z[:, 20:26]),
        velocity_target=avg(z[:, 14:20]),
        kp=avg(p),
        kd=avg(vel),
        feedforward=avg(ff),
        ctrl=avg(z[:, 32:38]),
        force=avg(z[:, 38:44]),
        bias=avg(z[:, 44:50]),
        constraint=avg(z[:, 62:68]),
        ctrl_residual=avg(z[:, 32:38] - ff - p - vel),
        bias_residual=avg(z[:, 32:38] - z[:, 44:50]),
        ctrl_limit=limits.tolist(),
        commands_at_limit=int(
            np.sum(np.any((x[:, 32:38] < limits[:, 0]) | (x[:, 32:38] > limits[:, 1]), axis=1))
        ),
        reference=ref,
        support={
            k: sum(f["support"] == k for f in segment)
            for k in ("in_window", "before", "after", "missing")
        },
        series=np.column_stack((t - start, 1000 * (a[:, 2] - a[0, 2]), d, err)).tolist(),
    )


def analyze(folder, model):
    m = read(folder / "manifest.json")
    r = read(folder / "metrics.json")
    for f, h in read(folder / "hashes.json").items():
        if digest(folder / f) != h:
            raise ValueError(f)
    record = dict(
        cohort=m.get("cohort", "initial"),
        id=folder.name[-8:],
        phase=m["block"],
        slot=m["index"],
        variant=m["group"],
        result=r["status"],
        build=m["build_id"],
        sha=m["git_commit"],
        manifest=digest(folder / "manifest.json"),
        hashes=digest(folder / "hashes.json"),
    )
    gate = R / "gates" / (folder.name + ".json")
    if not gate.exists() or not read(gate)["admit"]:
        _, sim, events, fs = trace(folder, model)
        chain = r["chain"]
        rows = sim[sim[:, 0] >= chain["publish"]]
        b = sim[[f["idx"] for f in fs if f["skill"] == "B_hold"]]
        record.update(
            publish_callback_ms=chain["ms"]["callback"],
            interventions=None,
            overflow=False,
            p95_ms=np.percentile(np.diff(b[:, 0]) * 1000, 95),
            p99_ms=np.percentile(np.diff(b[:, 0]) * 1000, 99),
            max_ms=max(np.diff(b[:, 0]) * 1000),
        )
        return dict(
            record=record,
            receipt=asdict(Receipt(folder.name, "local-5", True, False, False, False, None))
            if chain["class"] == "input_not_consumed"
            else None,
            events=timeline(folder, events),
            reason=read(gate) if gate.exists() else "gate missing",
            tail_s=rows[-1, 0] - chain["publish"],
            inc=(rows[-1, 4:7] - rows[0, 4:7]).tolist(),
            exits=r["exits"],
            chain=chain,
        )
    check = qualified(folder, m["group"])
    if check != {k: v for k, v in read(gate).items() if k != "admit"}:
        raise ValueError("Gate mismatch")
    _, sim, ev, fs = trace(folder, model)
    start = next(t for t, k, v in ev if k == "phase" and v == "R1_drift")
    ack = r["chain"]["ack"]
    raw = table(folder, "sim2")
    q = raw[raw[:, 3] == 10]
    bridge = table(folder, "bridge")
    old = bridge[(bridge[:, 1] >= start) & (bridge[:, 1] < r["chain"]["last_apply"])]
    if (
        not len(old)
        or not np.all(old[:, 83] == 1)
        or not np.allclose(old[:, 76:83], old[0, 76:83], atol=1e-8, rtol=0)
    ):
        raise ValueError("No stationary proxy")
    anchor = old[0, 76:83]
    limits = model.model.actuator_ctrlrange[12:18]
    duration = m["r3"]["wait_s"]
    waits = {
        k: phase(fs, q, t, duration, anchor, ref, limits)
        for k, t, ref in [
            ("W0", ack, "last stationary proxy only"),
            ("W1", start, "MRT singleton endpoint"),
        ]
    }
    hold = r["hold"]
    b = r["v1"]["B_hold"]
    c = r["chain"]
    record.update(
        ack_ms=hold["latency_ms"],
        last_vs_ack_ms=1000 * (c["last_apply"] - ack),
        B_peak_mm=b["tcp_drift_mm"],
        drift_mm=r["natural"]["peak_mm"],
        tcp_mm=hold["from_ack"]["peak_mm"],
        arm_rad=hold["from_ack"]["arm_rad"],
        tail_rad=hold["last_s"]["arm_rad"],
        new_arm=hold["after_ack"]["arm_applied"],
        new_base=hold["after_ack"]["base_applied"],
        interventions=len(r["v1"]["interventions"]),
        drop=check["drop"],
        overflow=check["overflow"],
        rows=r["layers"]["rows"],
        possible=r["layers"]["possible"],
        proof=digest(gate),
    )
    for k in ("physics_hz", "control_hz", "rl_hz", "cpu_cores", "peak_rss_mib", "rtf"):
        record[k] = b[k]
    for k in ("p95", "p99", "max"):
        record[k + "_ms"] = r["layers"]["intervals_ms"]["control"][k]
    for a, b, label in [
        (0, 1, "publish_callback"),
        (1, 3, "callback_read"),
        (3, 5, "read_change"),
        (5, 6, "change_ack"),
    ]:
        for key in ("ms", "cycles"):
            record[label + "_" + key] = sum(check[key][a:b])
    for k, x in waits.items():
        for metric in (
            "peak_mm",
            "z_mm",
            "tail_mm",
            "angular_peak_deg",
            "abs_rms_mm",
            "abs_angle_deg",
            "speed_peak_mm_s",
        ):
            record[k + "_" + metric] = x[metric]
    initial = pose(next(f for f in reversed(fs) if f["skill"] == "B_hold"), sim)
    return dict(
        record=record,
        receipt=asdict(Receipt(folder.name, "local-5", True, True, True, True, None)),
        windows=waits,
        initial=initial,
        chain=check,
        limits_enabled=model.model.actuator_ctrllimited[12:18].tolist(),
    )


def capabilities(rows):
    chosen = [
        x
        for x in rows
        if x["record"]["phase"] == "confirm"
        and x["record"]["variant"] == "fixed"
        and "windows" in x
    ]
    good = len(chosen) == 5
    refs = tuple(x["record"]["id"] for x in chosen)
    for cap in Capability:
        ok = good and cap in (Capability.CANCEL, Capability.JOINTS)
        tol = {
            Capability.CANCEL: (("deadline_s", 2.0), ("new_applications", 0)),
            Capability.JOINTS: (("tail_arm_rad", 0.05), ("tail_s", 1.0)),
        }.get(cap, ())
        scope = Scope(
            "Go2-X5",
            ("x5_ee",),
            "world" if cap != Capability.JOINTS else "arm joints",
            "stationary locomotion",
            "unladen",
            chosen[0]["record"]["build"] if chosen else "unknown",
            tol,
            "H0 stationary transition, seconds from observed ACK",
        )
        reason = {
            Capability.CANCEL: "Static WBC only, no active trajectory",
            Capability.JOINTS: "Final second only, excludes entry transient",
            Capability.WORLD: "No task anchor or qualified angle limit",
            Capability.TASK: "No load or task predicate",
            Capability.RESUME: "No qualified continuation",
        }[cap]
        yield asdict(
            Evidence(
                cap,
                scope,
                0.6 if cap == Capability.JOINTS else 0,
                1.6 if cap == Capability.JOINTS else 1.5,
                "verified" if ok else "unknown",
                refs,
                reason if good else "incomplete qualification",
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    model = NativeModel(parser.parse_args().workspace.resolve() / SCENE)
    out = run_dir(R, "analysis")
    print(out.name, flush=True)
    write_json(out / "meta.json", dict(**revision(), code=code(), model=model.digest))
    rows = []
    for folder in sorted((R / "runs").iterdir()):
        data = analyze(folder, model)
        write_json(out / (data["record"]["id"] + ".json"), data)
        rows.append(data)
    with (out / "runs.csv").open("x") as f:
        writer = csv.DictWriter(
            f, fieldnames=list(dict.fromkeys(k for r in rows for k in r["record"]))
        )
        writer.writeheader()
        writer.writerows(r["record"] for r in rows)
    write_json(out / "capabilities.json", list(capabilities(rows)))
    conf = [r for r in rows if r["record"]["phase"] == "confirm" and "initial" in r]
    write_json(
        out / "pairs.json",
        {
            a["record"]["id"] + "-" + b["record"]["id"]: distance(a["initial"], b["initial"])
            for a, b in itertools.combinations(conf, 2)
        },
    )
