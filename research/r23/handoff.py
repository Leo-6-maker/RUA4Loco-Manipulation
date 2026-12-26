"""E002 single server, post-release race. Time is in real backend steps (20 ms).
The network only delays envelopes. No controller, plant state or clock edits.
"""

import json
import sys
from collections import deque
from dataclasses import asdict
from pathlib import Path
from random import Random

import numpy as np

from rua.backends.mobile import MobileBackend
from rua.core.types import Command, Pose, SkillRequest
from rua.harness.checks import monitor, precondition, verify
from rua.harness.handoff_window import successor
from rua.harness.revocation import Authority, Ledger, Permit

# arrival tick, old skill, receipt delay from actual terminal event (None=lost)
SCENES = {
    "clean": (None, None, 0),
    "unsent": (None, "reach", 0),
    "ahead": (25, "retract", 0),
    "late": (60, "retract", 0),
    "tail": (130, "retract", 0),
    "same": (130, "reach", 0),
    "slow": (60, "retract", 120),
    "lost": (60, "retract", None),
    "active": (0, "retract", 0),
    "mixed": (1, "retract", 0),
    "moving": (0, "reach", 0),
}
METHODS = ("XC", "Wait1", "XD", "Check", "Stop")
CANCEL, REQUEST, LIMIT = 20, 30, 330
DT = 20_000_000


def cmd(key, name, goal=None):
    return Command(SkillRequest(key, name, {"object_id": "red_cube"}, 7.0), goal)


def body(c):
    return json.dumps(asdict(c), sort_keys=True).encode()


def require(ok):
    if not ok:
        raise RuntimeError("invalid local contract")


class Gate:
    """All paths use actual upstream XC. XD also keeps its pending retirements.
    Check/Stop can consult the issuing ledger synchronously at the single consumer.
    No scenario, channel latency, future event or reference answer is passed in.
    """

    def __init__(self, method):
        require(method in METHODS)
        self.method = method
        self.book = Ledger(Authority("E002", "local", "serial", "one", "sim"))
        self.before = self.book
        self.p = None
        self.revoked = None
        self.waiting = False
        self.effect = False
        self.requested = False

    def send(self, t, c, num, send):
        p = Permit(
            self.book.authority, c.request.request_id, num, t * DT, (LIMIT + 1) * DT, "23", body(c)
        )
        require(self.book.request(p, t * DT) == "NEW")
        self.p = p
        if send:
            require(self.book.bind(p, t * DT))
            require(self.book.tick(p, 1, lambda: t * DT, lambda: True, lambda: send(p, c)))
            self.waiting = True

    def revoke(self, t):
        require(self.before.cancel(self.p, lambda: None))
        self.revoked = t
        if self.method != "XD":
            # XC baseline maintains independent intake per generation.
            self.book = Ledger(self.before.authority)
        return self.method == "Stop"

    def receipt(self, p, verified):
        if self.before.retire(p, 1):
            self.waiting = False
            self.effect = verified

    def ready(self, t, stopped):
        if stopped or self.requested:
            return False
        if self.method == "Wait1" and self.revoked is not None and t - self.revoked < 50:
            return False
        if self.method == "XD" and self.revoked is not None:
            if self.waiting:
                return False
            if (
                self.before.last
                and successor("VERIFIED", "VERIFIED" if self.effect else "UNKNOWN", stopped, True)
                != "ELIGIBLE"
            ):
                return False
        return True

    def consume(self, t, p, c):
        require(p.body == body(c))
        return self.method not in {"Check", "Stop"} or self.book.valid(p, t * DT)

    def close(self):
        self.book.close()
        if self.before is not self.book:
            self.before.close()


