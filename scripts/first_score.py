"""Independent offline joins. A published request alone never counts as motion."""

import json
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from first_build import need, read, sha
from handoff_layers import stream
from native.first_math import TORQUE, VELOCITY
from review_sys0 import hand

from rua.evaluation.r2 import table


def load(p):
    h = hand(p)
    raw = np.memmap(p / "owner.map", dtype="<f8", mode="r").reshape(-1, 112)
    sent, ack, fault, n = raw[0, :4].view("<u8")
    o = raw[1 : int(n) + 1]
    s = stream(SimpleNamespace(folder=p), "steps", 184)
    t = table(p, "sim2")
    c = t[t[:, 3] == 10]
    need(len(h) == len(c) == len(o) and not fault and np.isfinite(o).all(), "stream")
    np.testing.assert_array_equal(h[:, 1], o[:, 1])
    np.testing.assert_array_equal(c[:, 4], o[:, 1])
    np.testing.assert_array_equal(c[:, 32:38], o[:, 89:95])
    np.testing.assert_array_equal(s[1:, 2], s[:-1, 78])
    np.testing.assert_allclose(s[:, 78] - s[:, 2], 0.002, atol=1e-10)
    with (p / "ros.jsonl").open() as f:
        events = list(map(json.loads, f))
    phases = {v: t for t, k, v in events if k == "phase"}
    return o, h, s, t, c, events, phases


def distances(v):
    return np.linalg.norm(v - v[0], axis=1)


