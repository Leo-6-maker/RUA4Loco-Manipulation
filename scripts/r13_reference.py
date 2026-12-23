"""No transport. Local M_ASSIST transaction store against a passive clock only."""

import json
from math import isfinite
from time import monotonic_ns
from uuid import uuid4

import numpy as np
from r7_common import read, require, rows, sha, write
from r10_pure import load, matrix
from r13_registry import R12, reserve

from rua.backends.step_runtime import Quota, StepRuntime
from rua.harness.evidence import digest


def source_stamp(frame):
    # The historical /clock adapter publishes integer nanoseconds, never raw mjData doubles.
    return round(frame.sim_s * 1e9) / 1e9


class LocalReceiver:
    """One writer. No RPC, no knowledge of ROS, no inference of native acceptance."""

    def __init__(self, api, clock, writer, seed, sink):
        self.api = api
        self.clock = clock
        self.writer = writer
        self.seq = 0
        self.pending = None
        self.stopped = False
        self.sink = sink
        self.ee = api.planner.Pose.from_state(seed["tcp"])
        self.mount = api.planner.Pose.from_state(seed["mount"])
        tcp = matrix(api, seed["tcp"])
        hold = np.repeat(
            np.r_[
                tcp[:3, 3],
                api.rotation_matrix_to_rot6d_rows(tcp[:3, :3]),
                api.WORKING_OPEN_M / api.MECHANICAL_TRAVEL_M,
            ][None],
            40,
            axis=0,
        )
        self.dual = api.document(
            hold,
            mode="M_ASSIST",
            base_poses=np.repeat(matrix(api, seed["mount"])[None], 41, axis=0),
        )
        self.world = np.r_[seed["tcp"], seed["mount"]]

    def record(self, kind, frame, key):
        require(self.clock.current(frame), "lost pause fence")
        self.sink.write(
            json.dumps(
                dict(
                    kind=kind,
                    key=key,
                    seq=self.seq,
                    step=frame.step,
                    receipt=frame.receipt_seq,
                    sim=frame.sim_s,
                    clock_s=source_stamp(frame),
                    mono_ns=monotonic_ns(),
                    scope="LOCAL_ONLY",
                )
            )
            + "\n"
        )

    def transact(self, owner, frame, operation, src, *, ee_time, obs_time):
        require(
            not self.stopped and owner == self.writer and self.clock.current(frame), "ownership"
        )
        now = source_stamp(frame)
        require(
            all(isfinite(x) and 0 <= now - x <= 0.025 for x in (src, ee_time, obs_time))
            and abs(ee_time - obs_time) <= 0.025
            and src == obs_time,
            "invalid source",
        )
        require(operation in ("install", "cancel"), "operation")
        if operation == "cancel":
            require(self.pending is not None, "no active reference")
        elif self.pending:
            require(not self.api.reference_expired(self.pending[0] + 0.4, now), "lapsed")
        rid = frame.request.run_id
        body = dict(
            self.dual if operation == "install" else {},
            _pi0294=dict(
                operation=operation, episode=rid, sequence=self.seq + 1, ttl_s=0.4, source_mpc_s=src
            ),
        )
        key = digest(body)
        binding, t0, seq = self.api.bind_packet(
            body,
            episode=rid,
            sequence=self.seq,
            now=now,
            trajectory_type=self.api.planner.TaskTrajectory,
            ee=self.ee,
            base=self.mount,
        )
        self.seq = seq
        self.record("accepted", frame, key)
        if operation == "cancel":
            require(binding is None, "unexpected trajectory")
            self.pending = None
            self.record("canceled", frame, key)
            return
        times, ee, base = binding.window(t0, 2.0, 0.05)
        window = np.array([a.as_state() + b.as_state() for a, b in zip(ee, base, strict=True)])
        require(
            window.shape == (41, 14)
            and np.allclose(window, self.world, atol=1e-8, rtol=0)
            and np.allclose(np.asarray(times) - t0, np.arange(41) * 0.05, rtol=0, atol=1e-10),
            "14D grid",
        )
        self.pending = (t0, key, binding)
        self.record("installed", frame, key)

    def preview(self, frame):
        require(
            self.clock.current(frame) and self.pending and not self.stopped, "no installed lease"
        )
        return self.api.require_live_window(self.pending[0], frame.sim_s, 25)

    def stop(self, frame):
        require(not self.pending and not self.stopped, "cancel first")
        self.stopped = True
        self.record("stop", frame, None)


def main():
    out = reserve(
        "reference-dev-ns",
        "local reference buffer, no ROS or robot",
        [
            "Serialize synthetic source stamps as integer nanoseconds as in the original clock",
            "Distinguish signed floating rounding age at tick 5128 from genuine future samples",
            "A missing receipt blocks the local adapter. No outcome grants B2, B3 or B4.",
        ],
    )
    api = load()
    path = R12 / "proposals.json"
    require(sha(path) == read(R12 / "seal.json")[path.name], "seed")
    seed = read(path)[0]
    rid = read(out / "reservation.json")["run_id"]
    owner = uuid4().hex
    end = monotonic_ns() + 10_000_000_000
    checkpoints = []
    clock = StepRuntime(rid, 1, end, lambda *_: None)

    def to(step):
        return clock.advance(Quota(rid, 1, str(step), step, end), 10000)

    with (out / "receipts.jsonl").open("x") as sink:
        local = LocalReceiver(api, clock, owner, seed, sink)
        frame = to(2500)
        frame = to(2503)
        for j in range(128):
            if j % 7 == 0:
                local.transact(
                    owner,
                    frame,
                    "install",
                    source_stamp(frame),
                    ee_time=source_stamp(frame),
                    obs_time=source_stamp(frame),
                )
            margin = local.preview(frame)
            checkpoints.append(dict(index=j, step=frame.step, lease=local.seq, **margin))
            frame = to(frame.step + 25)
        local.transact(
            owner,
            frame,
            "cancel",
            source_stamp(frame),
            ee_time=source_stamp(frame),
            obs_time=source_stamp(frame),
        )
        local.stop(frame)
    require(
        local.pending is None
        and local.stopped
        and frame.step == clock.state().step == 5703
        and local.seq == 20,
        "end",
    )
    rows(out / "schedule.csv", checkpoints)
    result = dict(
        scope="passive plant plus synthetic source clocks and fixed seed only",
        episode=seed["episode"],
        proposal=seed["request_id"],
        prior_denials=seed["reasons"],
        local_installs=local.seq - 1,
        minimum_margin_ms=min(x["expiry_margin_s"] for x in checkpoints) * 1000,
        final_clock=frame.step,
        controller_loaded=False,
        physical_response=None,
        native_ack=None,
        robot_grants=0,
    )
    write(out / "result.json", result)
    print(result)


if __name__ == "__main__":
    main()
