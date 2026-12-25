"""Small SI tool contract for a single supervised simulation session.

A call may queue a candidate. Only drive feedback can attest its effect. Transport
and optional model completion run on the Agent side of the nonblocking boundary.
"""

import json
import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Observation:
    tick: int
    producer_ns: int
    position_m: tuple[float, float, float]
    version: int
    admitted: int
    effect: str
    peak_m: float
    mode: str


TOOLS = {
    "capabilities": {},
    "observe": {},
    "submit_skill": {
        "key": "string",
        "version": "integer",
        "observed": "integer",
        "start": "integer",
        "frame": "string",
        "z_m": "number",
    },
    "verify": {"key": "string"},
    "cancel": {"key": "string", "version": "integer"},
    "release": {"key": "string", "version": "integer"},
}


def definitions():
    items = []
    for k, params in TOOLS.items():
        fields = {n: dict(type=t) for n, t in params.items()}
        if "frame" in fields:
            fields["frame"]["enum"] = ["origin_world", "current_world"]
        items.append(
            dict(
                type="function",
                function=dict(
                    name=k,
                    parameters=dict(
                        type="object",
                        properties=fields,
                        required=list(fields),
                        additionalProperties=False,
                    ),
                ),
            )
        )
    return items


class Session:
    def __init__(self, write, *, stop_tick):
        self.write = write
        self.limit = stop_tick
        self.snap = None
        self.cache = {}
        self.queue = {}
        self.active = None
        self.results = {}
        self.closed = False
        self.revoking = False
        self.serial = 0

    def update(self, s):
        if self.snap and (
            s.tick <= self.snap.tick
            or s.producer_ns <= self.snap.producer_ns
            or s.version < self.snap.version
        ):
            return False
        if (
            len(s.position_m) != 3
            or not all(map(math.isfinite, (*s.position_m, s.peak_m)))
            or s.peak_m < 0
        ):
            return False
        if self.snap and s.version > self.snap.version:
            for k in list(self.queue):
                self.results[k] = dict(status="retired")
            self.queue.clear()
            self.revoking = False
        n = self.snap.admitted if self.snap else 0
        if s.admitted > n:
            keys = [k for k, v in self.queue.items() if v == s.tick]
            if len(keys) == 1 and s.admitted == n + 1:
                self.active = keys[0]
                self.queue.pop(self.active)
                self.results[self.active] = dict(status="running", tick=s.tick)
            else:
                self.closed = True
        if self.active and s.effect in ("settled", "missed"):
            self.results[self.active] = dict(
                status=s.effect, peak_m=s.peak_m, position_m=list(s.position_m), tick=s.tick
            )
            self.active = None
        if s.mode != "OCS2":
            self.closed = True
        self.snap = s
        return True

    def call(self, name, **args):
        if name not in TOOLS or set(args) != set(TOOLS[name]):
            return dict(status="invalid")
        for k, v in args.items():
            kind = TOOLS[name][k]
            if kind == "integer" and type(v) is not int:
                return dict(status="invalid")
            if kind == "number" and (
                type(v) not in (int, float) or abs(v) > 1 or not math.isfinite(v)
            ):
                return dict(status="invalid")
            if kind == "string" and (not isinstance(v, str) or not 0 < len(v) <= 80):
                return dict(status="invalid")
        s = self.snap
        if name == "capabilities":
            return dict(
                scope="isolated_go2_x5",
                skill="z",
                unit="m",
                tick_s=0.01,
                range_m=0.005,
                segment_ticks=360,
                frames=["origin_world", "current_world"],
            )
        if name == "observe":
            return asdict(s) if s else dict(status="unknown")
        key = args["key"]
        if name == "verify":
            return self.results.get(key, dict(status="unknown")).copy()
        request = json.dumps([name, args], sort_keys=True, allow_nan=False)
        if key in self.cache:
            prior, reply = self.cache[key]
            return dict(reply, duplicate=True) if request == prior else dict(status="conflict")
        if s is None or self.closed:
            return dict(status="closed")
        if s.version != args["version"] or self.revoking:
            return dict(status="old_version")
        if name == "submit_skill":
            if args["frame"] not in ("origin_world", "current_world") or abs(args["z_m"]) > 0.005:
                return dict(status="unsupported")
            if not 0 <= s.tick - args["observed"] <= 5:
                return dict(status="reobserve")
            tick = args["start"]
            if not max(0, s.tick + 1) <= tick <= self.limit - 360:
                return dict(status="expired")
            if self.active or self.queue:
                return dict(status="pending")
            self.queue[key] = tick
            result = dict(status="requested", at=tick)
        else:
            self.revoking = True
            if name == "release":
                self.closed = True
            result = dict(status="revocation_requested")
        self.serial += 1
        self.cache[key] = request, result
        self.results[key] = result
        self.write(name, self.serial, args.copy())
        return result.copy()


def model_step(complete, history, dispatch):
    """Injected Chat-Completions-shaped callable. No endpoint, credential or SDK dependency."""
    answer = complete(messages=history, tools=definitions())
    msg = answer["choices"][0]["message"]
    history.append(msg)
    calls = msg.get("tool_calls", [])
    if len(calls) > 1:
        raise ValueError("one outstanding tool at a time")
    for c in calls:
        f = c["function"]
        args = json.loads(f["arguments"])
        if not isinstance(args, dict):
            raise ValueError("object arguments required")
        value = dispatch(f["name"], **args)
        history.append(
            dict(role="tool", tool_call_id=c["id"], content=json.dumps(value, allow_nan=False))
        )
    return msg.get("content") if not calls else None
