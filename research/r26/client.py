"""One deterministic successor, scripted RUA handoff, isolated pipes only."""

import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np
from settle import facts, handoff

cal = json.loads(Path(__file__).with_name("cal.json").read_text())
J, D = np.array(cal["J"]), np.array(cal["drift"])
norm = np.linalg.norm
zero = np.zeros(3)


def local(delta):
    if norm(delta) > 5.001:
        raise ValueError("outside measured workspace")
    u = np.linalg.solve(J, delta - D)
    if norm(u) > 10:
        raise ValueError("reference norm")
    return u


class Client:
    def __init__(self, s, log):
        self.s = s
        self.log = log
        self.t = []
        self.x = []
        self.q = []
        self.release = None
        self.thresholds = {}
        self.dead = False
        self.last_prior = []

    def act(self, k, x, mode, arm):
        if k < 0:
            self.last = x
            self.last_prior.append(x)
            if k == -self.s["brake"] and self.s["prior"]:
                self.prior_goal = x + self.s["prior"]
                u = local(self.s["prior"])
                self.log(k, "prior", at_pre=x.tolist(), u=u.tolist())
                return 1, u
            return 0, zero
        if self.s["method"] == "same":
            if k == -1:
                raise RuntimeError("late check")
            assert mode == 2
            if k == 10:
                assert self.s.get("normal") and self.s["brake"] == 360
                if self.s["prior"]:
                    if max(norm(y - self.prior_goal) for y in self.last_prior[-101:]) > 0.5:
                        self.log(k, "deny_unfinished")
                        return 0, zero
                goal = x + self.s["delta"]
                u = local(goal - x)
                self.log(
                    k, "send", goal=goal.tolist(), x=x.tolist(), u=u.tolist(), same_session=True
                )
                return 1, u
            return 0, zero
        if mode == 3:
            assert self.release is None
            if self.dead:
                return 0, zero
            if k == 1:
                self.log(
                    k,
                    "ack_sample",
                    x=x.tolist(),
                    pre=self.last.tolist(),
                    status=handoff(True, True, False, False, None, None),
                )
            self.t.append(k / 100)
            self.x.append(x)
            self.q.append(arm)
            # Low-cost reduced forecast only after the stop has been applied.
            residual = float(52 * np.exp(-k * 0.01 / 0.22))
            m = facts(self.t, self.x, self.q, residual)
            if m:
                m.update(fixed=k >= 100, fixed120=k >= 120)
                for name in ["fixed", "quiet", "measured", "predicted", "trend"]:
                    if m[name] and name not in self.thresholds:
                        self.thresholds[name] = k
                        self.log(k, "candidate", which=name, evidence=m, x=x.tolist())
                if (
                    not self.dead
                    and self.s["method"] != "observe"
                    and m[self.s["method"]]
                    and k <= 200
                ):
                    if self.s["intent"] == "world":
                        delta = self.last + np.array(self.s["delta"]) - x
                        if norm(delta) > 5.001:
                            self.log(
                                k,
                                "ineligible",
                                goal=(self.last + self.s["delta"]).tolist(),
                                x=x.tolist(),
                                reason="outside measured workspace",
                                status=handoff(True, True, True, True, False, None),
                            )
                            self.dead = True
                            return 0, zero
                    self.release = k
                    self.log(
                        k,
                        "reobserve",
                        x=x.tolist(),
                        evidence=m,
                        decision="enter OCS2 reset, no task write",
                    )
                    return 2, zero
            return 0, zero
        assert mode == 2 and self.release and k > self.release
        if k == self.release + 500:
            delta = np.array(self.s["delta"])
            self.goal = self.last + delta if self.s["intent"] == "world" else x + delta
            try:
                u = local(self.goal - x)
                if "bias" in self.s:
                    u -= np.linalg.solve(J, self.s["bias"])
                    if norm(u) > 10 or not np.isfinite(u).all():
                        raise ValueError("corrected reference outside envelope")
            except ValueError as err:
                self.log(
                    k,
                    "ineligible",
                    goal=self.goal.tolist(),
                    x=x.tolist(),
                    reason=str(err),
                    status=handoff(True, True, True, True, False, None),
                )
                self.dead = True
                return 0, zero
            self.log(
                k,
                "send",
                goal=self.goal.tolist(),
                x=x.tolist(),
                u=u.tolist(),
                status=handoff(True, True, True, True, True, None),
            )
            return 1, u
        return 0, zero


def main():
    e = os.environ
    s = json.loads(Path("scenario.json").read_text())
    with open("client.jsonl", "x", buffering=1) as log, open("observed.csv", "x") as trace:

        def emit(k, event, **kwargs):
            print(json.dumps(dict(k=k, event=event, at=time.monotonic_ns(), **kwargs)), file=log)

        c = Client(s, emit)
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
            with os.fdopen(rr) as stream, os.fdopen(fw, "w") as output:
                prev = -s["brake"] - 1
                for line in stream:
                    trace.write(line)
                    k, stamp, x, y, z, mode, *a = map(float, line.split())
                    assert k == prev + 1 + (prev == -1)
                    prev = int(k)
                    event, u = c.act(prev, np.array([x, y, z]) * 1000, int(mode), a)
                    print(prev, event, *u, file=output, flush=True)
            assert sim.wait() == 0 and prev == s["duration"]


if __name__ == "__main__":
    main()
