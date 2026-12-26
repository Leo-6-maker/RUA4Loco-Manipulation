"""Isolated ROS entry point. Reuse the existing startup, mode change and shutdown."""

import json
import math
import os
import struct
import sys
import time
from pathlib import Path

import ros_probe as legacy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/rua/evaluation"))
from r1_request import preview, request, validates  # noqa: E402

BASE = "/go2_x5/base/command"
WBC = "go2_x5_ocs2"
MANAGER = "go2_x5_ee_trajectory_manager"
now = time.monotonic


class Trial(legacy.Trial):
    def __init__(self, folder):
        super().__init__(folder)
        self.condition = self.spec["condition"]
        self.cfg2 = self.spec["protocol"]
        self.recv = {}
        self.sent = None
        self.first = None
        self.active = False
        self.policy_seen = False
        self.last_check = 0
        self.hold_seen = False
        self.wbc_seen = False
        self.released = False
        self.log(
            "clock",
            dict(
                unix_ns=time.time_ns(),
                mono_ns=time.monotonic_ns(),
                ros_ns=self.node.get_clock().now().nanoseconds,
            ),
        )

    def receive(self, k, m):
        self.recv[k] = now()
        super().receive(k, m)
        if k == "mode":
            if (self.wbc_seen and not self.released and m.data != "WBC") or (
                self.hold_seen and m.data != "HOLD"
            ):
                raise RuntimeError("Unexpected native mode change")
            self.wbc_seen |= m.data == "WBC"
            self.hold_seen |= self.released and m.data == "HOLD"
        if self.sent and not self.released:
            if k in ("target", "policy"):
                w = self.windows[k]
                if len(w[0]) == 1 and self.first is None:
                    return
                if k == "target":
                    if self.first is None:
                        self.first = w
                    if w[0][0] < self.prior or not validates(
                        w, self.sent, self.first[0][0], self.first[1][0]
                    ):
                        raise RuntimeError("Unexpected bound path")
                elif self.first is not None and w == self.windows["target"]:
                    self.policy_seen = True
            if self.policy_seen and self.first and k == "ee":
                p = self.windows["policy"][0]
                self.active = p[0] <= m.time <= p[-1] and p[0] >= self.first[0][0]
        if (
            self.phase in ("B_hold", "E2_wait", "R1_motion", "R1_drift")
            and now() - self.last_check > 0.04
        ):
            self.last_check = now()
            self.feedback()

    def feedback(self):
        ages = {
            k: now() - self.recv.get(k, -1000)
            for k in ("ee", "odom", "arm", "obs", "ac", "bc", "policy")
        }
        if any(
            v > (self.cfg2["policy_s"] if k == "policy" else self.cfg2["feedback_s"])
            for k, v in ages.items()
        ):
            raise RuntimeError("Stale feedback: " + str(ages))
        if (
            self.last["mode"] != "WBC"
            or len(self.last["arm"]) != 6
            or len(self.last["ee"][1]) != 7
            or len(self.last["obs"][1]) < 12
        ):
            raise RuntimeError("Incomplete feedback or wrong mode")
        if not self.cfg["height_range_m"][0] < self.last["odom"][2] < self.cfg["height_range_m"][1]:
            raise RuntimeError("Height outside envelope")
        if (
            self.owners(legacy.KEY) != [legacy.SIM]
            or self.owners(legacy.REF) != [MANAGER]
            or sorted(self.owners(BASE)) != sorted([legacy.SIM, self.node.get_name()])
        ):
            raise RuntimeError(f"Nonexclusive command receivers: {self.owners(BASE)}")
        for topic, name in [
            (BASE, WBC),
            (legacy.REF, self.node.get_name()),
            (legacy.KEY, self.node.get_name()),
        ]:
            pubs = [s.node_name for s in self.node.get_publishers_info_by_topic(topic)]
            if pubs != [name]:
                raise RuntimeError(f"Unexpected publishers: {topic} {pubs}")
        return ages

    def guard(self):
        with (self.out / "sim.bin").open("rb") as f:
            raw = f.read()
        rows = [
            r
            for r in struct.iter_unpack("<32d", raw[: len(raw) // 256 * 256])
            if r[0] >= self.b_start
        ]
        if (
            len(rows) < 2
            or now() - rows[-1][0] > 0.1
            or any(
                not all(map(math.isfinite, r)) or abs(math.hypot(*r[10:14]) - 1) > 1e-4
                for r in rows
            )
        ):
            raise RuntimeError("Incomplete or stale state")
        if any(rows[-1][i] <= rows[0][i] for i in (1, 2, 3, 4, 5)) or rows[-1][6] != rows[0][6]:
            raise RuntimeError("No continuous actuation")
        if any(b[0] - a[0] > 0.1 for a, b in zip(rows, rows[1:], strict=False)):
            raise RuntimeError("State gap")
        self.log(
            "precheck",
            dict(
                age=self.feedback(),
                controller=self.last["ee"][0],
                actual=self.last["ee"][1],
                reference_window=self.windows["policy"],
                sim=rows[-1][:7],
            ),
        )
        if "task_floating.info" not in (self.out / "wbc.log").read_text(errors="replace"):
            raise RuntimeError("Unconfirmed native profile")

    def exercise(self):
        self.guard()
        duration = self.cfg2["observe_s"]
        if self.condition == "H0":
            super().mark("R1_drift")
            self.spin(duration, wbc=True)
            return
        if self.condition == "E2":
            super().mark("E2_wait")
            self.spin(duration - self.cfg["cancel_after_s"], wbc=True)
            self.guard()
        doc = request(self.condition)
        bound = preview(doc, self.last["ee"][1], self.last["obs"][1], self.last["obs"][0])
        self.log("preview", bound)
        if (
            not bound["shape"]
            or max(bound["base_m"], bound["ee_m"]) > self.cfg["move_m"] + 1e-9
            or bound["first_mm"] > 1000 * self.cfg["max_track_peak_m"]
        ):
            raise RuntimeError("BLOCKED reference envelope")
        self.feedback()
        super().mark("R1_motion")
        self.prior = self.last["ee"][0]
        self.sent = doc
        self.log("send", doc)
        self.refs.publish(legacy.String(data=json.dumps(doc)))
        if self.condition == "E2":
            self.spin(
                self.cfg["cancel_after_s"] + 0.25,
                lambda: (
                    self.first is not None
                    and self.last["ee"][0] >= self.first[0][0] + self.cfg["cancel_after_s"]
                ),
                wbc=True,
            )
            self.log(
                "active_at_cancel",
                dict(active=self.active, controller=self.last["ee"][0], epoch=self.first[0][0]),
            )
            if not self.active:
                raise RuntimeError("No live request at cancellation")
        else:
            self.spin(duration, wbc=True)
        self.feedback()

    def mark(self, phase):
        if phase == "B_hold":
            self.b_start = now()
        if phase == "E_cancel":
            # The legacy hold branch reaches this point only after the full B gate.
            self.exercise()
            self.released = True
        super().mark(phase)

    def run(self, binary):
        try:
            super().run(binary)
        except Exception as exc:
            self.log("abort_cause", str(exc))
            if (
                self.last.get("mode") == "WBC"
                and not self.released
                and self.owners(legacy.KEY) == [legacy.SIM]
            ):
                self.released = True
                super().mark("abort")
                self.key("2")
                self.spin(2, lambda: self.last["mode"] == "HOLD")
            raise
        finally:
            self.log(
                "clock",
                dict(
                    unix_ns=time.time_ns(),
                    mono_ns=time.monotonic_ns(),
                    ros_ns=self.node.get_clock().now().nanoseconds,
                ),
            )


if __name__ == "__main__":
    if os.environ.get("RMW_IMPLEMENTATION") != "rmw_fastrtps_cpp":
        raise SystemExit("RMW")
    legacy.Trial = Trial
    raise SystemExit(legacy.main())
