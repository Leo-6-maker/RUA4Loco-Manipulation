"""E003-R1 read-only measurements. Input times are never changed to fit motion."""

import json
import re
from collections import Counter
from hashlib import sha256
from math import dist
from pathlib import Path

import mujoco
import numpy as np

from rua.evaluation.native import assess
from rua.studio.native import digest
from rua.studio.native_stream import Reader, reference

ROOT = Path(__file__).resolve().parents[3]
CFG = json.loads((ROOT / "configs/experiments/E003.json").read_text())
V1 = "e003-fixed-25-le-f64"
COLUMNS = (
    "wall",
    "simulation",
    "inferences",
    "arm_received",
    "arm_applied",
    "base_applied",
    "coast",
)


def sources(root, files):
    return {str(p.relative_to(root)): digest(p) for p in sorted(files)}


def code():
    return sources(
        ROOT,
        [
            *(ROOT / "scripts").rglob("*.py"),
            *(ROOT / "src").rglob("*.py"),
            *[
                ROOT / i
                for i in (
                    "uv.lock",
                    "configs/experiments/E003.json",
                    "configs/experiments/E003-R1.json",
                    "docs/protocols/E003_R1.md",
                )
                if (ROOT / i).exists()
            ],
        ],
    )


def layout(spec, model):
    """Only the audited 25-coordinate schema can be decoded. No length guessing."""
    tag = spec.get("layout", V1)
    if (
        tag != V1
        or spec["model"] != model.digest
        or spec["joints"] != model.mapping
        or spec["actuator_order"] != model.drives
        or len(model.mapping) != 18
        or model.model.nq != 25
        or model.model.nu != 18
        or spec.get("nq", 25) != 25
        or spec.get("nu", 18) != 18
    ):
        raise ValueError("Unaudited model or recording layout")
    return 32


def angles(a, b):
    a, b = np.asarray(a), np.asarray(b)
    dot = np.sum(a * b, axis=-1) / np.linalg.norm(a, axis=-1) / np.linalg.norm(b, axis=-1)
    return np.degrees(2 * np.arccos(np.clip(abs(dot), 0, 1)))


def norm(v):
    return np.linalg.norm(v, axis=-1)


def rms(v):
    return float(np.mean(np.square(v)) ** 0.5)


def percentiles(x):
    if len(x) == 0:
        return None
    return dict(
        zip(("p50", "p95", "p99", "max"), np.percentile(x, [50, 95, 99, 100]).tolist(), strict=True)
    )


def errors(frames):
    if not frames:
        return None
    a = np.array([f["tcp"] for f in frames])
    b = np.array([f["desired_pose"] for f in frames])
    e = (a[:, :3] - b[:, :3]) * 1000
    d = norm(e)
    mu = e.mean(axis=0)
    resid = e - mu
    theta = angles(a[:, 3:7], b[:, 3:7])
    closure = rms(d) ** 2 - norm(mu) ** 2 - rms(norm(resid)) ** 2
    assert abs(closure) < 1e-7
    return dict(
        n=len(frames),
        bias_xyz_mm=mu.tolist(),
        bias_mm=norm(mu),
        centered_xyz_mm=np.sqrt(np.mean(resid**2, axis=0)).tolist(),
        centered_mm=rms(norm(resid)),
        rms_mm=rms(d),
        peak_mm=float(max(d)),
        initial_mm=d[0],
        end_mm=d[-1],
        delta_error_xyz_mm=(e[-1] - e[0]).tolist(),
        delta_error_mm=norm(e[-1] - e[0]),
        relative_rms_mm=rms(norm(e - e[0])),
        angle_deg_rms=rms(theta),
        angle_deg_peak=max(theta),
        closure_mm2=float(closure),
        fk_ros_p95_mm=percentiles([1000 * dist(f["ee"], f["controller_ee"][:3]) for f in frames])[
            "p95"
        ],
    )


def support(w, t):
    if t is None or w is None or not w[0]:
        return "missing"
    if t < w[0][0]:
        return "before"
    if t > w[0][-1]:
        return "after"
    return "in_window"


def eligible(f):
    return f["support"] == "in_window" and f["matched"]


def counts(rows):
    delta = rows[-1, 4:7] - rows[0, 4:7]
    return dict(zip(COLUMNS[4:], delta.astype(int).tolist(), strict=True))


def channel(c, base):
    return c["base_applied" if base else "arm_applied"] > 0 and not c["coast"]


