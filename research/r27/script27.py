"""Feedback policy for supervised simulation. No billing, credentials or online model."""

import json
import math
import time
from pathlib import Path

from session_tools import Observation, Session, model_step


class Script:
    def __init__(self, cfg, emit):
        self.c = cfg
        self.mode = cfg["task"]
        self.emit = emit
        self.bus = Session(self.writer, stop_tick=cfg["duration"])
        self.log = Path("agent.jsonl").open("x", buffering=1)
        self.seq = 0
        self.plan = None
        self.failure = None
        self.state = "init"
        self.initial = None
        self.latest = None
        self.recovery = 0
        self.calls = []
        self.route = None
        if cfg["agent"] == "xr":
            from xr27 import Route

            self.route = Route(self.bus.call)
        self.tool("capabilities")

    def record(self, kind, **fields):
        print(
            json.dumps(dict(at=time.monotonic_ns(), kind=kind, **fields), allow_nan=False),
            file=self.log,
        )

    def writer(self, name, num, args):
        if name != "submit_skill":
            self.emit(3 if name == "release" else 2, num, args["version"])
            return
        new = self.bus.snap.admitted == 0
        law = 2 if new else self.c["law"]
        if self.recovery:
            law = 3
        bias = [0, 0, 0] if new else self.c["correction"]
        self.emit(
            1,
            num,
            args["version"],
            args["start"],
            int(args["frame"] == "current_world"),
            args["z_m"],
            law,
            bias,
        )

    def tool(self, name, **kw):
        self.seq += 1
        start = time.monotonic_ns()
        if self.route:
            answer = self.route.send(name, kw)
        elif self.c["agent"] == "replay":
            # Exercise the same tool contract via an injected, recorded format. No model.
            fake = dict(
                choices=[
                    dict(
                        message=dict(
                            role="assistant",
                            tool_calls=[
                                dict(
                                    type="function",
                                    id=str(self.seq),
                                    function=dict(name=name, arguments=json.dumps(kw)),
                                )
                            ],
                        )
                    )
                ]
            )
            h = []
            model_step(lambda **_: fake, h, self.bus.call)
            answer = json.loads(h[-1]["content"])
        else:
            answer = self.bus.call(name, **kw)
        self.record("tool", seq=self.seq, name=name, args=kw, reply=answer, start=start)
        return answer

    def move(self, key, tick, z, obs=None):
        s = obs or self.tool("observe")
        args = dict(
            key=key,
            start=tick,
            z_m=z,
            frame="origin_world",
            observed=s["tick"],
            version=s["version"],
        )
        value = self.tool("submit_skill", **args)
        if value["status"] == "reobserve":
            return self.move(key, tick, z)
        if value["status"] != "requested":
            self.failure = value["status"]
        return args

    def observe(self, row):
        tick, wall, x, y, z, epoch, n, status, peak, mode, *_ = row
        t = int(tick)
        sample = Observation(
            t,
            int(wall),
            (x, y, z),
            int(epoch),
            int(n),
            ("idle", "moving", "settled", "missed", "retired")[int(status)],
            peak,
            "OCS2" if mode == 2 else "HOLD",
        )
        if not self.bus.update(sample):
            return
        self.latest = sample
        if t == 0:
            self.initial = sample
        if self.state == "init":
            if self.mode == "out":
                self.move("outside", 0, 0.02)
                self.state = "refused"
                return
            self.move("one", 0, self.c["goals_mm"][0] * 0.001)
            self.state = "first"
        if self.state == "first" and t >= 360:
            result = self.tool("verify", key="one")
            self.stored = self.tool("observe")
            if result["status"] != "settled":
                self.state = "failed"
                return
            self.record("decision", action="wait_for_user", at_tick=t)
            if self.mode in ("change", "same"):
                self.move("outdated", 460, 0.002)
                self.state = "queued"
            else:
                self.state = "waiting"
        if self.state == "queued" and t >= 395:
            self.tool("cancel", key="cancel_q", version=int(epoch))
            self.state = "cancel"
        if self.state == "cancel" and t >= 403 and epoch == 2:
            assert self.tool("verify", key="outdated")["status"] == "retired"
            assert not self.bus.update(Observation(360, 1, (x, y, z), 1, 1, "settled", 0.0, "OCS2"))
            self.record("stale_feedback_denied", tick=t)
            stale = self.tool(
                "submit_skill",
                key="old",
                observed=360,
                start=460,
                frame="origin_world",
                z_m=0.002,
                version=1,
            )
            assert stale["status"] == "old_version"
            self.state = "waiting"
        if self.state == "waiting" and t >= self.c["at"][1] - 24:
            snap = self.tool("observe")
            drift = math.dist(snap["position_m"], self.stored["position_m"])
            self.record(
                "decision",
                action="refresh" if drift > 0.0002 else "retain_world",
                drift_m=drift,
                tick=t,
            )
            key = "two"
            self.due = self.c["at"][1]
            target = self.c["goals_mm"][-1] * 0.001
            if self.mode == "adaptive" and drift > 0.00085:
                key = "via"
                target = 0.004
                self.record("replan", why="long_wait_drift", via_m=target)
            self.last_key = key
            args = self.move(
                key, self.due, target, self.stored if self.mode in ("return", "adaptive") else snap
            )
            if self.mode == "retry":
                self.record("discarded_reply", key=key)
                assert self.tool("submit_skill", **args).get("duplicate")
            self.state = "second"
        if self.state == "second" and self.mode == "inflight" and t >= self.due + 125:
            self.tool("cancel", key="cancel_running", version=int(epoch))
            self.state = "stopping"
        if self.state == "second" and t >= self.due + 360:
            r = self.tool("verify", key=self.last_key)
            if (
                self.last_key == "via"
                and r["status"] == "settled"
                or (r["status"] == "missed" and self.c.get("recover") and not self.recovery)
            ):
                self.recovery += 1
                self.due += 400
                self.last_key = "final"
                self.record("decision", action="complete_or_recover", tick=t)
                self.move("final", self.due, self.c["goals_mm"][-1] * 0.001)
            else:
                self.state = "verified" if r["status"] == "settled" else "failed"
        if self.mode == "release" and self.state == "verified" and t >= self.due + 370:
            self.tool("release", key="end", version=int(epoch))
            self.state = "releasing"
        if self.state in ("releasing", "stopping") and mode == 3:
            self.state = "released" if self.state == "releasing" else "cancelled"
            self.record("mode_only", tick=t, need_reobserve=True, ready=False)

    def finish(self):
        s = self.latest
        report = dict(
            outcome=self.state,
            verified=self.state == "verified",
            calls=self.seq,
            last_tick=s.tick,
            position_m=list(s.position_m),
            initial_m=list(self.initial.position_m) if self.initial else None,
            net_m=[a - b for a, b in zip(s.position_m, self.initial.position_m, strict=True)]
            if self.initial
            else None,
            reason=self.failure,
            recovered=self.recovery,
            task=self.mode,
        )
        if self.route:
            self.route.close()
        self.record("reply", **report)
        self.log.close()
        Path("reply.json").write_text(json.dumps(report, indent=2, allow_nan=False))
