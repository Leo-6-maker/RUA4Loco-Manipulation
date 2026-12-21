"""E003 evidence reduction. Timestamps are local monotonic receipt times unless noted."""

import json
from math import dist
from pathlib import Path

import numpy as np

from rua.studio.native_stream import Reader, archive


def usage(events):
    rows = [(t, v) for t, k, v in events if k == "usage" and v]
    if len(rows) < 2:
        return {}
    rss = [sum(proc[3] for proc in v) / 2**20 for _, v in rows]
    cpu = 0.0
    for (_, a), (_, b) in zip(rows, rows[1:], strict=False):
        prev = {i: s for i, n, s, m in a}
        cpu += sum(s - prev.get(i, s) for i, n, s, m in b)
    return dict(cpu_cores=cpu / (rows[-1][0] - rows[0][0]), peak_rss_mib=max(rss))


def rates(rows, events, dt):
    duration = rows[-1, 0] - rows[0, 0]
    elapsed = rows[-1, 1] - rows[0, 1]
    hz = {
        k + "_hz": sum(t >= rows[0, 0] and t < rows[-1, 0] and n == k for t, n, _ in events)
        / duration
        for k in ("ee", "obs", "policy", "ac", "bc")
    }
    return dict(
        **hz,
        wall_s=duration,
        sim_s=elapsed,
        rtf=elapsed / duration,
        physics_hz=elapsed / dt / duration,
        control_hz=(len(rows) - 1) / duration,
        rl_hz=(rows[-1, 2] - rows[0, 2]) / duration,
        counts=(rows[-1, 2:7] - rows[0, 2:7]).astype(int).tolist(),
    )


def check_motion(frames, events, rows, config, base=False):
    start, doc = next((t, v) for t, k, v in events if k == "send")
    targets = [
        (t, v) for t, k, v in events if t >= start and k == "target_window" and len(v[0]) > 1
    ]
    matched = [
        (t, v)
        for t, k, v in events
        if k == "policy_window"
        and t >= start
        and any(prior <= t and win == v for prior, win in targets)
    ]
    report = dict(
        sent_wall=start, targets=len(targets), matches=len(matched), selected_policy_id=None
    )
    if not matched:
        return dict(**report, qualified=False)
    first, window = matched[0]
    times, values = window
    axis = 0 if base else 2
    key = "mount" if base else "tcp"
    anchor = doc["ee"]["waypoints"][0]["position"]
    selected = [f for f in frames if f["wall"] >= first and f["desired"] is not None]
    active = rows[rows[:, 0] >= first]
    if not selected or len(active) < 2:
        return dict(**report, qualified=False)
    applied = int(active[-1, 4] - active[0, 4])
    actual = frames[-1][key][axis] - frames[0][key][axis]
    err = np.array([f["err"] for f in selected])
    rms = float(np.sqrt(np.mean(err**2)))
    peak = float(err.max())
    endpoint = matched[-1][1][1][-1]
    offset = 7 if base else 0
    requested = (
        float(endpoint[offset + axis] - values[0][offset + axis])
        if base
        else endpoint[axis] - anchor[axis]
    )
    # Require a matching response to this specific bounded request.
    valid = (
        len(values[0]) == (14 if base else 7)
        and applied > 0
        and abs(requested - config["move_m"]) < 1e-5
        and all(f["mode"] == "WBC" for f in frames)
        and actual >= config["min_progress_m"]
        and selected[-1]["controller_time"] - times[0] >= config["ramp_s"] + config["settle_s"]
        and len(selected) == sum(f["wall"] >= first for f in frames)
    )
    if not base:
        valid = (
            valid
            and rms <= config["max_track_rmse_m"] * 1000
            and peak <= config["max_track_peak_m"] * 1000
        )
    return dict(
        **report,
        qualified=bool(valid),
        wire_dim=len(values[0]),
        rx_wall=targets[0][0],
        solver_wall=first,
        rx_ms=(targets[0][0] - start) * 1000,
        solver_ms=(first - start) * 1000,
        controller_epoch_s=times[0],
        first_wire_offset_mm=dist(values[0][:3], anchor) * 1000,
        first_interval_ms=1000 * (times[1] - times[0]),
        first_interval_mm=dist(values[0][:3], values[1][:3]) * 1000,
        eef_rmse_mm=rms,
        eef_peak_mm=peak,
        progress_mm=actual * 1000,
        requested_mm=requested * 1000,
        applied_cycles=applied,
        coverage=len(selected) / sum(f["wall"] >= first for f in frames),
        measured_s=selected[-1]["controller_time"] - times[0],
        mount_displacement_mm=dist(frames[0]["mount"][:3], frames[-1]["mount"][:3]) * 1000,
    )