def trial(seed, scene, method):
    arrival, old_skill, lag = SCENES[scene]
    rng = Random(seed + 10123)
    offset = rng.uniform(-0.04, 0.04) if seed != 42 else 0.0
    if scene == "mixed":
        arrival = rng.randrange(1, 166)
        lag = rng.choice([0, 10, 50, 110, None])
    b = MobileBackend(seed)

    def obj():
        return b.observe().objects["red_cube"].pose

    xyz = obj()
    approach = cmd("prep", "approach_object", Pose(xyz.x - 0.35, xyz.y + offset))
    require(not b.start(approach))
    while b.pending:
        require(not b.step().failure)
    require(not verify(approach, b.observe()))
    gate = Gate(method)
    events = []
    samples = []
    channel = {}
    inbox = deque()
    acknowledgments = {}

    def log(event, key="", detail=None):
        events.append([t, event, key, detail])

    def sample(key):
        d = b.data
        samples.append(
            np.r_[
                d.time,
                d.site("tcp").xpos,
                d.qpos,
                d.qvel,
                d.ctrl,
                {"": 0, "old": 1, "new": 2, "idle": 3}[key],
                int(b.stopped),
            ]
        )

    def release(p, c):
        key = p.key
        log("release", key, asdict(c))
        channel.setdefault(t if key == "new" else arrival, []).append((p, c))

    def retire(p, passed):
        log("retired", p.key, passed)
        if p.key == "old" and lag is not None:
            acknowledgments[t + lag] = (p, passed)

    active = None
    t = 0
    sample("")
    log("schedule", "", [arrival, lag, offset, asdict(approach)])
    if old_skill:
        old = cmd(
            "old", old_skill, obj() if old_skill == "reach" else Pose(xyz.x, xyz.y + 0.12, 0.36)
        )
        require(not precondition(old, b.observe(), b.capabilities))
        log("issue", "old", asdict(old))
        gate.send(t, old, 1, release if arrival is not None else None)
    fail = None
    try:
        while t < LIMIT:
            if t == CANCEL and old_skill:
                log("revoke", "old")
                if gate.revoke(t) and active is not None and active.key == "old":
                    b.cancel()
                    log("interrupt", "old")
                    retire(active, False)
                    active = None
            if t in acknowledgments:
                p, verified = acknowledgments.pop(t)
                gate.receipt(p, verified)
                log("ack", p.key, verified)
            if t == REQUEST:
                log("request", "new")
            if t >= REQUEST and gate.ready(t, b.stopped):
                gate.requested = True
                gate.send(t, cmd("new", "reach", obj()), 2, release)
            for packet in channel.pop(t, []):
                log("arrive", packet[0].key)
                inbox.append(packet)
            while b.pending is None and inbox:
                p, c = inbox.popleft()
                if not gate.consume(t, p, c):
                    log("drop", p.key)
                    retire(p, False)
                    continue
                fail = (
                    precondition(c, b.observe(), b.capabilities)
                    or monitor(c, b.observe())
                    or b.start(c)
                )
                if fail:
                    log("failure", p.key, str(fail))
                    break
                active = p
                log("start", p.key)
            if fail:
                break
            if b.pending is None:
                require(not b.start(cmd("idle", "observe")))
            c = b.pending
            key = c.request.request_id
            result = b.step()
            t += 1
            sample(key)
            fail = result.failure or monitor(c, b.observe())
            if fail:
                log("failure", key, str(fail))
                b.cancel()
                break
            if result.completed and active:
                error = verify(c, b.observe())
                log("finish", key, str(error) if error else None)
                retire(active, error is None)
                active = None
        log("end")
        return np.asarray(samples), events
    finally:
        b.shutdown()
        gate.close()


def batch(out, seeds):
    out.mkdir()
    (out / "design.json").write_text(
        json.dumps(dict(scenes=SCENES, methods=METHODS, seeds=list(seeds)))
    )
    for seed in seeds:
        for scene in SCENES:
            for method in METHODS:
                a, e = trial(seed, scene, method)
                d = out / f"{seed}_{scene}_{method}"
                d.with_suffix(".json").write_text(json.dumps(e))
                np.savez_compressed(d, trace=a)
                if any(v[1] == "failure" for v in e):
                    print(d.name, e[-2], flush=True)
        print(seed, flush=True)


if __name__ == "__main__":
    batch(Path(sys.argv[1]), range(int(sys.argv[2]), int(sys.argv[3])))
