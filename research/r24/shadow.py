"""Replay-only native mailbox cursor. No ROS dependencies or publisher."""

import ast
import json
import math
import struct
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from rua.evaluation.r2 import hold_chain


class HandCursor:
    """Consume contiguous immutable frames once, including every intermediate frame.
    Poll independently of arm READY. An unchanged head must still pass the age guard.
    """

    def __init__(self, first, fresh):
        self.last = first - 1
        self.fresh = fresh
        self.maximum = 0
        self.total = 0
        self.latched = False

    def poll(self, head, read, now, fault=0, pending=0):
        if self.latched:
            raise RuntimeError("latched")
        try:
            if not 1 <= head <= 65536 or head < self.last or fault or pending:
                raise RuntimeError("mailbox")
            for i in range(min(self.last + 1, head), head + 1):
                h = read(i)
                if len(h) != 43 or h[14] != 27 or h[11] or h[10] != 15 or h[15] != 4 or any(h[2:7]):
                    raise RuntimeError("bad support/authority")
                self.fresh(h, now)
                self.maximum = max(self.maximum, now - h[0])
                if i > self.last:
                    self.total += 1
                self.last = i
        except BaseException:
            self.latched = True
            raise


def original():
    src = Path("scripts/native/sys0_probe.py")
    fn = next(
        z
        for z in ast.parse(src.read_text()).body
        if isinstance(z, ast.FunctionDef) and z.name == "fresh"
    )
    scope = {"math": math}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(src), "exec"), scope)
    return scope["fresh"]


def native(o):
    (d,) = (o / "A0/runs").iterdir()

    def obj(k):
        return json.loads((d / (k + ".json")).read_text())

    def rows(k):
        return list(map(json.loads, (d / (k + ".jsonl")).read_text().splitlines()))

    history = {v["event"]: v for v in rows("early")}
    key = history["ARMABLE"]
    n = key["hand"]
    latch = history["LATCH"]["ns"] / 1e9
    ready = history["READY"]["ns"] / 1e9
    enter = history["MODE"]["ns"] / 1e9
    assert key["goal_pubs"] == 0 and key["target_pubs"] == 1 and (o / "STOP").exists()
    events = sorted(rows("ros") + obj("emergency"), key=lambda r: r[0])
    chain = hold_chain(d, events)
    assert [v for t, k, v in events if k == "key"] == list("01342")
    sim = np.fromfile(d / "sim.bin", dtype="<f8").reshape(-1, 32)
    f = obj("final22")
    assert all(f[k + "_joined"] for k in ["reader", "watch", "meter"])
    assert not f["clock"] and all(v == 0 for t, k, v in events if k == "exit")
    with (d / "hand.map").open("rb") as raw:
        end, fault, pending = struct.unpack("<QQQ", raw.read(24))
    assert not fault and not pending
    m = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(end + 1, 224))
    assert np.all(np.diff(m[n:, 0]) > 0)
    fresh = original()

    def h(i):
        return m[i, :43].tolist()

    def latest(t):
        return n + np.searchsorted(m[n:, 0], t, side="right") - 1

    now = int(latest(latch))
    assert f["hand"] == [n, n] and f["error"].find("Missing or stale") >= 0
    fresh(h(now), latch)
    try:
        fresh(h(n + 1), latch)
    except RuntimeError as ex:
        assert "stale" in str(ex)
    else:
        raise AssertionError("first unread did not expire")
    checks = [
        r["hi"] / 1e9
        for r in rows("brackets")
        if r["event"] == "POLL" and key["ns"] < r["hi"] < history["LATCH"]["ns"]
    ]
    experiments = []
    for offset in [0, 0.002, 0.005, 0.010, 0.025, 0.050, 0.100]:
        cursor = HandCursor(n, fresh)
        error = None
        try:
            cursor.poll(n, h, key["ns"] / 1e9)
            for t in [*checks, latch]:
                cursor.poll(max(n, int(latest(t - offset))), h, t)
        except RuntimeError as exc:
            error = str(exc)
        experiments.append(
            dict(
                visibility_lag_ms=offset * 1000,
                total=cursor.total,
                max_age_ms=cursor.maximum * 1000,
                error=error,
            )
        )
    assert not experiments[0]["error"] and experiments[0]["total"] == now - n + 1
    assert experiments[-1]["error"]
    count = Counter(k for _, k, _ in events)
    sel = [(t, k, v) for t, k, v in events if k in ("key", "mode", "phase", "policy", "exit", "ac")]
    out = dict(
        run=d.name,
        clock=f["clock"],
        latched=f["error"],
        downstream=f["watch"],
        model=obj("loaded"),
        start=n,
        first_unread=n + 1,
        latest_by_timestamp=now,
        age_old_ms=1000 * (latch - m[n + 1, 0]),
        age_latest_ms=1000 * (latch - m[now, 0]),
        early_ms=1000 * (ready - enter),
        trip_ms=1000 * (latch - enter),
        sample_gap_ms=max(np.diff(m[n : now + 1, 0])) * 1000,
        hand_range_mm=[min(m[n : now + 1, 7]) * 1000, max(m[n : now + 1, 7]) * 1000],
        counts=dict(count),
        arm_received=sim[-1, 3],
        arm_applied=sim[-1, 4],
        base_applied=sim[-1, 5],
        coast=sim[-1, 6],
        chain=chain,
        events=sel,
        shadow=experiments,
        polls=len(checks),
        lease=json.loads((o / "leases/A0/close.json").read_text()),
        first=rows("dual")[0],
        origin=enter,
        ready=ready,
        latch=latch,
    )
    (o / "native_summary.json").write_text(json.dumps(out, indent=2, default=lambda v: v.item()))
    print(out["age_old_ms"], out["age_latest_ms"], now, experiments[0])


if __name__ == "__main__":
    native(Path(sys.argv[1]))
