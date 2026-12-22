"""R6 finger reconstruction. Time joins are causal, replay has no dispatch path."""

import csv
import subprocess
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, lines, read, require, sha, source
from review_sys0 import hand

from rua.backends.hand_history import Prefix, stream
from rua.harness.evidence import digest
from rua.harness.finger import TARGETS, FingerWatch, action, reference, select

SCENE = "f85a5138ea76e4f60fead6281dc6b03b91455c738e4a0266875d3854aef7cec1"


def episodes():
    with (source("A0") / "reconciliation.csv").open() as f:
        cases = [
            r for r in csv.DictReader(f) if r["source"] == "R6_NATIVE" and r["hand_actions"] == "3"
        ]
    require([r["slot"] for r in cases] == ["W0-02", "W0-03", "W0-04"], "R6 fingers inventory")
    audit = {r["slot"]: r for r in read(source("X0audit") / "timeline.json")}
    for record in cases:
        k = record["slot"]
        folder = R6 / "runs" / record["run"]
        m = read(folder / "manifest.json")
        meta = m["sys0"]
        for path, h in read(folder / "hashes.json").items():
            require(sha(folder / path) == h, path)
        require(
            m["harness"]["stage"] == k
            and meta["stage"] == "fingers"
            and m["runner_mode"] == "batch"
            and m["mujoco"] == mj.__version__
            and meta["model"] == sha(BENCH / "go2_x5.xml")
            and SCENE == sha(BENCH / "scene.xml")
            and all(sha(Path(p)) == h for p, h in meta["code"].items()),
            "model and provider",
        )
        trace = hand(folder)
        require(
            np.all(np.diff(trace[:, 0]) > 0)
            and np.all(np.diff(trace[:, 1]) >= 0)
            and np.isfinite(trace).all()
            and np.all(trace[:, 14] == 27),
            "invalid native trace",
        )
        require(np.array_equal(trace[:, 8:10], trace[:, 179:181]), "encoder source")
        yield record, trace, lines(folder / "ros.jsonl"), audit[k]


def prefix_at(episode, raw, issued):
    state = Prefix(episode, empty=True)
    queue = deque(raw)
    while queue and queue[0][0] <= issued:
        state.ingest(queue.popleft())
    return state, queue


def cache_comparison(episode, h, raw, issued):
    """One prefix, both decisions. Old observation only, unmodified current safety gate."""
    state, _ = prefix_at(episode, raw, issued)
    i = int(h[:, 0].searchsorted(issued, side="left")) - 1
    current = state.snapshot(i, h[i], at=issued)
    for condition in ("nominal", "stale"):
        j = (
            i
            if condition == "nominal"
            else int(h[:, 0].searchsorted(issued - 0.350, side="right")) - 1
        )
        require(0 <= j <= i, "no old reading")
        first = state.snapshot(j, h[j], at=issued)
        req = action(episode, 1, j, issued)
        common = digest(
            dict(request=req.record(), initial=reference(first), live=reference(current))
        )
        for arm in ("A", "B"):
            result, used, n = select(
                req,
                first,
                lambda: issued,
                previous_verified=True,
                reread=(lambda: current) if arm == "B" else None,
            )
            yield dict(
                episode=episode,
                condition=condition,
                arm=arm,
                prefix=common,
                cut_s=issued,
                initial_row=j,
                initial_age_ms=(issued - first.wall) * 1000,
                read_count=n,
                final_row=used.row,
                available_s=used.wall,
                final_age_ms=(issued - used.wall) * 1000,
                log_wait_ms=0,
                actual_cost_ms="NA",
                decision=result,
                would_admit=result == "OK",
                new_dispatch=0,
                physical_result="NA",
                source="OFFLINE_CACHE",
            )


