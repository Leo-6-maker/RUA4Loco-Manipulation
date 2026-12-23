"""Unactuated absolute-step qualification and independent trace check."""

import json
import os
import sys
from dataclasses import asdict, replace
from pathlib import Path
from time import monotonic_ns
from uuid import uuid4

import mujoco
from r7_common import lines, read, require, sha, write
from r13_registry import ROOT, WS, reserve

from rua.backends.step_runtime import PLANT, Quota, StepRuntime

SESSIONS = ((3, 28, 278), (2500, 2503))
LIB = "libmujoco.so.3.2.7"


def equal(frame):
    return (frame.step, frame.sim_s, frame.qpos, frame.qvel)


def reject(log, key, error, op):
    try:
        op()
    except error as exc:
        log[key] = str(exc)
        return
    raise AssertionError(key)


def trial(folder, targets, sink):
    rid = uuid4().hex
    end = monotonic_ns() + 10_000_000_000
    rejects = {}

    def emit(event, frame):
        sink.write(json.dumps(dict(event=event, **asdict(frame)), allow_nan=False) + "\n")
        if event == "catchup" and "busy" not in rejects:
            reject(rejects, "busy", RuntimeError, lambda: rt.advance(frame.request))

    rt = StepRuntime(rid, 1, end, emit)
    snapshots = []
    prev = None
    for i, target in enumerate(targets):
        request = Quota(rid, 1, str(i), target, end)
        ack = rt.advance(request, 1 if i == 0 and target == 3 else 10000)
        # Simulate loss of the first reply. No new grant may precede readback.
        saved = rt.query(request)
        require(ack == saved and rt.current(saved), "readback")
        if prev is not None:
            require(not rt.current(prev), "old receipt")
        prev = ack
        for label, bad in [
            ("cross", dict(run_id="other")),
            ("epoch", dict(epoch=2)),
            ("past", dict(target_step=target - 1)),
            ("expired", dict(deadline_ns=1)),
        ]:
            q = replace(request, request_id="reject", target_step=target + 1)
            candidate = replace(q, **bad)
            reject(rejects, label, ValueError, lambda q=candidate: rt.advance(q))
        reject(
            rejects,
            "conflict",
            ValueError,
            lambda req=request: rt.advance(replace(req, target_step=0)),
        )
        require(rt.advance(request) == ack, "duplicate")
        polls = 0
        while monotonic_ns() - ack.state_ns < 25_000_000 or polls < 1:
            rt.monitor()
            polls += 1
        measured = rt.state()
        emit("readback", measured)
        require(equal(ack) == equal(measured) and measured.step == target, "drift")
        snapshots.append(
            dict(
                target=target,
                error=measured.step - target,
                receipt=ack.receipt_seq,
                polls=polls,
                pause_ms=(measured.state_ns - ack.state_ns) / 1e6,
                error_ns=(measured.sim_s - target * rt.dt) * 1e9,
            )
        )
    lost = Quota(rid, 1, "unknown", targets[-1] + 1, end)
    reject(rejects, "lost", RuntimeError, lambda: rt.query(lost))
    reject(rejects, "locked", RuntimeError, lambda: rt.advance(lost))
    write(folder / (rid + ".json"), dict(run_id=rid, results=snapshots, rejected=rejects, dt=rt.dt))
    return rid


def verify():
    folder = ROOT / "B1"
    summary = read(folder / "sessions.json")
    trace = list(lines(ROOT / "clock_trace.jsonl"))
    for rid, targets in zip(summary["runs"], SESSIONS, strict=True):
        data = read(folder / (rid + ".json"))
        group = [row for row in trace if row["request"]["run_id"] == rid]
        actual = [row for row in group if row["event"] in ("single", "catchup")]
        require(len(actual) == targets[-1], "count")
        for j, row in enumerate(actual, 1):
            require(
                row["step"] == j <= row["request"]["target_step"]
                and abs(row["sim_s"] - j * data["dt"]) < 1e-9,
                "increment",
            )
        for event in ("paused", "readback"):
            entries = [r for r in group if r["event"] == event and r["step"]]
            for j, (entry, k) in enumerate(zip(entries, targets, strict=True), 1):
                require(
                    entry["step"] == k
                    and entry["receipt_seq"] == j
                    and all(
                        entry[x] == actual[k - 1][x] for x in ("request", "sim_s", "qpos", "qvel")
                    ),
                    "receipt",
                )
        require(actual[-1]["qpos"] != group[0]["qpos"], "static")
        print(rid, data["results"], data["rejected"])


def main():
    folder = reserve(
        "B1",
        "isolated passive mujoco",
        [
            "Run single-step and excess catch-up with independent sessions and quota readback",
            "Reject count-only, duplicate, stale, and lost grants and observe actual state under wall supervision",
            "Failure blocks clock integration. Success admits review of native scheduler only.",
        ],
    )
    native = WS / "src/ctrl/rl_sar/library/mujoco/lib" / LIB
    maps = {
        Path(line.split()[-1])
        for line in Path("/proc/self/maps").read_text().splitlines()
        if LIB in line
    }
    require(len(maps) == 1 and sha(next(iter(maps))) == sha(native), "MuJoCo")
    write(
        folder / "loaded.json",
        dict(
            pid=os.getpid(),
            paths=list(map(str, maps)),
            lib=sha(native),
            plant=PLANT,
            version=mujoco.mj_versionString(),
            nu=0,
        ),
    )
    with (ROOT / "clock_trace.jsonl").open("x") as sink:
        runs = [trial(folder, t, sink) for t in SESSIONS]
        wall = StepRuntime(uuid4().hex, 1, monotonic_ns() + 10_000_000, lambda *_: None)
        count = 0
        try:
            while True:
                wall.monitor()
                count += 1
        except TimeoutError:
            require(wall.state().step == 0, "watchdog")
    write(folder / "sessions.json", dict(runs=runs, wall_timeout=True, polls=count))
    verify()


if __name__ == "__main__":
    {"passive": main, "verify": verify}[sys.argv[1]]()