def measure(p):
    spec = read(p / "manifest.json")
    o, h, s, t, c, events, ph = load(p)
    a = np.flatnonzero(o[:, 4])
    i, j = a[0], a[-1] + 1
    end = next((t for t, k, _ in events if k == "B_end"), ph["stop"])
    u = np.searchsorted(o[:, 0], ph["hold"], side="right") - 1
    k = np.searchsorted(o[:, 0], end)
    b = o[u:k]
    dt = b[-1, 0] - b[0, 0]
    m = o[a]
    adopted = np.flatnonzero(np.diff(o[:, 5], prepend=0) > 0)
    seq = o[adopted, 5].astype(int)
    need(
        np.array_equal(a, np.arange(i, j)) and not o[:, 101].any() and not o[:, 103].any(), "latch"
    )
    np.testing.assert_array_equal(seq, np.arange(1, len(seq) + 1))
    packets = np.array([[*v[:4], *v[4]] for _, key, v in events if key == "packet"])
    np.testing.assert_array_equal(packets[: len(seq), :4], o[adopted][:, [5, 7, 6, 110]])
    np.testing.assert_array_equal(packets[: len(seq), 4:], o[adopted, 95:101])
    src = m[:, 7].astype(int) - 1
    need(np.all((src >= 0) & (src < a)) and np.all(np.diff(src) >= 0), "origin")
    np.testing.assert_array_equal(m[:, 110], o[src, 1])
    need(
        np.all(o[src, 0] <= m[:, 6])
        and np.all(m[:, 6] <= m[:, 0])
        and max(m[:, 0] - o[src, 0]) <= 0.1,
        "age",
    )
    np.testing.assert_allclose(c[a, 8:14], m[:, 95:101], atol=1e-7)
    np.testing.assert_array_equal(c[a, 5], np.arange(1, len(a) + 1))
    need(np.all(c[j:, 5] == len(a)) and np.all(o[j:, 102] == 1), "late use")
    need(not np.any(c[i - 1 : j, 68:74]) and not np.any(c[i - 1 : j, 14:20]), "feedforward")
    need(
        not np.any(np.diff(c[i - 1 : j, 50:62], axis=0)) and np.all(c[i, 8:14] == c[i - 1, 8:14]),
        "entry",
    )
    demand = c[a, 50:56] * (c[a, 8:14] - m[:, 77:83]) - c[a, 56:62] * m[:, 83:89]
    residual = np.max(abs(demand - c[a, 32:38]))
    need(residual < 1e-5, "PD")
    idx = np.searchsorted(s[:, 1], m[:, 0])
    applied = np.flatnonzero((s[idx, 69:75] == m[:, 89:95]).all(axis=1))
    integrated = np.unique(idx[applied])
    need(not np.any(s[integrated, 78] <= s[integrated, 2]), "physics")
    post = o[(o[:, 0] >= ph["end"] - 1) & (o[:, 0] < ph["end"])]
    drift = max(np.ptp(post[:, 77:83], axis=0))
    entry = o[i : u + 1]
    last = b[-1]
    r = spec["stage"]
    gap = max(np.diff(b[:, 0]))
    run = dict(
        stage=r,
        run=p.name,
        seal=sha(p / "hashes.json"),
        hold_s=end - ph["hold"],
        sim_s=b[-1, 1] - b[0, 1],
        sim_Hz=np.count_nonzero((s[:, 1] >= b[0, 0]) & (s[:, 1] < b[-1, 0])) / dt,
        rl_Hz=(b[-1, 3] - b[0, 3]) / dt,
        control_Hz=(len(b) - 1) / dt,
        rtf=(b[-1, 1] - b[0, 1]) / dt,
        gap_ms=gap * 1000,
        key0=next((v for _, name, v in events if name == "getup"), None),
        first_sim=m[0, 1],
        first_wall=m[0, 0],
        sent=len(packets),
        unique=len(seq),
        cycles=len(a),
        verified=len(integrated),
        steps=len(s),
        max_age_ms=max(m[:, 0] - o[src, 0]) * 1000,
        foot_full=int(sum(h[u:k, 10] == 15)),
        hold_samples=len(b),
        contacts=max(h[u:k, 15]),
        pads=int(sum(h[u:k, 11] != 0)),
        zmin=min(b[:, 34]),
        zmax=max(b[:, 34]),
        span_mm=1000 * np.ptp(b[:, 34]),
        tcp_mm=1000 * max(distances(b[:, 8:11])),
        entry_mm=1000 * max(distances(entry[:, 8:11])),
        entry_dz_mm=1000 * (min(entry[:, 10]) - entry[0, 10]),
        j4_before=c[i - 1, 35],
        j4_first=c[i, 35],
        j3_first=c[i, 34],
        pd_residual=residual,
        arm_ratio=np.max(np.abs(m[:, 89:95]) / TORQUE),
        speed_ratio=np.max(np.abs(m[:, 83:89]) / VELOCITY),
        post_arm=drift,
        post_mm=max(distances(post[:, 8:11])) * 1000,
        exit_drop_mm=1000 * (o[j, 10] - post[-1, 10]),
        reason=next((v for _, key, v in events if key == "error"), ""),
    )
    check = dict(
        duration=run["hold_s"] >= 4 and dt >= 3.98,
        stationary=run["tcp_mm"] <= 30
        and run["span_mm"] <= 30
        and 0.15 < run["zmin"] <= run["zmax"] < 0.5,
        support=np.all(h[u:k, 10] == 15) and not run["pads"] and run["contacts"] == 4,
        timing=gap <= 0.02
        and min(np.diff(b[:, 0])) > 0
        and np.max(np.diff(b[:, 1])) <= 0.02000001
        and run["rl_Hz"] > 0,
        limits=run["arm_ratio"] < 1
        and run["speed_ratio"] < 1
        and np.max(abs(m[:, 104:110]) / TORQUE) < 1,
        exit=drift <= 0.05
        and post[-1, 0] - post[0, 0] > 0.98
        and any(key == "exit" and v == 0 for _, key, v in events),
        coverage=len(integrated) > 0
        and len(seq) > 1
        and not run["reason"]
        and c[i, 35] > 0
        and run["entry_mm"] <= 30,
    )
    run["failed"] = " ".join(key for key, v in check.items() if not v)
    endpoint = dict(tcp=last[8:11], imu=last[32:35], base=h[k - 1, 16:19], arm=h[k - 1, 35:41])
    return run, endpoint


def pairs(values):
    for (a, u), (b, v) in combinations(values.items(), 2):
        gaps = {
            key: np.linalg.norm(x - v[key]) if key != "arm" else np.max(abs(x - v[key]))
            for key, x in u.items()
        }
        yield dict(
            a=a,
            b=b,
            **gaps,
            passed=all(x <= (0.05 if key == "arm" else 0.02) for key, x in gaps.items()),
        )


def qualify(paths, stage):
    values = {}
    for p in paths:
        run, point = measure(p)
        print(run["run"], run["failed"], run["verified"], flush=True)
        # An offline sample-spacing failure has no protective stop. Finish
        # the scheduled static triplet only. It remains ineligible for Q2.
        ordinary = (
            stage == "Q1c"
            and run["stage"] == "Q1b"
            and run["failed"] == "timing"
            and run["seal"] == "703a5b3365d5116c3a20535edaacd1b325f73d9567809a5bc10973766e061a86"
        )
        need(not run["failed"] or ordinary, "prior hold")
        if run["stage"].startswith("Q1"):
            values[run["stage"]] = point
    if stage.startswith("Q1"):
        return
    result = list(pairs(values))
    need(len(result) == 3 and all(z["passed"] for z in result), "cold pairs")
    from first_path import gate

    gate(paths, stage)


if __name__ == "__main__":
    import sys

    print(measure(Path(sys.argv[1])))
