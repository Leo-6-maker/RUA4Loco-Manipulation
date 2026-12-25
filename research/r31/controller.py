"""Online R31 script. Reads the same live feed for every policy. No access to physics files."""

import json
import math
import time
from pathlib import Path

BIAS = (0.00031, 0.00006, 0.0)


def choose(strategy, residual, window, valid, phase, threshold):
    if not valid:
        return "inhibit"
    if phase == "recovery":
        if strategy == "K" or (strategy == "R" and residual >= threshold):
            return "restore"
        return "hold"
    if strategy == "S":
        return "silent"
    if strategy != "F" and window > 0.5:
        return "refuse"
    return "advance"


STRONG = (0.00045, -0.00004, 0.0)
FAR = (0.00060, -0.00014, 0.0)


def compensation(policy, err):
    if policy == "K":
        return STRONG
    return BIAS if err < 0.9 else (STRONG if err < 2 else FAR)


class Script:
    def __init__(self, cfg, emit):
        self.c = cfg
        self.emit = emit
        self.f = Path("decisions.jsonl").open("x", buffering=1)
        self.h = {}
        self.v = 1
        self.retired = False
        self.last = 0
        self.count = 0
        self.b = 360 + cfg["wait"]
        self.a = self.b - 380 if cfg["wait"] >= 390 else -1000
        self.end = self.b + (740 if cfg["task"] == "via" else 360)
        self.packet(1, 1, 0, 5, (0.0, 0.0, 0.0))

    def log(self, event, **kwargs):
        print(json.dumps(dict(event=event, **kwargs), allow_nan=False), file=self.f)

    def packet(self, op, key, when, z, bias=BIAS, version=None):
        self.emit(op, key, self.v if version is None else version, when, 0, z * 0.001, 2, bias)
        if op == 1 and version is None:
            self.last = when
            self.count += 1

    def observe(self, row):
        t, wall, x, y, z, epoch, n, status, peak, mode, *_ = row
        t = int(t)
        if t < 0:
            return
        self.h[t] = (x, y, z)
        if not t:
            self.origin = (x, y, z)
        c = self.c
        if c["task"] in ("renew", "change", "expire"):
            if t == 363:
                self.emit(1, 71, self.v, self.b, 0, 0.002, 2, BIAS)
            if t == 372:
                self.packet(2, 72, 0, 0)
                self.v += 1
            if t == 377 and epoch == self.v:
                self.packet(1, 73, self.b, 2, version=self.v - 1)
        if t == self.end + 5 and not self.retired:
            self.packet(3, 99, 0, 0)
            self.retired = True
            self.log("release", tick=t)
        if t == self.end + 4:
            self.log(
                "report",
                tick=t,
                skill_receipt=(status == 2 and n == self.count and self.last == self.end - 360),
            )
        if self.retired:
            if t in (self.end + 15, self.end + 225):
                self.log(
                    "reobserve",
                    tick=t,
                    mode=mode,
                    epoch=epoch,
                    position=(x, y, z),
                    age_ns=time.monotonic_ns() - wall,
                )
            return
        if t == self.a - 5:
            phase, when, target = "recovery", self.a, 5
        elif t == self.b - 5:
            phase, when, target = "advance", self.b, 5
        elif c["task"] == "via" and t == self.b + 375:
            phase, when, target = "withdraw", self.b + 380, 2
        else:
            return
        begin = time.monotonic_ns()
        goal = (*self.origin[:2], self.origin[2] + target * 0.001)
        complete = all(i in self.h for i in range(t - 100, t + 1))
        err = math.dist(goal, (x, y, z)) * 1000
        hi = (
            max(math.dist(self.h[i], goal) * 1000 for i in range(t - 100, t + 1))
            if complete
            else 999.0
        )
        valid = (
            mode == 2
            and epoch == self.v
            and n == self.count
            and status == 2
            and complete
            and 0 <= begin - wall < 1e8
        )
        action = choose(c["strategy"], err, hi, valid, phase, c["threshold"])
        if c["task"] == "expire":
            action = "expired"
        if action == "restore":
            self.packet(1, 2, when, 5, compensation(c["strategy"], err))
        if action == "advance" and phase != "withdraw":
            self.packet(1, 3, when, 3.5 if c["task"] == "change" else 2)
        if action == "withdraw" or (phase == "withdraw" and action == "advance"):
            self.packet(1, 4, when, 0)
        self.log(
            "decide",
            phase=phase,
            tick=t,
            at=when,
            window=hi,
            current=err,
            valid=valid,
            age_ns=begin - wall,
            action=action,
            elapsed_ns=time.monotonic_ns() - begin,
        )

    def finish(self):
        self.f.close()
