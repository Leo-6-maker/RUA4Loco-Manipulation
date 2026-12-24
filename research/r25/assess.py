"""Native evidence. No graph entry. Align committed physical state and most recently received policy."""

import csv
import json
import math
import os
import struct
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import BENCH

from rua.evaluation.r2 import hold_chain, table


def load(p):
    return json.loads(p.read_text())


def lines(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def norm(x):
    return np.linalg.norm(x, axis=-1)


def ms(t):
    return float(t * 1e3)


def assess(o, tag, *, replay=None):
    slot = o / tag
    (d,) = (slot / "runs").iterdir()
    a = np.fromfile(d / "sim.bin", dtype="<f8").reshape(-1, 32)
    n, f, p = struct.unpack("<QQQ", (d / "hand.map").open("rb").read(24))
    assert n == len(a) and not f and not p
    h = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(n + 1, 224))[1:]
    assert np.array_equal(a[:, 7:], h[:, 16:41]) and np.array_equal(a[:, 1], h[:, 1])
    assert np.isfinite(h[:, :43]).all() and np.all(np.diff(h[:, 0]) > 0)
    ev = lines(d / "ros.jsonl")
    both = sorted(ev + load(d / "emergency.json"), key=lambda x: x[0])
    rt = lines(d / "early.jsonl")
    cur = lines(d / "cursor.jsonl")
    sup = lines(d / "supervision.jsonl")
    dual = lines(d / "dual.jsonl")
    final = load(d / "final22.json")
    s = load(d / "manifest.json")
    phases = {v: t for t, k, v in ev if k == "phase"}
    key = {v: t for t, k, v in both if k == "key"}
    times = {x["event"]: x["ns"] / 1e9 for x in rt}
    start = key["4"]
    b = phases["B_hold"]
    end = next(t for t, k, v in ev if k in ("precheck", "abort_cause"))
    release = key["2"]
    chain = hold_chain(d, both)
    ack = chain["ack"]
    raw = table(d, "sim2")
    app = raw[(raw[:, 3] == 9) & (raw[:, 4] == 1), 1]
    mode = next(x for x in rt if x.get("channel") == "mode" and x["value"] == "HOLD")
    mode_at = mode["ns"] / 1e9
    first, last = cur[0]["head"], cur[-1]["head"]
    prev = 0
    for item in cur:
        assert not item.get("error") and item["prev"] == prev and item["head"] == item["index"]
        assert item["first"] == (first if not prev else min(prev + 1, item["head"]))
        assert (
            item["oldest"] == h[item["first"] - 1, 0] and item["source"] == h[item["head"] - 1, 0]
        )
        prev = item["head"]
    m = h[first - 1 : last]
    peak = max(x["oldest_age"] for x in cur)
    cursor_ok = (
        cur[0]["done"] / 1e9 < start
        and cur[-1]["done"] / 1e9 >= ack
        and peak <= 0.1
        and np.all(m[:, 10] == 15)
        and not np.any(m[:, 11])
        and not np.any(m[:, 2:7])
        and np.all(m[:, 15] == 4)
    )
    # Only a kinematic reconstruction in a private offline MjData. Never initialize a simulator.
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    state = mj.MjData(model)
    tcp = []
    for x in m:
        state.qpos[:] = x[16:43]
        mj.mj_forward(model, state)
        tcp.append(state.site("x5_ee").xpos.copy())
    tcp = np.asarray(tcp)
    t = m[:, 0]
    mask = (t >= b) & (t < end)
    z = m[mask, 18]
    point = tcp[mask]
    drift = max(norm(point - point[0]))
    policy = [(t0, v) for t0, k, v in ev if k == "policy_window"]
    assert policy and all(len(v[0]) == 1 and len(v[1][0]) == 7 for t0, v in policy)
    index = np.searchsorted([u[0] for u in policy], t, side="right") - 1
    gap = np.full(len(m), np.nan)
    for i, j in enumerate(index):
        if j >= 0:
            gap[i] = 1000 * math.dist(tcp[i], policy[j][1][1][0][:3])
    ee = [(stamp, pose[1][:3]) for stamp, k, pose in ev if k == "ee" and b <= stamp < end]
    odom = [pose[2] for stamp, k, pose in ev if k == "odom" and b <= stamp < end]
    sensed = max(norm(np.array([v for _, v in ee]) - ee[0][1]))
    chain_ok = (
        chain["class"] == "PASS"
        and chain["callbacks"] == 1
        and len([k for _, k, v in both if k == "key" and v == "2"]) == 1
        and chain["publish"]
        <= chain["callback"]
        <= chain["read"]
        <= chain["accept"]
        <= chain["change"]
        <= mode_at
        <= ack
        and not (app > chain["change"]).any()
    )
    hold = t >= ack
    held = (t >= max(ack, phases.get("end", t[-1]) - 1)) & (t <= phases.get("end", t[-1]))
    arm = m[held, 35:41]
    arm_drift = np.max(abs(arm - arm[0])) if len(arm) else None
    steady = bool(
        t[-1] - ack >= 1.5
        and phases.get("end", 0) - ack >= 1.59
        and arm_drift <= 0.05
        and not np.ptp(a[a[:, 0] >= ack, 4:6], axis=0).any()
        and not any(k == "mode" and v != "HOLD" for tt, k, v in both if tt > ack)
    )
    watch = [x["ns"] / 1e9 for x in dual if x["event"] in ("WATCH", "FIRST")]
    clocks = load(o / "leases" / tag / "close.json")
    amax = {k: max(x[k][2] for x in dual) / 1e6 for k in ["ac", "odom"]}
    blind = max(np.diff(watch))
    clean = (
        load(o / (tag + "_after.json")) == {"processes": [], "released_after_check": 3}
        and [v for _, k, v in ev if k == "exit"] == [0, 0]
        and all(final[k + "_joined"] for k in ["reader", "watch", "meter"])
        and not clocks["fault"]
        and clocks["joined"] == [True, True]
        and not clocks["value"]
    )
    guard = (
        not any(final[k] for k in ["clock", "watch", "error"])
        and not any(x["event"] == "TRIP" for x in sup)
        and max(amax.values()) <= 100
        and blind <= 0.05
    )
    pre = load(d / "preview22.json")
    shape = {v["kind"]: v["detail"] for v in pre["rows"]}
    b_ok = bool(
        any(k == "precheck" for _, k, _ in ev)
        and end - b >= 4
        and drift <= 0.03
        and min(z) > 0.15
        and max(z) < 0.5
        and np.ptp(z) <= 0.03
        and sensed <= 0.03
        and np.ptp(odom) <= 0.03
        and times["READY"] < b
        and not a[:, 5:7].any()
    )
    fault = next(((tt, v) for tt, k, v in ev if k == "abort_cause"), None)
    diag = {}
    if fault:
        for typ in ["ee", "obs", "ac", "policy", "odom"]:
            entries = [
                x["ns"] / 1e9
                for x in [*rt, *sup]
                if x.get("channel", x.get("key")) == typ and x["ns"] < fault[0] * 1e9
            ]
            diag[typ] = [
                ms(fault[0] - max(entries)),
                ms(fault[0] - max(u for u, k, v in ev if k == typ and u < fault[0])),
            ]
    if (d / "foreground.jsonl").exists():
        front = lines(d / "foreground.jsonl")
        diag["max_queue_ms"] = max(
            (x[1] - x[0]) / 1e6 for x in front if start <= x[0] / 1e9 <= release
        )
        diag["max_backlog"] = max(x[3] for x in front)
    assert np.isfinite(gap[mask]).all()
    active = (t >= times["READY"]) & (t < release)
    hand_gap = m[active, 7] * 1000
    assert all(x["goal_pubs"] == 0 and x["target_pubs"] == 1 for x in rt if x["event"] == "ARMABLE")
    stop = o / "STOP"
    closed = stop.exists()
    if replay is not None and closed and not fault:
        # Only for offline score comparison, after the *later* episode closed the study.
        assert replay.resolve() != slot.resolve() and not replay.exists()
        stamp = int(stop.read_text().split()[0])
        closed = stamp <= clocks["done"]["ns"]
    completed = bool(
        phases.get("E_cancel", 0) - phases.get("R1_drift", math.inf) >= 3.89
        and not fault
        and load(d / "exit.json")["returncode"] == 0
        and not closed
    )
    result = dict(
        tag=tag,
        revision=s["r13"]["revision"],
        run=d.name,
        phases=phases,
        key=key,
        mode=times["MODE"],
        ready=times["READY"],
        cursor_ok=bool(cursor_ok),
        first=first,
        last=last,
        frames=last - first + 1,
        polls=len(cur),
        oldest_ms=ms(peak),
        max_source_gap_ms=ms(max(np.diff(t))),
        watch_ms=ms(blind),
        amax=amax,
        clock_ok=not final["clock"],
        guard=bool(guard),
        B=b_ok,
        precheck=end,
        B_seconds=end - b,
        B_frames=len(z),
        B_tcp_mm=1000 * drift,
        B_ee_mm=1000 * sensed,
        B_z_mm=np.ptp(z) * 1000,
        B_odom_mm=np.ptp(odom) * 1000,
        pre_geometry=shape,
        policy_count=sum(k == "policy" for _, k, _ in ev),
        natural_targets=sum(k == "target" for _, k, _ in ev),
        arm_received=int(a[-1, 3]),
        arm_applied=int(a[-1, 4]),
        base_applied=int(a[-1, 5]),
        task_writes=0,
        arm_end=m[mask][-1, 35:41].tolist(),
        tcp_end=point[-1].tolist(),
        base_end=m[mask][-1, 16:19].tolist(),
        pose_end=odom[-1],
        B_gap_mm=[min(gap[mask]), max(gap[mask])],
        ready_gap_min_mm=np.nanmin(gap[active]),
        B_under10=int(np.sum(gap[mask] <= 10)),
        pad_mm=[min(hand_gap), max(hand_gap)],
        chain=chain,
        chain_ok=bool(chain_ok),
        reader_ack_ms=ms(mode_at - release),
        hold_seconds=t[-1] - ack,
        hold_samples=int(hold.sum()),
        arm_drift_rad=arm_drift,
        steady=steady,
        clean=clean,
        completed=completed,
        fault=fault,
        diagnostic=diag,
        qualified=bool(
            cursor_ok and b_ok and guard and chain_ok and clean and steady and completed
        ),
    )
    if replay is not None:
        replay.mkdir()
        slot = replay
    with (slot / "physical.csv").open("w") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "index",
                "wall",
                "sim",
                "x_mm",
                "y_mm",
                "z_mm",
                "gap_mm",
                "pad_mm",
                "height_mm",
                "support",
                "applied",
            ]
        )
        for i, x in enumerate(m):
            w.writerow(
                [
                    first + i,
                    x[0],
                    x[1],
                    *(1000 * tcp[i]),
                    gap[i],
                    1000 * x[7],
                    1000 * x[18],
                    x[10],
                    a[first - 1 + i, 4],
                ]
            )
    (slot / "score.json").write_text(
        json.dumps(result, indent=2, default=lambda z: z.item(), allow_nan=False)
    )
    print(
        tag,
        [
            (k, result[k])
            for k in (
                "frames",
                "B",
                "guard",
                "chain_ok",
                "steady",
                "completed",
                "qualified",
                "B_gap_mm",
                "oldest_ms",
            )
        ],
    )


if __name__ == "__main__":
    assess(Path(os.environ["O"]), sys.argv[1])