def trace(folder, model):
    spec = json.loads((folder / "manifest.json").read_text())
    size = layout(spec, model)
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, size)
    ev = [json.loads(s) for s in (folder / "ros.jsonl").read_text().splitlines()]
    if (
        not np.isfinite(sim).all()
        or np.any(np.diff(sim[:, :7], axis=0) < 0)
        or any(a[0] > b[0] for a, b in zip(ev, ev[1:], strict=False))
    ):
        raise ValueError("Invalid counters, samples or times")
    frames = list(Reader(folder, model).read(period=0))
    if len(frames) != len(sim):
        raise ValueError("Incomplete reader")
    i = 0
    latest = {}
    for j, f in enumerate(frames):
        while i < len(ev) and ev[i][0] <= f["wall"]:
            t, k, v = ev[i]
            latest[k] = (t, v)
            i += 1
        for key in ("policy", "target"):
            rt, w = latest.get(key + "_window", (None, None))
            f[key + "_at"] = rt
            if key == "target":
                f["planning"] = reference(w, f["controller_time"]) if w else None
            else:
                f["support"] = support(w, f["controller_time"]) if f["desired"] else "missing"
                f["desired_pose"] = f["reference"][:7] if f["desired"] else None
                f["policy_age_ms"] = (
                    1000 * (f["wall"] - latest["policy"][0]) if "policy" in latest else None
                )
        f["idx"] = j
    return spec, sim, ev, frames


def motion_metrics(frames, axis, key, sign):
    a, b = frames[0], frames[-1]

    def delta(k):
        return ((np.array(b[k][:3]) - a[k][:3]) * 1000).tolist()

    return dict(
        projected_mm=sign * delta(key)[axis],
        mount_xyz_mm=delta("mount"),
        tcp_xyz_mm=delta("tcp"),
        base_xyz_mm=delta("base"),
        imu_xyz_mm=delta("imu"),
        mount_angle_deg=angles(a["mount"][3:], b["mount"][3:]),
    )


def movement(fs):
    tcp = np.array([f["ee"] for f in fs]) * 1000
    arm = np.array([f["q"][19:] for f in fs])
    xyz = np.array([f["mount"][:3] for f in fs]) * 1000

    def rotation(f):
        q = f["mount"][3:]
        mat = np.empty(9)
        mujoco.mju_quat2Mat(mat, np.array([q[3], *q[:3]]))
        return mat.reshape(3, 3)

    r0, r1 = rotation(fs[0]), rotation(fs[-1])
    p0, p1 = r0.T @ (tcp[0] - xyz[0]), r1.T @ (tcp[-1] - xyz[-1])
    v = [xyz[-1] - xyz[0], (r1 - r0) @ p0, r1 @ (p1 - p0)]
    d = tcp[-1] - tcp[0]
    return dict(
        n=len(fs),
        start=fs[0]["wall"],
        end=fs[-1]["wall"],
        net_xyz_mm=d.tolist(),
        net_mm=norm(d),
        peak_mm=max(norm(tcp - tcp[0])),
        path_mm=sum(norm(np.diff(tcp, axis=0))),
        arm_rad=np.max(abs(arm - arm[0])),
        components_mm=[x.tolist() for x in v],
        residual_mm=norm(d - sum(v)),
    )


def hold(sim, ev, frames):
    key = next(t for t, k, v in ev if k == "key" and v == "2")
    ack = next(t for t, k, v in ev if k == "mode" and v == "HOLD" and t >= key)
    end = next(t for t, k, v in ev if k == "phase" and v == "end")

    def segment(t):
        return [f for f in frames if t <= f["wall"] < end]

    req, full, tail = map(segment, [key, ack, end - 1])
    rows = sim[full[0]["idx"] : full[-1]["idx"] + 1]
    last = {}
    for j in (4, 5):
        indices = np.where((np.diff(sim[:, j]) > 0) & (sim[1:, 0] < end))[0]
        last[COLUMNS[j]] = float(sim[indices[-1] + 1, 0]) if len(indices) else None
    stable = None
    for i, t in enumerate(rows[:, 0]):
        if t + 1 > end:
            break
        sub = rows[i : np.searchsorted(rows[:, 0], t + 1)]
        if stopped(sub) and np.max(abs(sub[:, 26:] - sub[0, 26:])) <= CFG["max_hold_arm_drift_rad"]:
            stable = t
            break
    ok = (
        stopped(rows)
        and all(f["mode"] == "HOLD" for f in full)
        and movement(tail)["arm_rad"] <= CFG["max_hold_arm_drift_rad"]
    )
    return dict(
        request=key,
        confirmation=ack,
        latency_ms=1000 * (ack - key),
        last_observed_application=last,
        first_stable_1s_start=stable,
        from_request=movement(req),
        from_ack=movement(full),
        last_s=movement(tail),
        after_ack=counts(rows),
        tail_counts=counts(sim[tail[0]["idx"] : tail[-1]["idx"] + 1]),
        strict="PASS" if ok else "FAIL",
        world_lock="UNVERIFIED",
    )


