"""Prefix adapter for an existing empty-scene hand service. No transport or action API."""

from math import dist, isfinite

from rua.harness.finger import FingerFrame

WATCH = ("ee", "arm", "odom", "obs", "ac", "bc", "policy")


class Prefix:
    """Topology evidence exists at precheck and original guard boundaries only."""

    def __init__(self, episode, *, empty):
        self.episode = episode
        self.empty = empty
        self.last = {}
        self.received = {}
        self.protected = False
        self.owned = False
        self.hold = None
        self.origin = None
        self.mono = -1.0
        self.max_age = 0.0
        self.policy_age = 0.0
        self.max_drift = 0.0

    def ingest(self, event):
        t, k, v = event
        if t < self.mono or not isfinite(t):
            raise ValueError("ROS log clock")
        self.mono = t
        if k in ("abort_cause", "ownership_lost", "safety_stop", "guard_failed"):
            self.protected = True
        if k == "phase" and v == "B_hold":
            self.hold = t
            self.origin = self.last["ee"][1][:3]
        if k == "precheck":
            self.owned = (
                self.hold is not None
                and t - self.hold >= 4
                and all(
                    0 <= v["age"][name] <= (0.25 if name == "policy" else 0.1) for name in WATCH
                )
            )
        if k in (*WATCH, "phase", "mode"):
            self.received[k] = t
            self.last[k] = v

    def snapshot(self, row, h, *, at=None):
        # Only the observation and safety projection. Never include qpos or a later verdict.
        t, sim, packet, ack, used, target, drive, gap, left, right, feet, contact = map(
            float, h[:12]
        )
        now = t if at is None else at
        if self.mono > now or t > now or not all(isfinite(x) for x in (t, sim, now)):
            raise ValueError("future measurement")
        if h[14] != 27 or not all(v.is_integer() for v in (packet, ack, used, feet, contact)):
            raise ValueError("bad header")
        timing = all(k in self.received for k in WATCH)
        ready = False
        if self.hold is not None and timing:
            age = max(now - self.received[k] for k in WATCH[:-1])
            policy = now - self.received["policy"]
            drift = dist(self.origin, self.last["ee"][1][:3])
            ready = (
                self.last.get("mode") == "WBC"
                and self.last.get("phase") == "R1_drift"
                and now - self.hold >= 4
                and 0 <= age <= 0.1
                and 0 <= policy <= 0.25
                and len(self.last["arm"]) == 6
                and len(self.last["ee"][1]) == 7
                and len(self.last["obs"][1]) >= 12
                and 0.15 < self.last["odom"][2] < 0.50
                and drift <= 0.030
            )
            self.max_age = max(self.max_age, age)
            self.policy_age = max(self.policy_age, policy)
            self.max_drift = max(self.max_drift, drift)
        return FingerFrame(
            self.episode,
            int(row),
            t,
            sim,
            int(packet),
            int(used),
            int(ack),
            target,
            drive,
            (left, right),
            gap,
            tuple(map(float, h[67:69])),
            tuple(map(float, h[107:109])),
            int(feet),
            bool(contact),
            ready,
            self.protected,
            self.owned,
            "empty" if self.empty is True else "unknown",
        )


def stream(prefix, history, packets, start, end):
    """The availability approximation is h.wall. Consume only events at or before that time."""
    for row in range(start, end):
        while history and history[0][0] <= packets[row, 0]:
            prefix.ingest(history.popleft())
        yield prefix.snapshot(row, packets[row])
