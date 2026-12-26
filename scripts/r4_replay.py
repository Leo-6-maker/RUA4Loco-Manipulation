"""Recover each historical snapshot in isolation. Preserve clocks and measured-vs-selected layers."""

import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np
from r4_custody import OFF, R2, ROOT, WS, need, read, sha

from rua.evaluation.r2 import table
from rua.evaluation.record import encode
from rua.evaluation.rr import delta
from rua.studio.native import SCENE, NativeModel


def replay(x, arm):
    proc = subprocess.run(
        ["/usr/bin/python3", "-I", "-B", str(Path(__file__).with_name("r4_worker.py")), arm],
        text=True,
        input=encode(x),
        capture_output=True,
    )
    need(proc.returncode == 0, proc.stderr)
    data = json.loads(proc.stdout)
    need(not data["middleware"], "middleware")
    return data


def extract(key):
    (d,) = R2.glob("*" + key)
    past = read(OFF / (key + ".json"))
    spec = read(d / "manifest.json")
    need(
        spec["condition"] == past["condition"] == "M0"
        and spec["block"] == "confirm"
        and spec["git_commit"] == past["version"]
        and spec["runner_mode"] == "batch",
        key,
    )
    for f, h in read(d / "hashes.json").items():
        need(sha(d / f) == h, f)
    ev = [json.loads(line) for line in (d / "ros.jsonl").read_text().splitlines()]

    def stream(k):
        return [(s, v) for s, name, v in ev if k == name]

    ((send, req),) = stream("send")
    cancel = next(t for t, v in stream("phase") if v == "E_cancel")
    wins = [(s, w) for s, w in stream("target_window") if send < s < cancel]
    t0 = wins[0][1][0][0]

    def tick(stamp, s):
        item = dict(receipt=s)
        for k in ("obs", "ee"):
            ((arrived, v),) = [(t, v) for t, v in stream(k) if v[0] == stamp]
            need(arrived <= s and v[2] == int(k == "ee"), (k, stamp))
            item.update({k: v, k + "_rx": arrived})
        return item

    ticks = [tick(w[0][0], s) for s, w in wins]
    initial = {k: next(v for s, v in reversed(stream(k)) if s < send) for k in ("obs", "ee")}
    # The first post-expiry tick is a synthetic lifecycle probe, never a historical callback.
    end = t0 + 2.5
    final = next((v[0], s) for s, v in stream("obs") if v[0] >= end + 0.1)
    ticks.append(
        tick(final[0], max(t for t, k, v in ev if k in ("obs", "ee") and v[0] == final[0]))
    )
    bridge = table(d, "bridge")
    sim = np.fromfile(d / "sim.bin", dtype="<f8").reshape(-1, 32)
    idx = int(np.where(sim[:, 0] < send)[0][-1])
    rows = [json.loads(line) for line in (d / "layers.jsonl").read_text().splitlines()]
    (layer,) = [v for v in rows if v["index"] == idx and v["payload"]]
    (b,) = [
        v
        for v in bridge
        if v[6] == layer["selected"] and v[5] == layer["eval"] and v[1] <= layer["apply_s"]
    ]
    r = b[76:83].tolist()
    pre = past["stages"]["pre"]
    need(idx == pre["idx"] and sim[idx, 0] == pre["wall"] == layer["t"], "pre index")
    # Pure forward kinematics on the archived row, never step a simulation.
    fk = NativeModel(WS / SCENE).read(sim[idx, 7:])["tcp"]
    need(fk == pre["tcp"] and pre["controller_time"] == initial["ee"][0], "pre FK/time")
    old = next(w for t, w in reversed(stream("policy_window")) if t < send)
    marker, last = next((t, w) for t, w in reversed(stream("target_window")) if t < send)
    need(old == [[b[74]], [r]] and layer["target"] == r[:3] and b[83] == 1, "old reference")
    (at,) = bridge[bridge[:, 4] == t0]
    segment = bridge[(bridge[:, 4] >= t0 - 0.25) & (bridge[:, 4] <= t0)]
    need(
        len(segment) > 1 and (segment[:, 74:84] == b[74:84]).all() and at[1] < wins[0][0],
        "singleton changed",
    )
    new = bridge[bridge[:, 74] == t0][0]

    def join(row):
        match = {}
        for k in ("rx", "update"):
            q = table(d, k)
            (v,) = q[q[:, 4] == row[6]]
            match[k] = v[1]
        need(match["rx"] <= match["update"] <= row[1], "MRT ordering")
        return dict(
            **match,
            serial=row[0],
            wall=row[1],
            observation=row[4],
            evaluation=row[5],
            policy_epoch=row[6],
            bounds=row[74:76].tolist(),
            selected=row[76:83].tolist(),
        )

    layers = past["layers"]
    policy_t, policy = next((t, w) for t, w in stream("policy_window") if t > send)
    need(
        layers["request"] == send
        and layers["planner"] == wins[0][0]
        and layers["MRT"] == new[1]
        and layers["solver"] == policy_t
        and policy == wins[0][1],
        "layer mismatch",
    )
    m = ticks[0]["ee"][1]
    need(
        all(mode == "WBC" for t, mode in stream("mode") if send - 0.25 <= t < cancel)
        and next(v for t, v in reversed(stream("mode")) if t < send) == "WBC",
        "mode",
    )
    need(all(v[2] == 1 for wall, v in stream("ee") if send - 0.05 < wall < cancel), "EE not ready")
    need(
        all(epoch < cancel for epoch, _ in wins)
        and all(tick["ee"][0] == tick["obs"][0] for tick in ticks),
        "tick clock",
    )
    observed = [v[0] for t, v in stream("obs") if send < t < cancel]
    raw_times = re.findall(
        r"\[([0-9]+\.[0-9]+)\].*Trajectory tracking (armed|finished)", (d / "wbc.log").read_text()
    )
    return dict(
        id=key,
        run=d.name,
        hash=sha(d / "hashes.json"),
        request=req,
        initial=initial,
        send=send,
        ticks=ticks,
        t0=t0,
        r=r,
        m=m,
        declared_rr=True,
        last_marker=marker,
        old=old,
        historical=[w for s, w in wins],
        control=observed,
        prior_sent=last,
        reference=dict(
            pre=join(b),
            at=join(at),
            prior_sent_error=delta(r, last[1][-1]),
            constant_rows=len(segment),
            latest_observation=observed[-1],
            support_at_pre=pre["support"],
            stamps=[v[4] for v in segment],
        ),
        pre=dict(
            idx=idx, wall=pre["wall"], fk=fk, controller=pre["controller_time"], gap=delta(r, fk)
        ),
        history=dict(
            monotonic=layers,
            log_clock=raw_times,
            first_selected=join(new),
            cancel=cancel,
            callback_monotonic=None,
            bind_monotonic=None,
            ts_planner=t0,
            consumer_eval=new[5],
            m0_gap=delta(r, m),
            ee_to_obs_stamp=ticks[0]["obs"][0] - ticks[0]["ee"][0],
            receipt_skew=ticks[0]["obs_rx"] - ticks[0]["ee_rx"],
            planner_rx_since_ee=wins[0][0] - ticks[0]["ee_rx"],
        ),
        config=sha(ROOT / "configs/experiments/E003-R4.json"),
    )


