"""Two processes with deterministic transport in simulated 10 ms ticks.
Cancellation is an independent packet. Only the consumer can replace a reference.
"""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from agent import J, move_ee_relative, norm, zero


def schedule(s):
    # One predecessor. The second step is not allowed out until the measured first hold passes.
    case = s["case"]
    return dict(
        pre=(354, 352), late=(350, 352), running=(350, 450), tail=(350, 530), legal=(350, None)
    )[case]


def producer(s):
    assert input() == "ready"
    print("ready", flush=True)
    release, revoke = schedule(s)
    wait = s["method"] in ("XD", "XG", "XS")
    with open("producer.jsonl", "x", buffering=1) as out:
        accepted = False
        pending = False
        cancelled = False
        queued = False
        for raw in sys.stdin:
            t, ready, retired = json.loads(raw)
            sent = []
            if t == 350:
                accepted = ready
                pending = ready
            if accepted and t == revoke:
                cancelled = True
                if s["method"] != "XA":
                    pending = False
                queued = True
                sent.append("cancel")
            if pending and t == release and (not cancelled or s["method"] == "XA"):
                pending = False
                sent.append("old")
            if queued and (not wait or retired):
                sent.append("new")
                queued = False
            if sent:
                print(json.dumps(dict(t=t, release=sent, retired=retired)), file=out)
            print(json.dumps(sent), flush=True)


class Consumer:
    def __init__(self, spec, log):
        self.p = subprocess.Popen(
            [sys.executable, "-B", __file__],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.log = log
        self.s = spec
        self.method = spec["method"]
        self.mail = []
        self.queue = []
        self.samples = []
        print("ready", file=self.p.stdin, flush=True)
        assert self.p.stdout.readline().strip() == "ready"
        self.retired = False
        self.revoked = False
        self.busy = 0
        self.active = None
        self.first = False

    def act(self, t, x, r):
        if t == 0:
            self.origin = x
        self.samples.append(x)
        if t == 350:
            self.first = max(norm(y - self.origin - [0, 0, 5]) for y in self.samples[-101:]) <= 0.5
            self.correction = np.linalg.solve(J, self.origin + [0, 0, 5] - x)
            self.log(t, "gate", ok=bool(self.first), correction=self.correction.tolist())
        if self.active and t >= self.busy:
            spread = max(norm(y - x) for y in self.samples[-21:])
            if spread <= 0.15:
                self.log(t, "settled", packet=self.active, spread=spread)
                self.active = None
        # Retirement requires actual downstream drain, a stationary tip and no predecessor in flight.
        if (
            self.revoked
            and not self.retired
            and not self.active
            and "old" not in self.queue
            and all(m != "old" for _, m in self.mail)
        ):
            self.retired = True
            self.log(t, "retired")
        print(json.dumps([t, bool(self.first), self.retired]), file=self.p.stdin, flush=True)
        for packet in json.loads(self.p.stdout.readline()):
            delay = (
                40
                if packet == "old" and self.s["case"] == "late"
                else (self.s["lag"] if packet == "cancel" else 0)
            )
            self.log(t, "released", packet=packet, due=t + delay)
            self.mail.append((t + delay, packet))
        if t == 0:
            self.queue.append("first")
        for due, m in self.mail[:]:
            if due != t:
                continue
            self.mail.remove((due, m))
            self.log(t, "delivered", packet=m)
            if m == "cancel":
                self.revoked = True
                if self.method == "XS" and self.active == "old" and t < self.busy - 100:
                    self.log(t, "cut", packet="old", x=x.tolist(), r=r.tolist())
                    self.active = "braking"
                    self.busy = t + 100
                    return 2, zero
            else:
                self.queue.append(m)
        if not self.active and self.queue:
            packet = self.queue.pop(0)
            if packet == "old" and self.revoked and self.method in ("XG", "XS"):
                self.log(t, "veto", packet=packet)
                return 0, zero
            d = self.origin + [0, 0, 6] - x if packet == "new" else np.array([0, 0, 5])
            try:
                u = move_ee_relative(
                    d * 0.001, adjustment=self.correction if packet == "old" else zero
                )
            except ValueError as exc:
                self.log(t, "deny", packet=packet, reason=str(exc), d=d.tolist())
                return 0, zero
            self.log(t, "consume", packet=packet, d=d.tolist(), x=x.tolist(), u=u.tolist())
            self.busy = t + 350
            self.active = packet
            return 1, u
        return 0, zero

    def close(self):
        self.p.stdin.close()
        assert self.p.wait(timeout=2) == 0


if __name__ == "__main__":
    producer(json.loads(Path("scenario.json").read_text()))
