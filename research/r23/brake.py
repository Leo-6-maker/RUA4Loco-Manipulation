"""Measure remote revocation propagation plus physical stopping travel near the reach boundary."""

import json
import sys
from pathlib import Path

import numpy as np
from handoff import Gate, MobileBackend, Pose, Random, cmd, monitor, precondition, require, verify
from outcomes import writecsv


def run(seed, issued, delay):
    b = MobileBackend(seed)
    p = b.observe().objects["red_cube"].pose
    y = Random(seed + 10123).uniform(-0.04, 0.04)
    prep = cmd("prep", "approach_object", Pose(p.x - 0.35, p.y + y))
    require(not b.start(prep))
    while b.pending:
        require(not b.step().failure)
    require(not verify(prep, b.observe()))
    g = Gate("Stop")
    reach = cmd("old", "reach", b.observe().objects["red_cube"].pose)
    queue = []
    g.send(0, reach, 1, lambda p, c: queue.append((p, c)))
    require(g.consume(0, *queue.pop()))
    require(not precondition(reach, b.observe(), b.capabilities) and not b.start(reach))
    rows = []

    def sample():
        d = b.data
        rows.append(np.r_[d.time, d.site("tcp").xpos, d.qpos, d.qvel, d.ctrl])

    sample()
    try:
        for t in range(90):
            if t == issued:
                require(g.revoke(t))
            if t == issued + delay:
                require(b.pending is reach)
                b.cancel()
            if b.pending is None:
                require(not b.start(cmd("hold", "observe")))
            r = b.step()
            require(not r.failure and not monitor(reach, b.observe()))
            sample()
    finally:
        g.close()
        b.shutdown()
    return np.array(rows)


def measure(a, send, delay):
    gap = np.linalg.norm(a[:, 1:4] - a[:, 13:16], axis=1) * 1000
    path = np.linalg.norm(np.diff(a[:, 1:4], axis=0), axis=1) * 1000
    assert min(gap[: send + 1]) >= 15
    arrival = send + delay
    return dict(
        at_issue=gap[send],
        at_interrupt=gap[arrival],
        closest=min(gap[send:]),
        entered=int(min(gap[send:]) < 15),
        post_interrupt_entry=int(min(gap[: arrival + 1]) >= 15 and min(gap[arrival:]) < 15),
        travel=path[send:].sum(),
        coast=path[arrival:].sum(),
    )


def process(o, replay):
    d = o / "brake"
    if not replay:
        d.mkdir()
    rows = []
    for seed in range(101, 121):
        baseline = np.load(o / f"bmain/{seed}_moving_Check.npz")["trace"]
        for t in [54, 58, 60, 61]:
            for lag in [0, 1, 3, 5, 10]:
                path = d / f"{seed}_{t}_{lag}.npz"
                if not replay:
                    np.savez_compressed(path, trace=run(seed, t, lag))
                a = np.load(path)["trace"]
                assert np.array_equal(a[: t + lag + 1], baseline[: t + lag + 1, :44])
                rows.append(dict(seed=seed, issued=t, delay=lag, **measure(a, t, lag)))
    writecsv(o / "brake.csv", rows)
    summary = []
    for t in [54, 58, 60, 61]:
        for lag in [0, 1, 3, 5, 10]:
            x = [r for r in rows if r["issued"] == t and r["delay"] == lag]
            summary.append(
                dict(
                    tick=t,
                    lag_ms=20 * lag,
                    n=len(x),
                    entered=sum(r["entered"] for r in x),
                    after_interrupt=sum(r["post_interrupt_entry"] for r in x),
                    max_travel=max(r["travel"] for r in x),
                    max_coast=max(r["coast"] for r in x),
                )
            )
    print(json.dumps(summary, indent=1))
    writecsv(o / "brake_summary.csv", summary)


if __name__ == "__main__":
    process(Path(sys.argv[1]), "--rescore" in sys.argv)