def assess(folder, model):
    folder = Path(folder)
    spec = json.loads((folder / "manifest.json").read_text())
    if model.digest != spec["model"]:
        raise ValueError("Wrong native model")
    cfg = spec["config"]
    events = [json.loads(line) for line in (folder / "ros.jsonl").read_text().splitlines()]
    phases = {v: t for t, k, v in events if k == "phase"}
    ends = [v for _, k, v in events if k == "exit"]
    errors = [v for _, k, v in events if k == "error"]
    record = dict(
        run=folder.name,
        trial=spec["trial"],
        schema=cfg["schema"],
        errors=errors,
        child_exits=ends,
        reported=False,
        task_success=None,
        gripper="BLOCKED_FIXED_FINGERS",
        **usage(events),
    )
    if not (folder / "sim.bin").exists():
        return record
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    if len(sim) < 2:
        return record
    all_frames = list(Reader(folder, model).read(period=0.0))
    record["finite"] = bool(np.isfinite(sim).all())
    record["time_monotonic"] = bool(np.all(np.diff(sim[:, 1]) >= 0))
    record["modes"] = [v for _, k, v in events if k == "mode"]
    record["max_sim_sample_gap_s"] = float(np.diff(sim[:, 0]).max())
    record["interventions"] = [
        s
        for s in (folder / "wbc.log").read_text(errors="replace").splitlines()
        if "requesting HOLD" in s or "[ERROR]" in s
    ]
    good = (
        not errors
        and ends == [0, 0]
        and record["finite"]
        and record["time_monotonic"]
        and not record["interventions"]
    )
    checks = []
    for name in ("B_hold", "C_track", "G_base", "E_active", "E_hold"):
        if name not in phases:
            continue
        start = phases[name]
        end = min((v for v in phases.values() if v > start), default=start)
        rows = sim[(sim[:, 0] >= start) & (sim[:, 0] < end)]
        samples = [f for f in all_frames if start <= f["wall"] < end]
        ev = [e for e in events if start <= e[0] < end]
        if len(rows) < 2 or len(samples) < 2:
            checks.append(False)
            continue
        if name == "B_hold":
            rate = rates(rows, ev, spec["timestep"])
            z = [f["imu"][2] for f in samples]
            drift = max(dist(f["ee"], samples[0]["ee"]) for f in samples)
            ee_gap = [
                dist(f["ee"], f["controller_ee"][:3]) * 1000 for f in samples if f["controller_ee"]
            ]
            max_age = max(f["feedback_age_s"] for f in samples if f["feedback_age_s"] is not None)
            startup = (
                min(rate["counts"][:4]) > 0 and rate["physics_hz"] > 0 and rate["policy_hz"] > 0
            )
            valid = (
                startup
                and end - start >= cfg["hold_s"]
                and all(f["mode"] == "WBC" for f in samples)
                and cfg["height_range_m"][0] < min(z) <= max(z) < cfg["height_range_m"][1]
                and max(z) - min(z) <= cfg["max_hold_z_span_m"]
                and drift <= cfg["max_hold_tcp_drift_m"]
                and max_age <= 0.10
                and len(ee_gap) == len(samples)
                and not rate["counts"][4]
            )
            record["startup"] = bool(startup)
            record[name] = dict(
                qualified=bool(valid),
                **rate,
                **usage(ev),
                z_span_mm=1000 * (max(z) - min(z)),
                tcp_drift_mm=1000 * drift,
                final_bias_mm=samples[-1]["err"],
                max_age_ms=1000 * max_age,
                fk_vs_ros_p95_mm=float(np.percentile(ee_gap, 95)),
                final={
                    **{k: samples[-1][k] for k in ("tcp", "imu", "base", "mount")},
                    "arm": samples[-1]["q"][19:],
                },
            )
            checks.append(valid)
        elif name in ("C_track", "G_base"):
            record[name] = check_motion(samples, ev, rows, cfg, name == "G_base")
            checks.append(record[name]["qualified"])
        elif name == "E_active":
            record[name] = dict(
                in_flight=any(k == "policy_window" and len(v[0]) > 1 for _, k, v in ev),
                duration_s=end - start,
            )
        elif name == "E_hold":
            tail = rows[rows[:, 0] >= end - 1]
            drift = float(np.max(np.abs(tail[:, 26:] - tail[0, 26:])))
            stopped = bool(
                np.array_equal(tail[0, 4:6], tail[-1, 4:6])
                and all(f["mode"] == "HOLD" for f in samples)
            )
            valid = stopped and drift <= cfg["max_hold_arm_drift_rad"] and end - start >= 1
            record[name] = dict(
                qualified=bool(valid),
                mode_latency_ms=1000 * (start - phases["E_cancel"]),
                stopped=stopped,
                arm_drift_rad=drift,
                tcp_change_mm=1000 * dist(samples[0]["ee"], samples[-1]["ee"]),
            )
            checks.append(valid)
    required = {"hold": [], "track": ["C_track", "E_active"], "base": ["G_base"]}[record["trial"]]
    record["reported"] = bool(
        good
        and all(checks)
        and all(k in record for k in ["B_hold", "E_hold", *required])
        and record.get("E_active", {}).get("in_flight", True)
    )
    return record


def reduce_trial(folder, model):
    result = assess(folder, model)
    archive(folder, model, result)
    return result


def compare_starts(first, second):
    if first.resolve() == second.resolve():
        raise ValueError("Require independent launches")
    a, b = [json.loads((p / "manifest.json").read_text()) for p in (first, second)]
    for k in ("model", "config", "native_build", "inputs"):
        if a[k] != b[k]:
            raise ValueError(f"Incomparable {k}")
    left, right = [json.loads((p / "metrics.json").read_text())["B_hold"] for p in (first, second)]
    if not (left["qualified"] and right["qualified"]):
        raise ValueError("Requires two stable holds")
    x, y = left["final"], right["final"]
    xyz = {name: dist(x[name][:3], y[name][:3]) for name in ("base", "imu", "tcp")}
    arm = max(abs(u - v) for u, v in zip(x["arm"], y["arm"], strict=True))
    ok = (
        max(xyz.values()) <= a["config"]["max_restarted_position_difference_m"]
        and arm <= a["config"]["max_restarted_arm_difference_rad"]
    )
    return dict(
        first=first.name,
        second=second.name,
        distances_m=xyz,
        arm_max_rad=arm,
        consistent=ok,
        in_process_reset_verified=False,
    )
