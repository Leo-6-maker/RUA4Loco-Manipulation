"""Transport-free public streams for the R8 contract. No outcome labels enter Runtime."""

import os
import time
from dataclasses import asdict, dataclass, replace
from functools import lru_cache

from rua.evaluation.finger_fixture import Fixture
from rua.harness.evidence import Request, canonical, digest
from rua.harness.finger import BASE, action
from rua.harness.handoff import INERT, VERSION, Evidence, Scope
from rua.harness.handoff_effect import Segment, verify


def receiver(path, now=time.monotonic, *, acknowledge=True):
    def receive(req, token):
        data = dict(token=token, received=now(), mono_ns=time.monotonic_ns(), request=req.record())
        with path.open("a") as out:
            out.write(canonical(data) + "\n")
            out.flush()
            os.fsync(out.fileno())
        return (req.request, token) if acknowledge else None

    return receive


@dataclass
class Run:
    scope: Scope
    request: Request
    time: float
    public: Evidence
    prefix: tuple
    shadow: list

    def now(self):
        return self.time

    def see(self):
        return self.public

    def reread(self):
        f = self.prefix[-1].samples[-1]
        extra = tuple(
            replace(f, row=f.row + i, sim=f.sim + 0.002 * i, wall=f.wall + 0.002 * i)
            for i in range(1, 61)
            if f.wall + 0.002 * i <= self.time
        )
        prefix = (
            *self.prefix[:-1],
            replace(self.prefix[-1], samples=self.prefix[-1].samples + extra),
        )
        e = self.public
        self.public, self.shadow = verify(
            self.scope,
            e.predecessor,
            e.parent,
            e.reference,
            prefix,
            e.deadline,
            status=e.provider_status,
        )
        return self.public


@lru_cache
def stream():
    source = Fixture()
    result = []
    for i in (1, 2, 3):
        prior = source.frame
        source.start(action(source.episode, i, prior.row, prior.wall))
        samples = []
        for f, reported in source.stream():
            samples.append(f)
            if reported:
                break
        result.append(Segment(prior, tuple(samples), reported))
    return tuple(result)


def perturb(segment, kind):
    data = list(segment.samples)
    f = data[-1]
    for j in range(1, 31):
        data.append(replace(f, wall=f.wall + j * 0.002, sim=f.sim + j * 0.002, row=f.row + j))
    # The last 106 samples cover the first target reading and 210 ms of dwell.
    if kind in ("echo", "spike"):
        start = segment.prior.enc[0]
        for j, t in enumerate(data):
            if kind == "spike" and j == len(data) - 106:
                continue
            data[j] = replace(t, enc=(start, start), gap=BASE + 2 * start)
    if kind == "gap":
        data = [replace(t, row=t.row + int(j >= len(data) - 51)) for j, t in enumerate(data)]
    if kind == "protection":
        data[-1] = replace(data[-1], protected=True)
    if kind == "unknown":
        data[-1] = replace(data[-1], payload="unknown")
    return replace(segment, samples=tuple(data))


def scenario(mode, kind="valid", *, entry=False):
    scope = Scope("inert-v01", "synthetic", INERT, VERSION, mode)
    key = "public-hand"
    if entry:
        f = stream()[0].prior
        deadline = f.wall + 0.5
        public = Evidence(
            scope,
            "stand-0",
            "stance",
            f.row,
            f.wall,
            key,
            digest(asdict(f)),
            "COMPLETED",
            "PASS" if f.standing and f.feet == 15 else "UNKNOWN",
            "VALID",
            f.protected,
            f.owner,
            f.payload,
            1,
            deadline,
        )
        req = Request(
            scope.episode,
            "fingers-1",
            public.parent,
            "fingers",
            {},
            key,
            deadline,
            "finger_slide",
            version=VERSION,
        )
        return Run(scope, req, f.wall, public, (), [])
    steps = stream() if mode == "MACRO" else stream()[1:2]
    steps = (*steps[:-1], perturb(steps[-1], kind))
    stamp = steps[-1].samples[-1].wall
    deadline = stamp + 0.5
    pred, skill, args = (
        ("fingers", "observe", {}) if mode == "MACRO" else ("close", "reopen", {"target_m": 0.040})
    )
    public, summary = verify(scope, pred, pred + "-1", key, steps, deadline, status="COMPLETED")
    req = Request(
        scope.episode,
        "next-2",
        public.parent,
        skill,
        args,
        key,
        deadline,
        "finger_slide",
        version=VERSION,
    )
    return Run(scope, req, stamp + (0.12 if kind == "stale" else 0), public, steps, summary)