def stopped(rows):
    return len(rows) >= 2 and bool(np.all(rows[:, 4:6] == rows[0, 4:6]))


def window_id(win):
    return sha256(json.dumps(win, separators=(",", ":")).encode()).hexdigest()


def clocks(fs):
    def samples(col):
        x = np.array([f[col] for f in fs], dtype=float)
        return dict(repeats=int(sum(np.diff(x) == 0)), max_gap_ms=max(np.diff(x)) * 1000)

    return dict(
        n=len(fs),
        rate_hz=(len(fs) - 1) / (fs[-1]["wall"] - fs[0]["wall"]),
        timestamps={k: samples(k) for k in ("wall", "t", "controller_time")},
        age_ms=percentiles(
            [1000 * f["feedback_age_s"] for f in fs if f["feedback_age_s"] is not None]
        ),
        policy_age_ms=percentiles(
            [f["policy_age_ms"] for f in fs if f["policy_age_ms"] is not None]
        ),
        elapsed_skew_ms=percentiles(
            [
                abs((f["t"] - fs[0]["t"]) - (f["controller_time"] - fs[0]["controller_time"]))
                * 1000
                for f in fs
            ]
        ),
        support=dict(Counter(f["support"] for f in fs)),
    )


def motion(sim, frames, ev, send, stop):
    from rua.evaluation.r1_request import match, path_at

    t, _, doc = send
    events = [x for x in ev if t <= x[0] < stop]
    pre = [f for f in frames if t - 1 <= f["wall"] < t]
    fs = [f for f in frames if t <= f["wall"] < stop]
    prior = next(v[0] for ts, k, v in reversed(ev) if ts < t and k == "ee")
    targets, matched, bad = match(events, doc, prior)
    report = dict(
        selected_id="UNVERIFIED",
        send=t,
        rejected=bad,
        unique_targets=len(targets),
        matches=len(matched),
        complete=bool(targets and len(matched) == len(targets) and not bad),
    )
    if not matched:
        return dict(**report, status="UNVERIFIED")
    epoch = next(iter(targets))
    rx, w = targets[epoch]
    origin = w[1][0]
    policy = min(matched.values())

    def age(ts):
        ee = next(v[0] for u, k, v in reversed(ev) if u <= ts and k == "ee")
        return (ee - epoch) * 1000

    windows = [
        dict(
            epoch=x,
            rx=u,
            solver=matched.get(x),
            end=v[0][-1],
            dim=len(v[1][0]),
            n=len(v[0]),
            sha256=window_id(v),
            first=v[1][0],
            last=v[1][-1],
            delta=np.subtract(v[1][-1], v[1][0]).tolist(),
        )
        for x, (u, v) in targets.items()
    ]
    active = [f for f in fs if f["wall"] >= policy]
    for f in fs:
        f["matched"] = f["policy_at"] in matched.values()
        f["command"] = path_at(doc, origin, f["controller_time"] - epoch)
    valid = [f for f in active if eligible(f)]
    available = [f for f in active if f["desired"]]
    if not valid:
        return dict(**report, status="UNVERIFIED", windows=windows)

    def between(lo, hi):
        return [f for f in valid if lo <= f["controller_time"] - epoch < hi]

    base = "base" in doc
    axis, key = (0, "mount") if base else (2, "tcp")
    pts = doc["base" if base else "ee"]["waypoints"]
    inc = 1000 * (pts[-1]["position"][axis] - pts[0]["position"][axis])
    sign = 1 if inc >= 0 else -1

    def shift(samples):
        return motion_metrics(samples, axis, key, sign)

    def applications(s):
        return counts(sim[s[0]["idx"] : s[-1]["idx"] + 1])

    jump = 1000 * dist(origin[:3], w[1][1][:3])
    interval = (w[0][1] - epoch) * 1000
    first = [f for f in fs if epoch <= f["controller_time"] <= w[0][1]]
    subset = [f for f in pre if f["desired"]]
    path = errors(valid)
    total = errors(available)
    ok = (
        channel(applications(valid), base)
        and report["complete"]
        and len(valid) == len(active)
        and all(f["mode"] == "WBC" for f in fs)
    )
    active_s = valid[-1]["controller_time"] - epoch
    tracking = (
        total["rms_mm"] <= CFG["max_track_rmse_m"] * 1000
        and total["peak_mm"] <= CFG["max_track_peak_m"] * 1000
    )
    progress = shift(valid)["projected_mm"]
    achieved = bool(
        ok
        and active_s >= CFG["ramp_s"] + CFG["settle_s"]
        and (base or tracking)
        and abs(abs(inc) - 10) < 1e-5
        and min(progress, shift(fs)["projected_mm"]) >= CFG["min_progress_m"] * 1000
    )
    return dict(
        **report,
        windows=windows,
        epoch=epoch,
        rx=rx,
        solver=policy,
        rx_age_ms=age(rx),
        solver_age_ms=age(policy),
        first_mm=jump,
        first_ms=interval,
        first_elapsed_at_solver=bool(age(policy) > interval),
        first_actual_mm=1000 * dist(first[0]["ee"], first[-1]["ee"]) if first else None,
        first_actual_n=len(first),
        first_wire_offset_mm=1000 * dist(origin[:3], path_at(doc, origin, 0)[:3]),
        prior_actual=subset[-1]["tcp"],
        prior_reference=subset[-1]["reference"],
        prior_endpoint=next(v[1][-1] for u, k, v in reversed(ev) if u < t and k == "policy_window"),
        prior_error_mm=subset[-1]["err"],
        initial_over_peak=bool(subset[-1]["err"] > 20),
        previous_to_first_mm=1000 * dist(subset[-1]["reference"][:3], origin[:3]),
        request_mm=inc,
        duration_s=active_s,
        clocks=clocks(active),
        coverage_available=len(available) / len(active),
        coverage_valid=len(valid) / len(active),
        coverage_path=len(between(0, 2.5)) / len(active),
        n_valid=len(valid),
        n_total=len(active),
        applied=applications(active),
        applied_valid_span=applications(valid),
        from_send=shift(fs),
        from_rx=shift([f for f in fs if f["wall"] >= rx]),
        from_solver=shift(active),
        from_valid=shift(valid),
        eef=dict(
            pre=errors(subset),
            available=total,
            valid=path,
            first=errors(between(0, 0.05)),
            body=errors(between(0.05, 2.5)),
            last_s=errors([f for f in valid if f["wall"] >= stop - 1]),
        ),
        activity=bool(ok and active_s > 0),
        tracking=bool(tracking),
        status="PASS" if achieved else "FAIL",
    )


