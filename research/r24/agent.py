"""Local scripted client: relative requests in world SI, one bounded reference owner."""

import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np

c = json.loads(Path(__file__).with_name("cal.json").read_text())
J = np.array(c["J"])
D = np.array(c["drift"])
norm = np.linalg.norm
zero = np.zeros(3)


def move_ee_relative(delta, frame="world", tolerance=0.0005, method="cal", adjustment=zero):
    d = np.asarray(delta, dtype=float) * 1000
    if (
        frame != "world"
        or tolerance != 0.0005
        or d.shape != (3,)
        or not np.isfinite(d).all()
        or norm(d) > 5.001
    ):
        raise ValueError("unsupported request")
    if method not in ("direct", "cal", "fixed", "bias", "online"):
        raise ValueError("method")
    u = d if method == "direct" else np.linalg.solve(J, d - D) + adjustment
    if norm(u) > 10 or not np.isfinite(u).all():
        raise ValueError("reference envelope")
    return u


class Chain:
    def __init__(self, spec, log):
        self.s = spec
        self.log = log
        self.points = []
        self.n = len(spec.get("prep", []))
        self.path = spec.get("prep", []) + spec["moves"]
        self.stopped = False

    def adjust(self, i, t, x, u):
        return u

    def act(self, t, x, r):
        self.points.append(x)
        if not self.path or self.stopped or t % 350:
            return 0, zero
        i = t // 350
        if i:
            worst = max(norm(p - self.goal) for p in self.points[-101:])
            self.log(t, "observed", goal=self.goal.tolist(), worst=worst)
            if worst > 0.5:
                self.log(t, "deny_next", reason="window")
                self.stopped = True
                return 0, zero
        if i == len(self.path):
            return 0, zero
        prep = i < self.n
        if i == self.n:
            self.goal = x
        if i == 0:
            self.goal = x
        desired = np.asarray(self.path[i])
        residual = self.goal - x
        method = "cal" if prep else self.s["method"]
        self.goal = self.goal + desired
        adj = zero
        if i > self.n:
            if method == "bias":
                adj = np.array(c["Up" if desired[2] > 0 else "Down"])
            if method == "online":
                adj = np.linalg.solve(J, residual)
        try:
            u = move_ee_relative(desired * 0.001, method=method, adjustment=adj)
            u = self.adjust(i, t, x, u)
        except ValueError as e:
            self.log(t, "deny_next", reason=str(e))
            self.stopped = True
            return 0, zero
        self.log(
            t,
            "command",
            goal=self.goal.tolist(),
            requested=desired.tolist(),
            u=u.tolist(),
            prep=prep,
        )
        return 1, u


def main():
    e = os.environ
    s = json.loads(Path("scenario.json").read_text())
    with open("client.jsonl", "x", buffering=1) as journal, open("observed.csv", "x") as trace:

        def log(t, event, **kw):
            print(json.dumps(dict(t=t, event=event, at=time.monotonic_ns(), **kw)), file=journal)

        if s.get("variant") in ("adaptive", "maintain"):
            from adapt import AdaptiveChain, Maintenance

            agent = (AdaptiveChain if s["kind"] == "chain" else Maintenance)(s, log)
        elif s["kind"] == "chain":
            agent = Chain(s, log)
        else:
            from transport import Consumer

            agent = Consumer(s, log)
        fr, fw = os.pipe()
        rr, rw = os.pipe()
        cmd = [
            e["EXE"],
            e["SCENE"],
            e["TASK"],
            str(Path.cwd() / "cache"),
            e["URDF"],
            e["PH"],
            e["SHIFT"],
            e["DURATION"],
        ]
        with subprocess.Popen(
            cmd, pass_fds=(fr, rw), env={**e, "DECISIONS": str(fr), "OBSERVATIONS": str(rw)}
        ) as sim:
            os.close(fr)
            os.close(rw)
            with os.fdopen(rr) as stream, os.fdopen(fw, "w") as commands:
                length = 0
                for line in stream:
                    trace.write(line)
                    t, clock, *rest = map(float, line.split())
                    assert t == length
                    length += 1
                    a, u = agent.act(int(t), np.array(rest[:3]) * 1000, np.array(rest[3:]) * 1000)
                    print(int(t), a, *u, file=commands, flush=True)
            assert sim.wait() == 0 and length == int(e["DURATION"]) + 1
        if hasattr(agent, "close"):
            agent.close()


if __name__ == "__main__":
    main()
