"""R5 B only. The native process is the sole integrator and arm consumer."""

import hashlib
import mmap
import os
import struct
import time
from pathlib import Path

import numpy as np
import ros_probe as base
from first_math import Servo, admit, fresh, profile, require, smooth

now = time.monotonic
WIDTH = 112 * 8


class Trial(base.Trial):
    def graph(self):
        for topic in (
            "/go2_x5/arm/command/request",
            "/go2_x5/base/command",
            "/go2_x5/arm/mode/request",
        ):
            require(not self.node.count_publishers(topic), "second source")
        require(
            self.owners(base.KEY) == [base.SIM] and self.node.count_publishers(base.KEY) == 1,
            "key owners",
        )
        require(
            set(self.node.get_node_names()) == {base.SIM, "rua_sim_observer"}, "unexpected ROS node"
        )
        self.log("graph", self.node.get_node_names())

    def receive(self, k, m):
        super().receive(k, m)
        self.seen[k] = now()
        if k in ("ac", "bc", "policy", "obs"):
            raise RuntimeError("unexpected controller")

    def read(self):
        issued, ack, fault, n = struct.unpack_from("<4Q", self.bus)
        require(not fault and 0 < n <= 32768 and ack <= issued, "bus fault " + str(fault))
        row = np.frombuffer(self.bus, dtype="<f8", count=112, offset=n * WIDTH).copy()
        return issued, ack, n, row

    def send(self, q):
        issued, ack, n, row = self.read()
        if ack != issued or n <= self.prev or self.stopped:
            return
        fresh(now(), row[1], row)
        if self.origin is not None:
            require(row[4] and self.last["mode"] == "OCS2", "lost IK")
            require(max(now() - self.seen[k] for k in ("odom", "arm")) <= 0.1, "lost sensor")
            require(now() - self.infer_time <= 0.25, "lost leg inference")
        if self.active and row[1] > self.time_used:
            elapsed = row[1] - self.start_time
            dz = profile(elapsed)
            goal = self.anchor + [0, 0, dz]
            q, details = self.servo.step(
                row, goal, self.rot, row[1] - self.time_used, smooth(elapsed / 1.5)
            )
            self.log(
                "feedback",
                [issued + 1, n, row[1], elapsed, goal.tolist(), q.tolist(), list(details)],
            )
            self.time_used = row[1]
        elif self.active:
            q = self.servo.target
        stamp = now()
        struct.pack_into("<12d", self.bus, 32, self.token, issued + 1, stamp, row[1], 6, *q, n)
        struct.pack_into("<Q", self.bus, 0, issued + 1)
        self.prev = n
        self.log("packet", [issued + 1, n, stamp, row[1], list(q)])

    def advance(self, duration, done=None):
        graph = now()
        end = now() + duration
        while now() < end:
            base.rclpy.spin_once(self.node, timeout_sec=0.001)
            self.resources()
            require(self.children[0].poll() is None, "child")
            if now() - graph > 0.2:
                self.graph()
                graph = now()
            _, _, n, row = self.read()
            if row[3] != self.last_rl:
                self.infer_time = now()
                self.last_rl = row[3]
            if self.origin is not None:
                if self.phase in ("hold", "hand", "track", "cancel"):
                    require(0.15 < row[34] < 0.5 and not row[103], "guard")
                    if self.phase in ("hold", "hand"):
                        self.zlo = min(self.zlo, row[34])
                        self.zhi = max(self.zhi, row[34])
                        require(
                            self.zhi - self.zlo <= 0.03
                            and np.linalg.norm(row[8:11] - self.origin) <= 0.03,
                            "span",
                        )
                    hand = struct.unpack_from("<16d", self.hand, n * 224 * 8)
                    require(
                        hand[10] == 15
                        and hand[11] == 0
                        and hand[3] >= 0
                        and abs(hand[8] - hand[9]) < 0.001,
                        "support/hand",
                    )
            self.send(np.zeros(6))
            if done and done(row):
                return
        require(done is None, "deadline " + self.phase)

    def fingers(self):
        self.mark("hand")
        for seq, target in enumerate([0.04, 0.003, 0.04], 1):
            struct.pack_into("<Qdd", self.hand, 24, seq, now(), target)
            struct.pack_into("<Q", self.hand, 16, seq)
            self.log("hand_request", [seq, target])
            self.since = None

            def done(row, seq=seq, target=target):
                n = struct.unpack_from("<Q", self.hand)[0]
                a = struct.unpack_from("<16d", self.hand, n * 224 * 8)
                if a[4] != seq or abs(a[7] - 0.001048 - 2 * target) > 0.002:
                    self.since = None
                    return False
                if self.since is None:
                    self.since = a[1]
                return a[1] - self.since >= 0.15

            self.advance(2.2, done)
            self.log("hand_reached", seq)

    def motion(self, cancel):
        _, _, _, row = self.read()
        self.anchor = row[8:11].copy()
        self.rot = row[11:20].reshape(3, 3).copy()
        self.start_time = self.time_used = row[1]
        self.servo = Servo()
        self.active = True
        self.mark("cancel" if cancel else "track")
        self.log("goal", [self.start_time, self.anchor.tolist(), self.rot.tolist()])
        self.advance(6.0, lambda v: v[1] - self.start_time >= (1.0 if cancel else 3.56))
        self.active = False

    def stop(self):
        self.stopped = True
        self.mark("stop")
        self.key("2")
        self.spin(2, lambda: self.last.get("mode") == "HOLD")
        self.mark("exit_hold")
        self.spin(1.6)
        self.mark("end")

    def run(self, binary):
        self.seen = {}
        self.token = int(os.environ["R5_OWNER"])
        self.stopped = False
        self.origin = None
        self.active = False
        self.prev = 0
        self.last_rl = -1
        self.infer_time = now()
        self.spin(0.65)
        require(
            not self.owners(base.KEY)
            and not self.count
            and set(self.node.get_node_names()) == {"rua_sim_observer"},
            "occupied",
        )
        self.start("sim", [binary, "go2_x5", "scene"])
        self.mark("startup")
        self.spin(
            30,
            lambda: (
                self.count["arm"] > 15
                and self.count["odom"] > 15
                and self.owners(base.KEY) == [base.SIM]
                and (self.out / "hand.map").exists()
            ),
        )
        self.graph()
        exe = Path("/proc") / str(self.children[0].pid) / "exe"
        digest = hashlib.sha256(exe.read_bytes()).hexdigest()
        require(digest == self.spec["binary"], "process identity")
        self.log("loaded", digest)
        with (self.out / "owner.map").open("r+b") as fp, (self.out / "hand.map").open("r+b") as hp:
            self.bus = mmap.mmap(fp.fileno(), 0)
            self.hand = mmap.mmap(hp.fileno(), 0)
            delay = self.spec["plan"]["B"]["settle_before_getup_s"]
            self.spin(4, lambda: self.read()[3][1] >= delay)
            ready = self.read()[3][1]
            require(0.12 <= ready <= 0.15, "missed passive get-up interval")
            self.log("getup", ready)
            self.key("0")
            self.spin(4)
            self.key("1")
            self.spin(1)
            self.spin(
                10,
                lambda: (
                    b"Active state: RLFSMStateRLLocomotion" in (self.out / "sim.log").read_bytes()
                ),
            )
            self.key("3")
            self.spin(5, lambda: self.last.get("mode") == "HOME")
            self.spin(4)
            self.graph()
            row = struct.unpack_from("<23d", self.hand, self.read()[2] * 224 * 8)
            admit(ready, row[10], *row[19:22])
            self.send(np.zeros(6))
            self.key("4")
            try:
                self.advance(2, lambda row: row[4] == 1 and self.last.get("mode") == "OCS2")
                self.origin = self.read()[3][8:11].copy()
                self.mark("entry")
                self.advance(1)
                row = self.read()[3]
                self.origin = row[8:11].copy()
                self.zlo = self.zhi = row[34]
                self.mark("hold")
                self.advance(4)
                self.log("B_end", self.read()[2])
                stage = self.spec["stage"]
                if stage in ("Q2", "Q3-cancel"):
                    self.motion(stage == "Q3-cancel")
                if stage == "Q3-hand":
                    self.fingers()
            finally:
                self.stop()


if __name__ == "__main__":
    base.Trial = Trial
    raise SystemExit(base.main())
