"""Matched E002 delayed delivery. Only MobileBackend, without any native transports."""

import hashlib
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from time import monotonic_ns
from uuid import uuid4

from rua.agents.scripted import run_plan
from rua.backends.mobile import MobileBackend
from rua.core.types import HarnessConfig, SkillRequest
from rua.harness.revocation import Authority, Ledger, Permit
from rua.harness.runtime import Runtime
from rua.studio.session import CONFIG, TASKS, assess

HISTORIES = {"clean": None, "retired_then_fresh": "approach_object", "fresh_same_geometry": "reach"}


def packet(a, n, skill, now):
    req = SkillRequest(uuid4().hex, skill, {"object_id": "red_cube"}, CONFIG["skill_timeout_s"])
    payload = json.dumps(asdict(req), sort_keys=True).encode()
    return req, Permit(
        a, req.request_id, n, now, now + int(CONFIG["harness"]["max_sim_s"] * 1e9), "v1", payload
    )


def flush(g, enforce, queue, clock, consume):
    """One serial provider. Both arrivals are enqueued before either provider call."""
    for req, p in queue:
        if enforce and (not g.valid(p, clock()) or not g.bind(p, clock())):
            continue
        consume(req)


class Recorder(MobileBackend):
    def __init__(self, seed):
        self.frames = []
        self.calls = []
        super().__init__(seed, CONFIG["fault"])

    def sample(self):
        d = self.data
        return dict(
            t=float(d.time),
            q=d.qpos.tolist(),
            v=d.qvel.tolist(),
            xyz=d.site("tcp").xpos.tolist(),
            cube=d.qpos[9:12].tolist(),
            contacts=sorted(self.contacts()),
            stop=self.stopped,
        )

    def start(self, cmd):
        error = super().start(cmd)
        self.calls.append(
            dict(
                req=asdict(cmd.request),
                accepted=error is None,
                step=len(self.frames),
                before=self.sample(),
                goal=asdict(cmd.goal) if cmd.goal else None,
            )
        )
        return error

    def step(self):
        s = super().step()
        self.frames.append(dict(call=len(self.calls) - 1, **self.sample()))
        return s


class QueueRuntime(Runtime):
    """Interpose once at the scripted reach boundary. Retain all original recovery paths."""

    def call(self, skill, arguments):
        if self.incoming is None:
            return super().call(skill, arguments)
        req, self.incoming = self.incoming, None
        assert (skill, arguments) == (req.skill_name, req.arguments)
        return self.execute(req)

    def run_skill(self, name, arguments):
        if name != "reach" or self.barrier is not None:
            return super().run_skill(name, arguments)
        b = self.backend
        self.barrier = dict(step=len(b.frames), state=b.sample(), events=[])
        ev = self.barrier["events"]
        a = Authority(uuid4().hex, uuid4().hex, "provider", uuid4().hex, "one")
        g = Ledger(a)
        queue = []

        def enqueue(skill):
            req, p = packet(a, len(queue) + 1, skill, monotonic_ns())
            assert g.request(p, monotonic_ns()) == "NEW"
            ev.append(
                dict(
                    event="enqueue",
                    req=asdict(req),
                    authority=asdict(a),
                    seq=p.seq,
                    since=p.since,
                    until=p.until,
                    step=len(b.frames),
                )
            )
            queue.append((req, p))
            return p

        try:
            if self.delayed:
                old = enqueue(self.delayed)
                assert g.cancel(
                    old,
                    lambda: ev.append(
                        dict(event="withdraw", key=old.key, step=len(b.frames), ns=monotonic_ns())
                    ),
                )
            fresh = enqueue(name)
            ev.append(dict(event="release_fifo", step=len(b.frames), ns=monotonic_ns()))
            replies = {}

            def deliver(req):
                self.incoming = req
                replies[req.request_id] = Runtime.run_skill(self, req.skill_name, req.arguments)

            flush(g, self.enforce, queue, monotonic_ns, deliver)
            return replies[fresh.key]
        finally:
            g.close()


def episode(seed, delayed, enforce):
    b = Recorder(seed)
    try:
        r = QueueRuntime(
            b, HarnessConfig(**CONFIG["harness"]), skill_timeout_s=CONFIG["skill_timeout_s"]
        )
        r.enforce, r.delayed, r.barrier, r.incoming = enforce, delayed, None, None
        initial = b.sample()
        start = monotonic_ns()
        reported = run_plan(TASKS["mobile_reach"], r)
        elapsed = monotonic_ns() - start
        return dict(
            initial=initial,
            final=b.sample(),
            calls=b.calls,
            frames=b.frames,
            events=[asdict(e) for e in r.events],
            step_s=b.model.opt.timestep,
            barrier=r.barrier,
            reported=reported,
            score=assess(b, "mobile_reach"),
            wall_ns=elapsed,
            retries=r.retries,
            replans=r.replans,
        )
    finally:
        b.shutdown()


def run(folder, seed, case, arm):
    if (
        seed not in CONFIG["seeds"]
        or case not in HISTORIES
        or arm not in ("baseline", "owner_check")
    ):
        raise ValueError("outside design")
    path = folder / f"{seed}-{case}-{arm}.json"
    with path.open("x") as f:
        f.flush()
        os.fsync(f.fileno())
        data = episode(seed, HISTORIES[case], arm == "owner_check")
        data.update(
            seed=seed,
            case=case,
            arm=arm,
            build=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        )
        json.dump(data, f, allow_nan=False, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    print(path.name, len(data["frames"]), data["score"]["task_success"], flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]), int(sys.argv[2]), *sys.argv[3:])