def independent(folder, h, lo, hi, target):
    # Export a one-way projection. No sequence id, file path to history, control or predicates.
    folder.mkdir()
    states = h[lo:hi, np.r_[1, 16:43, 67:69, 107:109, 10, 11]]
    src = folder / "in.npz"
    dest = folder / "out.npz"
    with src.open("xb") as f:
        np.savez(f, states=states, goal_mm=round(target * 1000))
    subprocess.run(
        [
            sys.executable,
            "-I",
            str(Path("scripts/r7_physics.py").resolve()),
            src.name,
            str((BENCH / "scene.xml").resolve()),
            dest.name,
        ],
        cwd=folder,
        check=True,
        env={"OPENBLAS_NUM_THREADS": "1", "LC_ALL": "C.UTF-8"},
        stdin=subprocess.DEVNULL,
    )
    with np.load(dest, allow_pickle=False) as data:
        require(np.array_equal(data["sim"], h[lo:hi, 1]), "physical clock")
        return {name: data[name] for name in data.files}


@dataclass
class ActionTrace:
    seq: int
    issued: float
    logged: float
    seen: float
    done: float
    ack_row: int
    p_row: int
    stop: float
    cutoff: str
    prior: object
    frames: list
    request: object
    watch: object
    guard: dict
    at_p: dict


def reconstruct(episode, raw, h):
    sent = [(t, v) for t, k, v in raw if k == "hand_sent"]
    seen = [(t, v) for t, k, v in raw if k == "hand_seen"]
    done = [(t, v) for t, k, v in raw if k == "hand_effect"]
    exit_t = next(t for t, k, v in raw if k == "phase" and v == "E_cancel")
    require(len(sent) == len(seen) == len(done) == int((h[:, 3] != 0).sum()) == 3, "action count")
    for i, ((logged, body), (observed, ack), (finished, reported)) in enumerate(
        zip(sent, seen, done, strict=True)
    ):
        k = i + 1
        issued = body["issued"]
        require(
            body["seq"] == k
            and body["travel"] == TARGETS[i]
            and abs(body["gap"] - 0.001048 - 2 * TARGETS[i]) < 1e-9,
            "request",
        )
        offset = int(h[:, 0].searchsorted(issued)) - 1
        require(offset >= 0, "missing prior")
        state, queue = prefix_at(episode, raw, issued)
        prior = state.snapshot(offset, h[offset], at=issued)
        req = action(episode, k, offset, issued)
        end, reason = min(
            (req.deadline, "DEADLINE"),
            (exit_t, "EXIT"),
            (sent[k][1]["issued"], "NEXT_REQUEST") if k < 3 else (exit_t, "EXIT"),
        )
        require(issued <= logged < observed < finished < end, "request order")
        ack_row = int(h[:, 0].searchsorted(ack[0]))
        p_row = int(h[:, 0].searchsorted(reported[0]))
        require(
            np.array_equal(h[ack_row, :16], ack)
            and np.array_equal(h[p_row, :16], reported)
            and 0 <= observed - ack[0] <= 0.1
            and 0 <= finished - reported[0] <= 0.1,
            "callback identity",
        )
        high = int(h[:, 0].searchsorted(end))
        frames = []
        watch = FingerWatch(req, prior, issued)
        at_p = {}
        for f in stream(state, queue, h, offset + 1, high):
            frames.append(f)
            watch.feed(f, f.wall)
            if f.row == p_row:
                at_p = dict(
                    progress=watch.progress,
                    S=watch.single is not None,
                    T=watch.allow(f, finished, reported=True),
                    sampled_ms=(f.sim - watch.window.sim) * 1000 if watch.window else 0.0,
                )
        require(bool(at_p), "no report")
        guard = dict(
            max_feedback_age_ms=state.max_age * 1000,
            max_policy_age_ms=state.policy_age * 1000,
            max_tcp_drift_mm=state.max_drift * 1000,
        )
        yield ActionTrace(
            k,
            issued,
            logged,
            observed,
            finished,
            ack_row,
            p_row,
            end,
            reason,
            prior,
            frames,
            req,
            watch,
            guard,
            at_p,
        )