def calibrate(x):
    a = replay(x, "M0")
    b = replay(x, "M0")
    need(a == b, "same-input nondeterminism")
    times = []
    pos = []
    angle = []
    exact = True
    for (t, p), w in zip(x["historical"], a["windows"], strict=True):
        times.extend(abs(i - j) for i, j in zip(t, w["t"], strict=True))
        exact &= p == w["p"]
        for u, v in zip(p, w["p"], strict=True):
            diff = delta(u, v)
            pos.append(diff["m"])
            angle.append(diff["rad"])
    return a, dict(
        windows=len(a["windows"]),
        points=len(times),
        time_s=max(times),
        m=max(pos),
        rad=max(angle),
        exact_fields=exact and not max(times),
        repeat_equal=True,
        wire_inputs=None,
        callback_order=None,
    )


def nominal(x):
    # Independent R3-B check with original FK and nominal 10 Hz grid, without other cells.
    expected = read(OFF / (x["id"] + ".json"))["zero"]
    origin = x["pre"]["controller"]
    fk = x["pre"]["fk"]

    def sample(i):
        t = origin + i / 10
        return dict(ee=[t, fk, 1], obs=[t, x["initial"]["obs"][1], 0], receipt=x["send"] + i / 10)

    out = replay(dict(x, ticks=[sample(i) for i in range(26)]), "RR-stock")
    windows = out["windows"]
    first = out["binds"][0]["at"]
    v = []
    a = []
    for w in windows:
        dt = np.diff(w["t"])
        vel = np.diff(np.array(w["p"])[:, :3], axis=0) / dt[:, None]
        v.extend(np.linalg.norm(vel, axis=1))
        a.extend(np.linalg.norm(np.diff(vel, axis=0) / dt[1:, None], axis=1))
    prev = expected["simulated"]["RR"]
    times = [windows[0]["t"][:2], windows[-1]["t"][-2:]]
    step = delta(first, out["binds"][0]["waypoints"][1][1])
    gap = x["pre"]["gap"]
    compatible = (
        len(windows) == prev["n_windows"]
        and first == prev["first"]
        and prev["request"] == x["r"]
        and times == prev["times"]
        and abs(gap["m"] * 1000 - expected["measured_R"]["mm"]) < 1e-8
        and abs(math.degrees(gap["rad"]) - expected["measured_R"]["deg"]) < 1e-8
        and abs(1000 * step["m"] - prev["first_step"]["mm"]) < 1e-8
        and abs(math.degrees(step["rad"]) - prev["first_step"]["deg"]) < 1e-8
        and abs(max(v) - prev["max_mm_s"] / 1000) < 1e-5
        and abs(max(a) - prev["max_mm_s2"] / 1000) < 0.001
        and step["m"] > 0.01
        and max(v) > 0.0075
        and max(a) > 0.009238
        and prev["eligibility"].startswith("BLOCKED")
    )
    return out, dict(
        R3_match=bool(compatible),
        gap=gap,
        step=step,
        v=max(v),
        a_fd=max(a),
        times=times,
        historical_v=prev["max_mm_s"] / 1000,
        historical_a_fd=prev["max_mm_s2"] / 1000,
    )
