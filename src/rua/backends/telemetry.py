"""A read service over a monotone prefix. No publisher, stepping or cancellation API."""

import json
import time
from collections import deque
from math import dist, isfinite

from rua.harness.evidence import Event


class Prefix:
    def __init__(self, episode):
        self.episode = episode
        self.latest = {}
        self.sequence = 0
        self.states = deque(maxlen=300)
        self.halted = False
        self.anchor = None
        self.b_start = None
        self.trigger = None
        self.wall = 0.0

    def push(self, row):
        t, k, v = row
        self.sequence += 1
        if not isfinite(t) or t < self.wall or k == "abort_cause":
            self.halted = True
        self.wall = t
        if k == "phase" and v == "B_hold":
            self.b_start = t
            self.anchor = self.latest["ee"][1][1][:3]
        if k in ("ee", "obs", "bc", "ac", "policy", "odom", "arm", "mode"):
            self.latest[k] = (t, v)
        if k == "precheck":
            self.trigger = (t, v, self.sequence)
        if k == "ee" and self.anchor is not None:
            self.states.append((self.sequence, dict(self.latest)))

    def observation(self, entry, sample):
        seq, values = entry
        t, ee = values["ee"]
        keys = ("odom", "arm", "obs", "ac", "bc", "policy")
        fresh = all(
            k in values and 0 <= t - values[k][0] <= (0.25 if k == "policy" else 0.1) for k in keys
        )
        z = values["odom"][1][2]
        tcp = ee[1]
        stand = bool(
            fresh
            and values["mode"][1] == "WBC"
            and len(tcp) == 7
            and all(map(isfinite, tcp))
            and 0.15 < z < 0.50
            and dist(tcp[:3], self.anchor) <= 0.03
            and len(values["arm"][1]) == 6
            and 0 <= t - sample[0] <= 0.1
            and sample[10] == 15
            and not sample[11]
            and sample[14] == 27
        )
        return Event(
            self.episode,
            seq,
            "ros.jsonl:ee + preceding hand.map",
            sample[1],
            t,
            dict(
                tcp=tcp,
                imu_z=z,
                mode=values["mode"][1],
                controller_s=ee[0],
                feet=int(sample[10]),
                hand_wall=sample[0],
                ownership=self.trigger is not None,
                protected=self.halted,
                payload="empty",
                transform=True,
                standing=stand,
                capability="VERIFIED",
            ),
        )


class Replay:
    def __init__(self, stream, episode):
        self.stream = stream
        self.prefix = Prefix(episode)
        self.calls = []
        self.read_again = None
        self.publishers = 0
        self.native_steps = 0

    def now(self):
        return self.prefix.wall

    def poll(self, until, deadline=None):
        while deadline is None or self.now() < deadline:
            line = self.stream.readline()
            if not line:
                return False
            row = json.loads(line)
            self.prefix.push(row)
            if until(row):
                return True
        return False

    def start(self, request, event):
        if (
            request.skill != "observe"
            or request.episode != self.prefix.episode
            or event.sequence > self.prefix.sequence
        ):
            raise RuntimeError("observation service only")
        self.calls.append(
            dict(request=request.request, seq=event.sequence, wall=self.now(), source=event.source)
        )
        self.pending = event

    def step(self):
        ev, self.pending = self.pending, None
        if ev is None:
            raise RuntimeError("no pending read")
        # A sensor response is not an explicit provider success report.
        self.calls[-1]["delivered"] = self.now()
        return "UNKNOWN", ev

    def reread(self):
        return self.read_again() if self.read_again else None


class LiveTail(Replay):
    """Read only complete lines from the authorized observer in another process."""

    def __init__(self, stream, episode, done):
        super().__init__(stream, episode)
        self.done = done

    def now(self):
        return time.monotonic()

    def poll(self, until, deadline=None):
        pending = ""
        while not self.done.is_set() and (deadline is None or self.now() < deadline):
            line = self.stream.readline()
            if not line:
                self.done.wait(0.002)
                continue
            pending += line
            if pending.endswith("\n"):
                row = json.loads(pending)
                pending = ""
                self.prefix.push(row)
                if until(row):
                    return True
        return False