def read_trial(folder, model):
    spec, sim, ev, frames = trace(folder, model)
    phases = {v: t for t, k, v in ev if k == "phase"}

    def phase(name):
        return [f for f in frames if f["skill"] == name]

    b = phase("B_hold")
    sends = [x for x in ev if x[1] == "send"]
    moves = [motion(sim, frames, ev, x, min(t for t in phases.values() if t > x[0])) for x in sends]
    log = (folder / "wbc.log").read_text(errors="replace")
    old = assess(folder, model)
    return dict(
        run=folder.name,
        trial=spec["trial"],
        v1=old,
        startup=[v for _, k, v in ev if k == "key"],
        sim=dict(
            samples=len(sim),
            hz=(len(sim) - 1) / (sim[-1, 0] - sim[0, 0]),
            max_gap_ms=1000 * max(np.diff(sim[:, 0])),
        ),
        hold_clocks=clocks(b),
        hold_bias=errors([f for f in b if f["desired"] and f["wall"] >= b[-1]["wall"] - 1]),
        hold=hold(sim, ev, frames),
        motion=moves,
        ros_armed_s=re.findall(r"\[([0-9]+\.[0-9]+)\].*Trajectory tracking armed", log),
        load={
            k: log.count(k)
            for k in [
                "task_floating.info",
                "arx5_ac1_floating.urdf",
                "Failed to set threads priority",
                "Loaded at least one default value in matrix",
                "5 5 0 2 0 0",
                "EE reference manager",
            ]
        },
    ), frames


def restarts(records):
    import itertools

    pairs = []
    for a, b in itertools.combinations(records, 2):
        x, y = [z["v1"]["B_hold"]["final"] for z in (a, b)]
        delta = {k: 1000 * dist(x[k][:3], y[k][:3]) for k in ("base", "imu", "mount", "tcp")}
        rot = {k: angles(x[k][3:], y[k][3:]) for k in delta}
        arm = max(abs(np.subtract(x["arm"], y["arm"])))
        ok = (
            arm <= CFG["max_restarted_arm_difference_rad"]
            and max(delta[k] for k in ("base", "imu", "tcp"))
            <= 1000 * CFG["max_restarted_position_difference_m"]
        )
        pairs.append(
            dict(
                a=a["run"],
                b=b["run"],
                xyz_mm=delta,
                angles_deg=rot,
                arm_rad=arm,
                status="PASS" if ok else "FAIL",
            )
        )
    return pairs
